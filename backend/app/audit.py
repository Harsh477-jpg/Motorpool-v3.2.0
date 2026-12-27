"""The activity log: who added, changed or deleted what, and who signed in.

Changes are noticed when a request saves them, so no endpoint can forget to log. Readings from trackers and
background checks are left out, because no person is behind them.
"""

from datetime import timedelta

from sqlalchemy import delete, event, inspect
from sqlalchemy.orm import Session

from .db import utcnow
from .models import AuditEvent, Branch, Command, Document, Driver, FuelBill, Geofence, Maintenance, User, Vehicle, WorkingHours

KINDS = {
    Vehicle: "vehicle", Driver: "driver", User: "person", Branch: "branch", Geofence: "zone", Maintenance: "maintenance record", Document: "document", FuelBill: "fuel bill", Command: "command", WorkingHours: "working hours",
}
# Named without their values, because these are secret or only mean something to a computer.
NO_VALUES = {
    "password_hash": "password", "totp_secret": "two-step sign-in", "totp_enabled": "two-step sign-in", "key_version": "tracker key", "driver_id": "driver", "branch_id": "branch", "vehicle_id": "vehicle",
}
IGNORED = {"totp_last_step", "recovery_codes", "service_base_km", "session_id", "session_until", "phone_session_id", "phone_session_until", "email_code", "email_code_until", "email_code_tries", "created_by_id", "approved_by_id", "approved_at"}
KEEP = timedelta(days=365)


def record(db: Session, user: User, action: str, kind: str = "", name: str = "", detail: str = "") -> None:
    db.add(AuditEvent(user_id=user.id, user_name=user.name, action=action, kind=kind, name=name[:190], detail=detail[:500]))


def purge(db: Session) -> None:
    db.execute(delete(AuditEvent).where(AuditEvent.at < utcnow() - KEEP))
    db.commit()


def name_of(db: Session, row) -> str:
    if isinstance(row, (Vehicle, Driver, User, Branch, Geofence)):
        return row.name
    if isinstance(row, WorkingHours):
        return ""
    vehicle = db.get(Vehicle, row.vehicle_id)
    what = {Document: "type", Maintenance: "description", FuelBill: "filled_on", Command: "type"}[type(row)]
    return f"{str(getattr(row, what)).replace('_', ' ')} for {vehicle.name if vehicle else 'a deleted vehicle'}"


def _changes(row) -> str:
    out = []
    for attr in inspect(row).mapper.column_attrs:
        key = attr.key
        history = inspect(row).attrs[key].history
        if key in IGNORED or not history.has_changes():
            continue
        if key in NO_VALUES:
            text = NO_VALUES[key]
        else:
            show = lambda v: "nothing" if v in (None, "") else {True: "yes", False: "no"}[v] if isinstance(v, bool) else str(v)  # noqa: E731
            old = f" from {show(history.deleted[0])}" if history.deleted else ""
            text = f"{key.replace('_', ' ')}{old} to {show(history.added[0])}"
        if text not in out:
            out.append(text)
    return ", ".join(out)


@event.listens_for(Session, "before_flush")
def _notice(db: Session, *_) -> None:
    user = db.info.get("actor")
    if user is None:
        return
    rows = [("added", r) for r in db.new] + [("changed", r) for r in db.dirty] + [("deleted", r) for r in db.deleted]
    for action, row in rows:
        kind = KINDS.get(type(row))
        if kind is None or (kind == "command" and action != "added"):
            continue
        detail = _changes(row) if action == "changed" else ""
        if action == "changed" and not detail:
            continue
        record(db, user, "sent" if kind == "command" else action, kind, name_of(db, row), detail)
