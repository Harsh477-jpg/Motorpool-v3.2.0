import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload

from .. import audit, schemas as sc
from ..access import VEHICLE_QUERY, check_links, get_vehicle, sees_vehicle
from ..config import get_settings
from ..db import get_db, utcnow
from ..gateway import dispatch, supported
from ..features import later
from ..models import Command, UnlinkedTracker, User, Vehicle, VehicleState
from ..security import admin, current_user, device_key, manager
from ..telemetry import active_conditions, check_limits, expire_commands, is_online, recount_service, service_due_in_km

from .approvals import change, entered

settings = get_settings()
router = APIRouter()


def vehicle_out(v: Vehicle) -> sc.VehicleOut:
    s = v.state
    activity = "offline" if not is_online(v, s) else "moving" if s.speed_kmh > 1 else "idling" if s.ignition else "parked"
    fields = {k: getattr(v, k) for k in sc.VehicleOut.model_fields if k not in ("activity", "service_due_in_km", "commands", "driver")}
    # Everyone who looks at a vehicle gets the driver's name, not the number of their licence.
    fields["driver"] = v.driver and sc.DriverOut.model_validate(v.driver).model_copy(update={"license_no": None})
    return sc.VehicleOut.model_validate({**fields, "activity": activity, "commands": supported(v), "service_due_in_km": service_due_in_km(v, s)}, from_attributes=True)


