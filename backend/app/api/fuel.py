from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .. import schemas as sc
from ..access import found, get_vehicle, sees_vehicle
from ..config import get_settings
from ..db import get_db, utcnow
from ..genuine import bill_problem
from ..models import FuelBill, User, Vehicle
from ..security import current_user, manager
from .approvals import change, entered

UNITS = {"petrol": "L", "diesel": "L", "cng": "kg", "electric": "kWh"}
router = APIRouter()


def km_per_unit(bills: list[FuelBill]) -> dict[int, float]:
    """Full tank to full tank, for one vehicle: the distance between them over everything filled since the first."""
    out, last_full, used = {}, None, 0.0
    for bill in sorted(bills, key=lambda b: (b.odometer_km, b.id)):
        used += bill.quantity
        if bill.full_tank:
            if last_full is not None and bill.odometer_km > last_full:
                out[bill.id] = (bill.odometer_km - last_full) / used
            last_full, used = bill.odometer_km, 0.0
    return out


@router.get("/fuel", response_model=list[sc.FuelOut])
def list_fuel(vehicle_id: int | None = None, limit: int = Query(300, ge=1, le=1000), user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(FuelBill).join(Vehicle).options(joinedload(FuelBill.vehicle)).where(sees_vehicle(user)).order_by(FuelBill.filled_on.desc(), FuelBill.id.desc()).limit(limit)
    if vehicle_id:
        query = query.where(FuelBill.vehicle_id == vehicle_id)
    bills = db.scalars(query).all()
    economy: dict[int, float] = {}
    by_vehicle: dict[int, list[FuelBill]] = {}
    for bill in db.scalars(select(FuelBill).where(FuelBill.approved_at.is_not(None), FuelBill.vehicle_id.in_({b.vehicle_id for b in bills}))):
        by_vehicle.setdefault(bill.vehicle_id, []).append(bill)
    for group in by_vehicle.values():
        economy |= km_per_unit(group)
    return [_out(b, economy.get(b.id)) for b in bills]


def _get(db: Session, user: User, bill_id: int) -> FuelBill:
    return found(db.scalar(select(FuelBill).join(Vehicle).where(FuelBill.id == bill_id, sees_vehicle(user))), "Fuel bill")


def _check(db: Session, vehicle: Vehicle, body: sc.FuelIn, own_id: int | None = None) -> None:
    if not vehicle.approved:
        raise HTTPException(409, "This vehicle must be approved before it can have fuel bills")
    others = [b for b in db.scalars(select(FuelBill).where(FuelBill.vehicle_id == vehicle.id)) if b.id != own_id]
    problem = bill_problem(body, others, vehicle.fuel_type, vehicle.year, vehicle.tank_capacity, utcnow().astimezone(get_settings().tz).date())
    if problem:
        raise HTTPException(422, problem)


def _out(b: FuelBill, economy: float | None) -> dict:
    extra = {"vehicle_name": b.vehicle.name, "plate": b.vehicle.plate, "unit": UNITS[b.vehicle.fuel_type], "km_per_unit": economy}
    return {**{k: getattr(b, k) for k in sc.FuelOut.model_fields if k not in extra}, **extra}


@router.post("/fuel", response_model=sc.FuelOut, status_code=201)
def create_fuel(body: sc.FuelIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    _check(db, get_vehicle(db, user, body.vehicle_id), body)
    bill = FuelBill(**body.model_dump())
    entered(bill, user)
    db.add(bill)
    db.commit()
    return _out(bill, None)


@router.put("/fuel/{bill_id}", response_model=sc.FuelOut)
def update_fuel(bill_id: int, body: sc.FuelIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    bill = _get(db, user, bill_id)
    vehicle = get_vehicle(db, user, body.vehicle_id)
    _check(db, vehicle, body, bill.id)
    change(bill, body.model_dump(), user)
    bill.vehicle = vehicle
    db.commit()
    return _out(bill, None)


@router.delete("/fuel/{bill_id}", status_code=204)
def delete_fuel(bill_id: int, user: User = Depends(manager), db: Session = Depends(get_db)):
    db.delete(_get(db, user, bill_id))
    db.commit()
