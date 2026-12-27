"""For administrators: what is ready for real use and what is left, the activity log, and clearing the sample fleet."""

import time
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import audit, notify
from ..config import get_settings
from ..db import get_db, utcnow
from ..features import everything
from ..models import AuditEvent, Branch, Command, Driver, FleetSettings, Geofence, PushDevice, User, Vehicle, VehicleState
from ..security import admin
from ..seed import SAMPLE_LICENCE, ZONES
from .approvals import waiting_count

router = APIRouter()


def _count(db: Session, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def _some(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _hours_since(marker: str) -> float | None:
    """Hours since the backup container last touched this file, or None if it never did."""
    try:
        return (time.time() - Path(marker).stat().st_mtime) / 3600
    except OSError:
        return None


@router.get("/setup")
def status(me: User = Depends(admin), db: Session = Depends(get_db)):
    s, way, full = get_settings(), notify.available(), everything(db)
    real = Vehicle.simulated.is_(False) & (Vehicle.status != "retired")
    vehicles, sample = _count(db, Vehicle, real), _count(db, Vehicle, Vehicle.simulated)
    fresh = select(VehicleState.vehicle_id).where(VehicleState.last_seen > utcnow() - timedelta(days=1))
    phones, trackers = (_count(db, Vehicle, real, Vehicle.id.in_(fresh), Vehicle.phone.is_(x)) for x in (True, False))
    relays = db.scalar(select(func.count(func.distinct(Command.vehicle_id))).join(Vehicle, Vehicle.id == Command.vehicle_id).where(Vehicle.tracker_uid.is_not(None), Command.type == "engine_stop", Command.status == "succeeded")) or 0
    admins_without = _count(db, User, User.active, User.role == "admin", User.totp_enabled.is_(False))
    invited = _count(db, User, User.active, User.password_hash.startswith("!"))
    people, push_people = _count(db, User, User.active), db.scalar(select(func.count(func.distinct(PushDevice.user_id)))) or 0
    unconfirmed = _count(db, User, User.active, User.approved, User.email_verified_at.is_(None))
    waiting = waiting_count(db, me)
    texts = [name for key, name in (("sms", "SMS"), ("whatsapp", "WhatsApp")) if way[key]]

    items = [
        ("vehicles", "Your vehicles", vehicles > 0 and not sample, f"{_some(vehicles, 'vehicle', 'vehicles')} of yours" + (f", and {sample} made-up ones to remove" if sample else ""), "/vehicles"),
        ("drivers", "Your drivers", (n := _count(db, Driver, Driver.active, Driver.license_no.is_(None) | Driver.license_no.not_like(SAMPLE_LICENCE + "%"))) > 0, _some(n, "driver", "drivers"), "/drivers"),
        ("tracking", "Tracking", phones + trackers > 0, f"In the last day, {_some(trackers, 'vehicle', 'vehicles')} reported by tracker and {phones} by phone. Any phone can stand in until trackers arrive: open a vehicle and choose Tracker.", "/vehicles"),
        ("relay", "Engine control", relays > 0, f"Tested on {_some(relays, 'vehicle', 'vehicles')}. Needs a tracker with a relay, fitted by a professional.", None),
        ("notifications", "Notifications on phones and computers", push_people > 0, f"Switched on by {_some(push_people, 'person', 'people')}. Free, under Settings.", "/settings"),
        ("email", "Email", way["email"], "Set up" if way["email"] else "Needs a mail account in the .env file. Used for sign-up, alerts and password reset.", None),
        ("texts", "SMS and WhatsApp", bool(texts), f"{' and '.join(texts)} set up" if texts else "Optional. Needs a Twilio account in the .env file.", None),
        ("people", "People", people > 1, f"{_some(people, 'person', 'people')}" + (f". {invited} yet to choose a password" if invited else ""), "/settings"),
        ("two_step", "Two-step sign-in for administrators", not admins_without, "On for all" if not admins_without else f"Still off for {_some(admins_without, 'administrator', 'administrators')}", "/settings"),
        ("passwords", "Real set-up", not s.demo_data, "This is the demo, which runs on a password that everyone knows. The README shows how to start the real one." if s.demo_data else "The demo password does not work here", None),
        ("approvals", "Records checked against their papers", not waiting, "Nothing is waiting" if not waiting else f"{_some(waiting, 'record or person waits', 'records or people wait')} for approval", "/approvals"),
        ("addresses", "Confirmed email addresses", not unconfirmed, "All confirmed" if not unconfirmed else f"{_some(unconfirmed, 'person has', 'people have')} not confirmed theirs. A password link sent by email does it.", "/settings"),
        ("address", "Web address with HTTPS", s.public_url.startswith("https://"), s.public_url if s.public_url.startswith("https://") else "Runs on this computer only. The README shows a free test address, and how to set up a live server.", None),
    ]
    items.append(("notice", "Notice for drivers", own := bool((row := db.get(FleetSettings, 1)) and row.notice), "Written by your company" if own else "The standard words are in use. Add your company's name and whom drivers can contact, and have a lawyer read it. Under Settings.", "/settings"))
    if not full:  # not part of the launch version
        items = [i for i in items if i[0] not in ("relay", "texts")]
    if s.backup_marker:
        hours = _hours_since(s.backup_marker)
        items.append(("backup", "Nightly backup", hours is not None and hours < 26, "None yet" if hours is None else f"The newest is {hours:.0f} hours old", None))
        away = _hours_since(s.offsite_marker)
        items.append(("offsite", "A copy of each backup in a second place", away is not None and away < 26, "Not set up yet. Run deploy/offsite.sh setup on the server." if away is None else f"The newest encrypted copy is {away:.0f} hours old", None))
    else:
        items.append(("backup", "Nightly backup", False, "Starts with the live server set-up", None))
    return {"items": [{"key": k, "title": t, "done": bool(d), "detail": x, "path": p} for k, t, d, x, p in items], "sample_vehicles": sample}


@router.delete("/setup/sample", status_code=204)
def remove_sample(me: User = Depends(admin), db: Session = Depends(get_db)):
    """Deletes the made-up vehicles with their history, and the sample drivers, zones and branches that nothing else uses."""
    if not _count(db, Vehicle, Vehicle.simulated):
        raise HTTPException(409, "There are no made-up vehicles")
    n = db.execute(delete(Vehicle).where(Vehicle.simulated)).rowcount
    used = select(Vehicle.driver_id).where(Vehicle.driver_id.is_not(None))
    db.execute(delete(Driver).where(Driver.license_no.startswith(SAMPLE_LICENCE), Driver.id.not_in(used)))
    for name, lat, lng, *_ in ZONES:
        db.execute(delete(Geofence).where(Geofence.name == name, Geofence.lat == lat, Geofence.lng == lng))
    for branch in db.scalars(select(Branch).where(Branch.name.in_(("Head office", "Delivery depot")))).all():
        if not any(_count(db, m, m.branch_id == branch.id) for m in (Vehicle, Driver, User)):
            db.execute(delete(Branch).where(Branch.id == branch.id))
    audit.record(db, me, "removed the sample fleet", detail=f"{n} made-up vehicles")
    db.commit()


@router.get("/activity")
def activity(before: int | None = None, _: User = Depends(admin), db: Session = Depends(get_db)):
    """Newest first, 50 at a time. Pass the last id as `before` for older ones."""
    query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(50)
    if before is not None:
        query = query.where(AuditEvent.id < before)
    return [{k: getattr(e, k) for k in ("id", "at", "user_name", "action", "kind", "name", "detail")} for e in db.scalars(query)]
