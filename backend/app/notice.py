"""What a driver reads and accepts before the first trip by phone. The record keeps who, when and the exact words."""

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import FleetSettings, NoticeAccepted, Vehicle

MAX = 4000


def standard() -> str:
    return f"""What is recorded
While a trip is on, this phone sends the vehicle's location, route, speed and stops. Nothing is recorded before you start a trip or after you end it.

Why
To know where the company's vehicles are, to keep a record of trips, and for safe driving.

Who sees it
The people in your company who look after its vehicles.

How long it is kept
The detailed route is deleted after {get_settings().position_retention_days} days. The start, end, distance and driving score of each trip are kept.

Your rights
You can ask to see what is recorded about you, to have mistakes corrected, and to have it erased when it is no longer needed. You can also complain. Speak to your fleet manager first."""


def current(db: Session) -> tuple[str, str]:
    """The version and the words. Changing the words makes a new version, which every driver accepts again."""
    row = db.get(FleetSettings, 1)
    text = (row and row.notice) or standard()
    return hashlib.sha256(text.encode()).hexdigest()[:16], text


def accepted(db: Session, vehicle: Vehicle) -> bool:
    """Once for each driver, whatever they drive. For a vehicle without a driver, once for the vehicle."""
    who = NoticeAccepted.driver_id == vehicle.driver_id if vehicle.driver_id else (NoticeAccepted.vehicle_id == vehicle.id) & NoticeAccepted.driver_name.is_(None)
    return db.scalar(select(NoticeAccepted.id).where(who, NoticeAccepted.version == current(db)[0]).limit(1)) is not None


def accept(db: Session, vehicle: Vehicle) -> None:
    if not accepted(db, vehicle):
        version, text = current(db)
        db.add(NoticeAccepted(vehicle_id=vehicle.id, driver_id=vehicle.driver_id, vehicle_name=vehicle.name, driver_name=vehicle.driver.name if vehicle.driver else None, version=version, text=text))
