from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, true
from sqlalchemy.orm import Session, contains_eager

from .. import schemas as sc
from ..access import found, sees_alert
from ..db import get_db, utcnow
from ..features import LATER_ALERTS, everything
from ..models import Alert, Driver, User, Vehicle
from ..security import current_user, manager
router = APIRouter()


@router.get("/alerts", response_model=list[sc.AlertOut])
def list_alerts(open_only: bool = True, vehicle_id: int | None = None, limit: int = Query(200, ge=1, le=500), user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = alerts_query(user).where(shown(db)).options(contains_eager(Alert.vehicle), contains_eager(Alert.driver)).order_by(Alert.created_at.desc(), Alert.id.desc()).limit(limit)
    if open_only:
        query = query.where(Alert.acknowledged_at.is_(None))
    if vehicle_id:
        query = query.where(Alert.vehicle_id == vehicle_id)
    names = ("vehicle_name", "plate", "driver_name")
    return [
        {
            **{k: getattr(a, k) for k in sc.AlertOut.model_fields if k not in names},
            "vehicle_name": a.vehicle.name if a.vehicle else None, "plate": a.vehicle.plate if a.vehicle else None, "driver_name": a.driver.name if a.driver else None,
        }
        for a in db.scalars(query)
    ]


def shown(db: Session):
    """The launch version leaves out alerts about things it does not show, also older ones."""
    return true() if everything(db) else Alert.type.not_in(LATER_ALERTS)


def alerts_query(user: User):
    return select(Alert).outerjoin(Vehicle, Vehicle.id == Alert.vehicle_id).outerjoin(Driver, Driver.id == Alert.driver_id).where(sees_alert(user))


@router.post("/alerts/{alert_id}/acknowledge", status_code=204)
def acknowledge(alert_id: int, user: User = Depends(manager), db: Session = Depends(get_db)):
    alert = found(db.scalar(alerts_query(user).where(Alert.id == alert_id)), "Alert")
    if alert.acknowledged_at is None:
        alert.acknowledged_at, alert.acknowledged_by = utcnow(), user.id
        db.commit()