@router.get("/vehicles", response_model=list[sc.VehicleOut])
def list_vehicles(include_retired: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = VEHICLE_QUERY.where(sees_vehicle(user)).order_by(Vehicle.name)
    if not include_retired:
        query = query.where(Vehicle.status != "retired")
    return [vehicle_out(v) for v in db.scalars(query)]


@router.get("/vehicles/{vehicle_id}", response_model=sc.VehicleOut)
def show_vehicle(vehicle_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return vehicle_out(get_vehicle(db, user, vehicle_id))


def new_vehicle(body: sc.VehicleCreate) -> Vehicle:
    vehicle = Vehicle(**body.model_dump(exclude={"odometer_km"}), device_id=f"DEV-{secrets.token_hex(5).upper()}", last_service_km=body.odometer_km, service_base_km=body.odometer_km)
    vehicle.state = VehicleState(odometer_km=body.odometer_km, speed_kmh=0, heading=0, ignition=False)
    return vehicle


def _forget_unlinked(db: Session, vehicle: Vehicle) -> None:
    if vehicle.tracker_uid:
        db.execute(delete(UnlinkedTracker).where(UnlinkedTracker.uid == vehicle.tracker_uid))


@router.post("/vehicles", response_model=sc.VehicleOut, status_code=201)
def create_vehicle(body: sc.VehicleCreate, user: User = Depends(manager), db: Session = Depends(get_db)):
    fields = body.model_dump()
    check_links(db, user, fields)
    if body.simulated and not settings.demo_data:
        raise HTTPException(422, "Made-up vehicles only exist in the demo")
    vehicle = new_vehicle(body.model_copy(update=fields))
    entered(vehicle, user)
    if body.simulated:
        vehicle.approved_at = utcnow()  # it has no papers
    db.add(vehicle)
    _forget_unlinked(db, vehicle)
    db.commit()
    return show_vehicle(vehicle.id, user, db)


@router.put("/vehicles/{vehicle_id}", response_model=sc.VehicleOut)
def update_vehicle(vehicle_id: int, body: sc.VehicleIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    vehicle = get_vehicle(db, user, vehicle_id)
    fields = body.model_dump()
    check_links(db, user, fields, vehicle)
    if body.tracker_uid != vehicle.tracker_uid:
        vehicle.state.doubt_count = 0
    change(vehicle, fields, user)
    _forget_unlinked(db, vehicle)
    # New limits count at once. A parked vehicle may not report for an hour.
    now, active = utcnow(), active_conditions(db, vehicle.id)
    check_limits(db, active, vehicle, vehicle.state, now)
    recount_service(db, vehicle)
    db.commit()
    db.expire_all()
    return show_vehicle(vehicle_id, user, db)


@router.put("/vehicles/{vehicle_id}/odometer", response_model=sc.VehicleOut)
def correct_odometer(vehicle_id: int, body: sc.OdometerIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    """Sets what the dashboard shows. Later readings from the tracker continue from there."""
    get_vehicle(db, user, vehicle_id)
    # The lock that incoming readings take, so none slips in between.
    state = db.scalar(select(VehicleState).where(VehicleState.vehicle_id == vehicle_id).with_for_update().execution_options(populate_existing=True))
    vehicle = state.vehicle
    audit.record(db, user, "changed", "vehicle", vehicle.name, f"odometer from {state.odometer_km:.0f} to {body.odometer_km:.0f} km")
    state.odometer_km = body.odometer_km
    state.odometer_offset_km = None if state.tracker_odometer_km is None else body.odometer_km - state.tracker_odometer_km
    if body.last_service_km is not None:
        vehicle.service_base_km = body.last_service_km
    recount_service(db, vehicle)
    db.commit()
    db.expire_all()
    return show_vehicle(vehicle_id, user, db)


@router.get("/vehicles/{vehicle_id}/device")
def get_device(vehicle_id: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    vehicle = get_vehicle(db, user, vehicle_id)
    return {"device_id": vehicle.device_id, "device_key": device_key(vehicle)}


@router.post("/vehicles/{vehicle_id}/device/rotate")
def rotate_device(vehicle_id: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    vehicle = get_vehicle(db, user, vehicle_id)
    vehicle.key_version += 1
    db.commit()
    return {"device_id": vehicle.device_id, "device_key": device_key(vehicle)}



# ---------- Remote commands ----------


def command_out(c: Command) -> sc.CommandOut:
    return sc.CommandOut(**{k: getattr(c, k) for k in sc.CommandOut.model_fields if k != "user_name"}, user_name=c.user.name if c.user else None)


@router.get("/vehicles/{vehicle_id}/commands", response_model=list[sc.CommandOut])
def list_commands(vehicle_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    get_vehicle(db, user, vehicle_id)
    expire_commands(db, vehicle_id)
    db.commit()
    query = select(Command).options(joinedload(Command.user)).where(Command.vehicle_id == vehicle_id).order_by(Command.id.desc()).limit(10)
    return [command_out(c) for c in db.scalars(query)]


@router.post("/vehicles/{vehicle_id}/commands", response_model=sc.CommandOut, status_code=201, dependencies=[Depends(later)])
def send_command(vehicle_id: int, body: sc.CommandIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    # Same lock that incoming readings take, so the checks below hold until the command is saved.
    db.execute(select(VehicleState.vehicle_id).where(VehicleState.vehicle_id == vehicle_id).with_for_update())
    vehicle = get_vehicle(db, user, vehicle_id)
    activity = vehicle_out(vehicle).activity
    if vehicle.status == "retired":
        raise HTTPException(409, "This vehicle is retired")
    if not vehicle.approved:
        raise HTTPException(409, "This vehicle must be approved before anyone can control it")
    if body.type not in supported(vehicle):
        raise HTTPException(409, "This vehicle's tracker cannot do that")
    if activity == "offline":
        raise HTTPException(409, "The vehicle is offline, so it cannot receive commands")
    if activity == "moving" and body.type in ("unlock", "engine_start", "engine_stop"):
        raise HTTPException(409, "Not allowed while the vehicle is moving")
    # A parked real vehicle may not have reported for an hour, and could have driven off since.
    if vehicle.tracker_uid and body.type == "engine_stop" and utcnow() - vehicle.state.last_seen > timedelta(seconds=settings.online_within_seconds):
        raise HTTPException(409, "The last report is too old to be sure the vehicle is standing still. Try again after its next report.")
    expire_commands(db, vehicle_id)
    db.flush()
    if db.scalar(select(Command.id).where(Command.vehicle_id == vehicle_id, Command.status.in_(("queued", "sent"))).limit(1)):
        raise HTTPException(409, "Another command is still in progress")
    params = {"temp_c": body.temp_c or 22} if body.type == "climate_on" else {}
    command = Command(vehicle_id=vehicle_id, user_id=user.id, type=body.type, params=params, status="queued")
    if vehicle.tracker_uid:
        command.status, command.sent_at = "sent", utcnow()
    db.add(command)
    db.commit()
    if vehicle.tracker_uid:
        dispatch(vehicle, command)
        db.commit()
    return command_out(command)
