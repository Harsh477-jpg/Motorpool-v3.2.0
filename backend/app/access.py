"""Who may see what. People with a branch see that branch only; everyone else sees the whole fleet."""

from fastapi import HTTPException
from sqlalchemy import and_, or_, select, true
from sqlalchemy.orm import Session, joinedload

from .config import get_settings
from .db import utcnow
from .models import Alert, Branch, Driver, User, Vehicle

VEHICLE_QUERY = select(Vehicle).options(joinedload(Vehicle.state), joinedload(Vehicle.driver))


def found(row, what: str):
    if row is None:
        raise HTTPException(404, f"{what} not found")
    return row


def sees_vehicle(user: User):
    return true() if user.branch_id is None else Vehicle.branch_id == user.branch_id


def sees_driver(user: User):
    return true() if user.branch_id is None else Driver.branch_id == user.branch_id


def sees_alert(user: User):
    """For queries that outer-join both Vehicle and Driver to Alert."""
    if user.branch_id is None:
        return true()
    return or_(Vehicle.branch_id == user.branch_id, and_(Alert.vehicle_id.is_(None), Driver.branch_id == user.branch_id))


def get_vehicle(db: Session, user: User, vehicle_id: int) -> Vehicle:
    # Another branch's vehicle looks the same as one that does not exist.
    return found(db.scalar(VEHICLE_QUERY.where(Vehicle.id == vehicle_id, sees_vehicle(user))), "Vehicle")


def get_driver(db: Session, user: User, driver_id: int) -> Driver:
    return found(db.scalar(select(Driver).where(Driver.id == driver_id, sees_driver(user))), "Driver")


def check_links(db: Session, user: User, fields: dict, current: Vehicle | Driver | None = None) -> None:
    """Stops a branch manager from moving records between branches or picking another branch's driver."""
    if user.branch_id is not None:
        fields["branch_id"] = user.branch_id
    elif fields.get("branch_id") is not None and db.get(Branch, fields["branch_id"]) is None:
        raise HTTPException(422, "That branch does not exist")
    driver_id = fields.get("driver_id")
    if driver_id is not None and driver_id != getattr(current, "driver_id", None):
        driver = db.scalar(select(Driver).where(Driver.id == driver_id, sees_driver(user)))
        if driver is None:
            raise HTTPException(422, "That driver does not exist")
        if not driver.approved:
            raise HTTPException(409, f"{driver.name} cannot drive a vehicle until their licence has been approved")
        if driver.license_expiry and driver.license_expiry < utcnow().astimezone(get_settings().tz).date():
            raise HTTPException(409, f"{driver.name}'s driving licence has expired")


def whole_fleet_only(user: User) -> None:
    if user.branch_id is not None:
        raise HTTPException(403, "Only people who see the whole fleet can do this")
