from collections import defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import notice
from .. import schemas as sc
from ..access import check_links, get_driver, sees_driver, sees_vehicle
from ..config import get_settings
from ..db import get_db, utcnow
from ..models import Driver, NoticeAccepted, Trip, User, Vehicle
from ..security import current_user, manager
from ..telemetry import check_licences
from .approvals import change, entered

router = APIRouter()


@router.get("/drivers", response_model=list[sc.DriverStats])
def list_drivers(days: int = Query(30, ge=1, le=366), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Driver list with totals. The score is weighted by distance, so short trips do not dominate."""
    since = utcnow() - timedelta(days=days)
    stats = {
        r.driver_id: r
        for r in db.execute(
            select(
                Trip.driver_id, func.count().label("trips"), func.sum(Trip.distance_km).label("km"), func.sum(Trip.speeding_events).label("speeding"),
                func.sum(Trip.harsh_brakes + Trip.harsh_accels).label("harsh"), (func.sum(Trip.score * Trip.distance_km) / func.sum(Trip.distance_km)).label("score"),
            ).where(Trip.started_at >= since, Trip.ended_at.is_not(None), Trip.driver_id.is_not(None)).group_by(Trip.driver_id)
        )
    }
    vehicles: dict[int, list[str]] = defaultdict(list)
    for v in db.scalars(select(Vehicle).where(Vehicle.driver_id.is_not(None), Vehicle.status != "retired", sees_vehicle(user))):
        vehicles[v.driver_id].append(v.name)
    agreed = dict(db.execute(select(NoticeAccepted.driver_id, func.max(NoticeAccepted.accepted_at)).where(NoticeAccepted.version == notice.current(db)[0], NoticeAccepted.driver_id.is_not(None)).group_by(NoticeAccepted.driver_id)).all())
    out = []
    for d in db.scalars(select(Driver).where(sees_driver(user)).order_by(Driver.name)):
        r = stats.get(d.id)
        shown = sc.DriverOut.model_validate(d).model_dump()
        if user.role == "viewer" and d.license_no:  # personal data, and nobody who only looks needs it
            shown["license_no"] = "…" + d.license_no[-4:]
        out.append(sc.DriverStats(
            **shown, notice_accepted_at=agreed.get(d.id), vehicle=", ".join(vehicles[d.id]) or None, trips=r.trips if r else 0, distance_km=float(r.km) if r else 0,
            score=round(r.score) if r and r.score is not None else None, speeding_events=int(r.speeding) if r else 0, harsh_events=int(r.harsh) if r else 0,
        ))
    return out


@router.post("/drivers", response_model=sc.DriverOut, status_code=201)
def create_driver(body: sc.DriverIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    fields = body.model_dump()
    check_links(db, user, fields)
    driver = Driver(**fields)
    entered(driver, user)
    db.add(driver)
    _after_change(db)
    db.commit()
    return driver


@router.put("/drivers/{driver_id}", response_model=sc.DriverOut)
def update_driver(driver_id: int, body: sc.DriverIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    driver = get_driver(db, user, driver_id)
    fields = body.model_dump()
    check_links(db, user, fields)
    change(driver, fields, user)
    if not driver.active:
        for vehicle in db.scalars(select(Vehicle).where(Vehicle.driver_id == driver_id)):
            vehicle.driver_id = None
    _after_change(db)
    db.commit()
    return driver



def _after_change(db: Session) -> None:
    """A new licence date should raise or clear its alert at once."""
    now = utcnow()
    db.flush()
    check_licences(db, now.astimezone(get_settings().tz).date(), now)
