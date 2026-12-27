from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import schemas as sc
from ..access import found, sees_vehicle, whole_fleet_only
from ..db import get_db
from ..models import Geofence, GeofencePresence, User, Vehicle
from ..security import current_user, manager
from ..telemetry import reset_presence
router = APIRouter()


@router.get("/geofences", response_model=list[sc.GeofenceOut])
def list_geofences(user: User = Depends(current_user), db: Session = Depends(get_db)):
    counts = dict(db.execute(select(GeofencePresence.geofence_id, func.count()).join(Vehicle, Vehicle.id == GeofencePresence.vehicle_id).where(sees_vehicle(user)).group_by(GeofencePresence.geofence_id)).all())
    return [{**{k: getattr(z, k) for k in ("id", "name", "lat", "lng", "radius_m", "alert_on")}, "vehicles_inside": counts.get(z.id, 0)} for z in db.scalars(select(Geofence).order_by(Geofence.name))]


@router.post("/geofences", response_model=sc.GeofenceOut, status_code=201)
def create_geofence(body: sc.GeofenceIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    whole_fleet_only(user)  # zones are shared by every branch
    zone = Geofence(**body.model_dump())
    db.add(zone)
    db.flush()
    reset_presence(db, zone)
    db.commit()
    return zone


@router.put("/geofences/{zone_id}", response_model=sc.GeofenceOut)
def update_geofence(zone_id: int, body: sc.GeofenceIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    whole_fleet_only(user)  # zones are shared by every branch
    zone = found(db.get(Geofence, zone_id), "Zone")
    for k, v in body.model_dump().items():
        setattr(zone, k, v)
    reset_presence(db, zone)
    db.commit()
    return zone


@router.delete("/geofences/{zone_id}", status_code=204)
def delete_geofence(zone_id: int, user: User = Depends(manager), db: Session = Depends(get_db)):
    whole_fleet_only(user)  # zones are shared by every branch
    db.delete(found(db.get(Geofence, zone_id), "Zone"))
    db.commit()
