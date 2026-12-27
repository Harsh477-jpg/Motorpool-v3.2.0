from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .. import schemas as sc
from ..access import found, get_vehicle, sees_vehicle
from ..db import get_db
from ..models import Maintenance, User, Vehicle
from ..security import current_user, manager
from ..telemetry import recount_service

router = APIRouter()


@router.get("/maintenance", response_model=list[sc.MaintenanceOut])
def list_maintenance(vehicle_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(Maintenance).join(Vehicle, Vehicle.id == Maintenance.vehicle_id).where(sees_vehicle(user)).options(joinedload(Maintenance.vehicle)).order_by(Maintenance.service_date.desc(), Maintenance.id.desc()).limit(500)
    if vehicle_id:
        query = query.where(Maintenance.vehicle_id == vehicle_id)
    return [maintenance_fields(m) for m in db.scalars(query)]


def maintenance_fields(m: Maintenance) -> dict:
    return {**{k: getattr(m, k) for k in sc.MaintenanceOut.model_fields if k not in ("vehicle_name", "plate")}, "vehicle_name": m.vehicle.name, "plate": m.vehicle.plate}


@router.post("/maintenance", response_model=sc.MaintenanceOut, status_code=201)
def create_maintenance(body: sc.MaintenanceIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    vehicle = get_vehicle(db, user, body.vehicle_id)
    record = Maintenance(**body.model_dump())
    db.add(record)
    recount_service(db, vehicle)
    db.commit()
    return maintenance_fields(record)


@router.put("/maintenance/{record_id}", response_model=sc.MaintenanceOut)
def update_maintenance(record_id: int, body: sc.MaintenanceIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    record = _get(db, user, record_id)
    before, vehicle = record.vehicle, get_vehicle(db, user, body.vehicle_id)
    for k, v in body.model_dump(exclude={"vehicle_id"}).items():
        setattr(record, k, v)
    record.vehicle = vehicle
    for each in {before, vehicle}:  # it may have been entered for the wrong vehicle
        recount_service(db, each)
    db.commit()
    return maintenance_fields(record)


@router.delete("/maintenance/{record_id}", status_code=204)
def delete_maintenance(record_id: int, user: User = Depends(manager), db: Session = Depends(get_db)):
    record = _get(db, user, record_id)
    vehicle = record.vehicle
    db.delete(record)
    recount_service(db, vehicle)
    db.commit()


def _get(db: Session, user: User, record_id: int) -> Maintenance:
    return found(db.scalar(select(Maintenance).join(Vehicle, Vehicle.id == Maintenance.vehicle_id).where(Maintenance.id == record_id, sees_vehicle(user))), "Maintenance record")
