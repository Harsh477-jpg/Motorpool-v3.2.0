import csv
import io
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .. import schemas as sc
from ..access import found, sees_vehicle
from ..config import get_settings
from ..db import get_db
from ..models import Position, Trip, User, Vehicle
from ..security import current_user

settings = get_settings()
router = APIRouter()


def day_range(start: date, end: date) -> tuple[datetime, datetime]:
    """Whole days in the fleet's own time zone, end day included."""
    if end < start:
        raise HTTPException(422, "The end date is before the start date")
    if (end - start).days > 366:
        raise HTTPException(422, "Choose a range of one year or less")
    return datetime.combine(start, time.min, settings.tz), datetime.combine(end + timedelta(days=1), time.min, settings.tz)


def trip_fields(t: Trip) -> dict:
    fields = {k: getattr(t, k) for k in sc.TripOut.model_fields if k not in ("vehicle_name", "plate", "driver_name")}
    fields.update(vehicle_name=t.vehicle.name, plate=t.vehicle.plate, driver_name=t.driver.name if t.driver else None)
    return fields


def trips_query(user: User, start: date, end: date, vehicle_id: int | None, driver_id: int | None):
    lo, hi = day_range(start, end)
    query = select(Trip).join(Vehicle, Vehicle.id == Trip.vehicle_id).options(joinedload(Trip.vehicle), joinedload(Trip.driver)).where(sees_vehicle(user), Trip.started_at >= lo, Trip.started_at < hi)
    if vehicle_id:
        query = query.where(Trip.vehicle_id == vehicle_id)
    if driver_id:
        query = query.where(Trip.driver_id == driver_id)
    return query.order_by(Trip.started_at.desc())


@router.get("/trips", response_model=list[sc.TripOut])
def list_trips(start: date, end: date, vehicle_id: int | None = None, driver_id: int | None = None, limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0),
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [trip_fields(t) for t in db.scalars(trips_query(user, start, end, vehicle_id, driver_id).limit(limit).offset(offset))]


def csv_safe(value):
    """Stops spreadsheet programs from running a text cell as a formula."""
    return "'" + value if isinstance(value, str) and value[:1] in "=+-@\t\r" and value else value


@router.get("/trips.csv")
def export_trips(start: date, end: date, vehicle_id: int | None = None, driver_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Vehicle", "Plate", "Driver", "Started", "Ended", "Distance km", "Max speed km/h", "Idle min", "Harsh brakes", "Harsh accelerations", "Speeding events", "Score"])
    local = lambda d: d.astimezone(settings.tz).strftime("%Y-%m-%d %H:%M:%S") if d else ""  # noqa: E731
    for t in db.scalars(trips_query(user, start, end, vehicle_id, driver_id)):
        row = [t.vehicle.name, t.vehicle.plate, t.driver.name if t.driver else "", local(t.started_at), local(t.ended_at), round(t.distance_km, 2), round(t.max_speed_kmh),
               round(t.idle_seconds / 60, 1), t.harsh_brakes, t.harsh_accels, t.speeding_events, "" if t.score is None else t.score]
        writer.writerow([csv_safe(v) for v in row])
    return Response("\ufeff" + out.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="trips-{start}-to-{end}.csv"'})


@router.get("/trips/{trip_id}", response_model=sc.TripDetail)
def get_trip(trip_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    trip = found(db.scalar(select(Trip).join(Vehicle, Vehicle.id == Trip.vehicle_id).options(joinedload(Trip.vehicle), joinedload(Trip.driver)).where(Trip.id == trip_id, sees_vehicle(user))), "Trip")
    points = db.scalars(select(Position).where(Position.trip_id == trip_id).order_by(Position.ts)).all()
    return {**trip_fields(trip), "points": points}
