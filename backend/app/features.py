"""The launch version: only what a fleet needs from its first day. The rest stays in place, one switch away under Settings."""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import FleetSettings, User
from .security import current_user

# Speeding, a lost signal, expiring papers, false positions and a tracker's own alarms stay. These wait.
LATER_ALERTS = ("engine_fault", "low_energy", "tyre_pressure", "low_battery", "overheating", "service_due", "after_hours", "geofence_enter", "geofence_exit")


def everything(db: Session) -> bool:
    row = db.get(FleetSettings, 1)
    return row.all_features if row else get_settings().demo_data


def later(_: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    """For endpoints that the launch version leaves out."""
    if not everything(db):
        raise HTTPException(403, "This part of Motorpool is switched off. An administrator can switch it on under Settings.")


def fleet_settings(db: Session) -> FleetSettings:
    row = db.get(FleetSettings, 1)
    if row is None:
        row = FleetSettings(id=1, all_features=get_settings().demo_data)
        db.add(row)
    return row
