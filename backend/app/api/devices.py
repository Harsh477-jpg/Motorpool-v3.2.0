"""Where trackers report, directly or through Traccar."""

import hmac
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import notice
from .. import schemas as sc
from ..access import found
from ..config import get_settings
from ..db import get_db, utcnow
from ..gateway import receive
from ..models import Command, UnlinkedTracker, User, Vehicle
from ..security import admin, current_device
from ..telemetry import expire_commands, ingest

router = APIRouter()


@router.get("/device")
def whoami(vehicle: Vehicle = Depends(current_device), db: Session = Depends(get_db)):
    """Lets the phone page show which vehicle it is sharing for."""
    version, text = notice.current(db)
    return {"name": vehicle.name, "plate": vehicle.plate, "driver": vehicle.driver.name if vehicle.driver else None, "notice": {"version": version, "text": text, "accepted": notice.accepted(db, vehicle)}}


@router.post("/device/notice", status_code=204)
def accept_notice(body: sc.NoticeIn, vehicle: Vehicle = Depends(current_device), db: Session = Depends(get_db)):
    if body.version != notice.current(db)[0]:
        raise HTTPException(409, "The notice has changed. Please read it again.")
    notice.accept(db, vehicle)
    db.commit()


@router.post("/device/telemetry", response_model=sc.TelemetryReply)
def telemetry(body: sc.TelemetryIn, x_tracker: str = Header(""), vehicle: Vehicle = Depends(current_device), db: Session = Depends(get_db)):
    if body.ts and body.ts > utcnow() + timedelta(minutes=5):
        raise HTTPException(422, "The reading is dated in the future. Check the tracker's clock.")
    if x_tracker == "phone" and not notice.accepted(db, vehicle):
        raise HTTPException(403, "The driver has to accept the notice about location sharing first. If you do not see it, update the Motorpool app.")
    vehicle.phone = x_tracker == "phone"
    accepted = ingest(db, vehicle, body)
    expire_commands(db, vehicle.id)
    db.flush()
    pending = db.scalars(select(Command).where(Command.vehicle_id == vehicle.id, Command.status == "queued").order_by(Command.id).with_for_update()).all()
    for command in pending:
        command.status, command.sent_at = "sent", utcnow()
    db.commit()
    return {"accepted": accepted, "commands": pending}


@router.post("/device/commands/{command_id}/result", status_code=204)
def command_result(command_id: int, body: sc.CommandResult, vehicle: Vehicle = Depends(current_device), db: Session = Depends(get_db)):
    query = select(Command).where(Command.id == command_id, Command.vehicle_id == vehicle.id).with_for_update()
    command = found(db.scalar(query), "Command")
    if command.status == "sent":
        command.status, command.detail, command.completed_at = "succeeded" if body.ok else "failed", body.detail, utcnow()
        db.commit()


# ---------- Traccar ----------


@router.post("/gateway/traccar")
def traccar(body: sc.TraccarIn, x_gateway_key: str = Header(""), db: Session = Depends(get_db)):
    """Every position from every tracker arrives here. Anything unusable gets a polite answer, or Traccar would keep repeating it."""
    key = get_settings().gateway_key
    if not key or not hmac.compare_digest(key.encode(), x_gateway_key.encode()):
        raise HTTPException(401, "Wrong gateway key")
    accepted, reason = receive(db, body)
    db.commit()
    return {"accepted": accepted, "reason": reason}


@router.get("/trackers/unlinked")
def unlinked(_: User = Depends(admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(UnlinkedTracker).order_by(UnlinkedTracker.last_seen.desc()))
    return {"enabled": bool(get_settings().gateway_key), "trackers": [{"uid": r.uid, "protocol": r.protocol, "last_seen": r.last_seen, "lat": r.lat, "lng": r.lng} for r in rows]}


@router.delete("/trackers/unlinked/{uid}", status_code=204)
def forget_unlinked(uid: str, _: User = Depends(admin), db: Session = Depends(get_db)):
    db.execute(delete(UnlinkedTracker).where(UnlinkedTracker.uid == uid))
    db.commit()
