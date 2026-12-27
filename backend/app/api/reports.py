from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..access import sees_alert, sees_vehicle
from ..config import get_settings
from ..db import get_db, utcnow
from ..features import later
from ..models import Alert, Driver, FuelBill, Maintenance, Trip, User, Vehicle, VehicleState
from ..security import current_user
from .alerts import shown
from .approvals import waiting_count
from .trips import day_range

settings = get_settings()
router = APIRouter()


@router.get("/summary")
def summary(user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = utcnow().astimezone(settings.tz).date()
    lo, hi = day_range(today, today)
    km, trips = db.execute(select(func.coalesce(func.sum(Trip.distance_km), 0), func.count()).select_from(Trip).join(Vehicle, Vehicle.id == Trip.vehicle_id).where(sees_vehicle(user), Trip.started_at >= lo, Trip.started_at < hi)).one()
    counts = dict(db.execute(select(Alert.severity, func.count()).select_from(Alert).outerjoin(Vehicle, Vehicle.id == Alert.vehicle_id).outerjoin(Driver, Driver.id == Alert.driver_id)
                          .where(Alert.acknowledged_at.is_(None), sees_alert(user), shown(db)).group_by(Alert.severity)).all())
    return {"distance_today_km": km, "trips_today": trips, "waiting": waiting_count(db, user), "open_alerts": sum(counts.values()), "critical_alerts": counts.get("critical", 0)}


@router.get("/reports", dependencies=[Depends(later)])
def reports(start: date, end: date, user: User = Depends(current_user), db: Session = Depends(get_db)):
    lo, hi = day_range(start, end)
    days = {start + timedelta(days=i): {"distance_km": 0.0, "trips": 0} for i in range((end - start).days + 1)}
    vehicles: dict[int, dict] = {}
    rows = db.execute(
        select(Trip.started_at, Trip.ended_at, Trip.distance_km, Trip.idle_seconds, Trip.speeding_events, Trip.harsh_brakes, Trip.harsh_accels, Vehicle.id, Vehicle.name, Vehicle.plate, VehicleState.last_seen)
        .join(Vehicle, Vehicle.id == Trip.vehicle_id).join(VehicleState, VehicleState.vehicle_id == Vehicle.id).where(sees_vehicle(user), Trip.started_at >= lo, Trip.started_at < hi)
    )
    for r in rows:
        day = days[r.started_at.astimezone(settings.tz).date()]
        day["distance_km"] += r.distance_km
        day["trips"] += 1
        v = vehicles.setdefault(r.id, _empty_row(r.id, r.name, r.plate))
        v["distance_km"] += r.distance_km
        v["trips"] += 1
        v["idle_seconds"] += r.idle_seconds
        v["driving_seconds"] += max(0, ((r.ended_at or r.last_seen or r.started_at) - r.started_at).total_seconds() - r.idle_seconds)
        v["speeding_events"] += r.speeding_events
        v["harsh_events"] += r.harsh_brakes + r.harsh_accels
    fuel = db.execute(
        select(Vehicle.id, Vehicle.name, Vehicle.plate, func.sum(FuelBill.amount)).join(FuelBill, FuelBill.vehicle_id == Vehicle.id)
        .where(sees_vehicle(user), FuelBill.approved_at.is_not(None), FuelBill.filled_on >= start, FuelBill.filled_on <= end).group_by(Vehicle.id, Vehicle.name, Vehicle.plate)
    ).all()
    for id_, name, plate, amount in fuel:
        vehicles.setdefault(id_, _empty_row(id_, name, plate))["fuel_cost"] = amount
    cost = db.scalar(
        select(func.coalesce(func.sum(Maintenance.cost), 0)).join(Vehicle, Vehicle.id == Maintenance.vehicle_id)
        .where(sees_vehicle(user), Maintenance.service_date >= start, Maintenance.service_date <= end)
    )
    return {
        "days": [{"date": d, **v} for d, v in days.items()],
        "vehicles": sorted(vehicles.values(), key=lambda v: -v["distance_km"]),
        "maintenance_cost": cost, "fuel_cost": sum(f[3] for f in fuel),
    }


def _empty_row(id_: int, name: str, plate: str) -> dict:
    return {"vehicle_id": id_, "name": name, "plate": plate, "distance_km": 0.0, "trips": 0, "driving_seconds": 0.0, "idle_seconds": 0.0, "speeding_events": 0, "harsh_events": 0, "fuel_cost": 0.0}
