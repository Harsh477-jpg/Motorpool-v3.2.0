"""Connects real GPS trackers through Traccar, which speaks their many protocols.

Traccar posts every position to /api/gateway/traccar. Commands go the other way, through Traccar's own API.
"""

import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import utcnow
from .models import Command, UnlinkedTracker, Vehicle
from .schemas import TelemetryIn, TraccarIn
from .telemetry import ingest, raise_event

log = logging.getLogger("motorpool")
KNOTS_TO_KMH = 1.852
MAX_UNLINKED = 200

# What a tracker reports as an alarm, and how it reads here. Speeding, zones and so on are worked out by this app instead.
ALARMS = {
    "sos": ("critical", "SOS button pressed"), "accident": ("critical", "The tracker detected a crash"), "powerCut": ("critical", "The tracker's power was cut"),
    "tow": ("critical", "The vehicle may be being towed"), "tampering": ("critical", "The tracker may have been tampered with"), "removing": ("critical", "The tracker was removed"),
    "jamming": ("critical", "The tracker's signal is being jammed"), "fuelLeak": ("critical", "Sudden drop in fuel"), "lowBattery": ("warning", "The tracker's own battery is low"),
}

# Trackers cannot start an engine or work the doors unless they are wired for it. What nearly all of them offer is a relay
# that stops the engine from running, so "start" here means "allow the engine to start again".
COMMANDS = {"engine_stop": "engineStop", "engine_start": "engineResume"}


def _number(value, low: float, high: float) -> float | None:
    """Trackers send odd values at times. A bad extra is dropped so that the position still counts."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if low <= value <= high else None


def _time(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def to_reading(data: TraccarIn, electric: bool) -> TelemetryIn:
    p, a = data.position, data.position.attributes
    speed = min(p.speed * KNOTS_TO_KMH, 400)
    ignition = a.get("ignition")
    if not isinstance(ignition, bool):  # not wired to the ignition: judge by movement
        ignition = a.get("motion") is True or speed > 5
    # Device time, not fix time: a parked tracker repeats its last fix but is still reporting.
    ts, now = _time(p.deviceTime) or _time(p.fixTime), utcnow()
    if ts is None or ts > now + timedelta(minutes=5):
        ts = now
    metres = _number(a.get("obdOdometer"), 1, 3e9) or _number(a.get("odometer"), 1, 3e9)
    fields = {
        "ts": ts, "lat": p.latitude, "lng": p.longitude, "speed_kmh": speed, "ignition": ignition, "heading": _number(p.course, 0, 360),
        "odometer_km": metres / 1000 if metres else None, "battery_v": _number(a.get("power"), 5, 60), "coolant_c": _number(a.get("coolantTemp"), -50, 200),
        "energy_pct": _number(a.get("energyLevel" if electric else "fuelLevel"), 0, 100),
    }
    if isinstance(a.get("dtcs"), str):
        fields["fault_code"] = (a["dtcs"].replace(",", " ").split() or [""])[0][:10]
    return TelemetryIn(**fields)


def receive(db: Session, data: TraccarIn) -> tuple[bool, str]:
    uid, p = data.device.uniqueId, data.position
    if p.latitude == 0 and p.longitude == 0:
        return False, "no position yet"
    vehicle = db.scalar(select(Vehicle).where(Vehicle.tracker_uid == uid))
    if vehicle is None:
        _remember(db, data)
        return False, "not linked to a vehicle"
    if vehicle.status == "retired":
        return False, "vehicle is retired"
    if not vehicle.approved:
        return False, "vehicle is not approved yet"
    if not p.valid:  # no satellites, such as in a basement. It still reports, from the last place it was sure of.
        if vehicle.state.lat is None:
            return False, "no position yet"
        p.latitude, p.longitude, p.speed = vehicle.state.lat, vehicle.state.lng, 0
    alarms = [x.strip() for x in str(p.attributes.get("alarm") or "").split(",")]
    reading = to_reading(data, vehicle.fuel_type == "electric")
    vehicle.phone = False
    accepted = ingest(db, vehicle, reading, harsh_brakes="hardBraking" in alarms, harsh_accels="hardAcceleration" in alarms)
    if accepted:
        for alarm in alarms:
            if alarm in ALARMS:
                severity, message = ALARMS[alarm]
                raise_event(db, vehicle.id, f"tracker_{alarm}", severity, message, reading.ts, p.latitude, p.longitude)
    _confirm(db, vehicle, p.attributes)
    return accepted, "ok" if accepted else "already known"


def _remember(db: Session, data: TraccarIn) -> None:
    uid, p = data.device.uniqueId, data.position
    row = db.get(UnlinkedTracker, uid)
    if row is None:
        if (db.scalar(select(func.count()).select_from(UnlinkedTracker)) or 0) >= MAX_UNLINKED:
            return
        row = UnlinkedTracker(uid=uid)
        db.add(row)
    row.protocol, row.last_seen, row.lat, row.lng = (p.protocol or None) and p.protocol[:30], utcnow(), p.latitude, p.longitude


# ---------- Commands ----------


def supported(vehicle: Vehicle) -> list[str]:
    if vehicle.phone:  # it knows where it is, but is not wired to anything
        return []
    if vehicle.tracker_uid:
        return list(COMMANDS) if get_settings().traccar_url and get_settings().traccar_token else []
    return ["lock", "unlock", "engine_start", "engine_stop", "climate_on", "climate_off", "horn_lights"]


def dispatch(vehicle: Vehicle, command: Command) -> None:
    """Hands a command to Traccar. The tracker's own answer arrives later, with a position."""
    s = get_settings()
    try:
        with httpx.Client(base_url=s.traccar_url.rstrip("/"), headers={"Authorization": f"Bearer {s.traccar_token}"}, timeout=10) as client:
            # Not ?uniqueId=, which Traccar answers with an error when signed in with its service token.
            devices = client.get("/api/devices", params={"all": "true", "keyword": vehicle.tracker_uid})
            devices.raise_for_status()
            device = next((d["id"] for d in devices.json() if d["uniqueId"] == vehicle.tracker_uid), None)
            if device is None:
                raise LookupError("Traccar does not know this tracker")
            # noQueue: a command must never wait for a tracker to come back and then take effect on a moving vehicle.
            reply = client.post("/api/commands/send", json={"deviceId": device, "type": COMMANDS[command.type], "attributes": {"noQueue": True}})
            if reply.status_code != 200:
                raise LookupError("The tracker is not connected right now, or does not support this")
    except (httpx.HTTPError, LookupError, ValueError) as e:
        log.warning("Command %s for tracker %s failed: %s", command.type, vehicle.tracker_uid, e)
        detail = str(e) if isinstance(e, LookupError) else "The tracker server could not be reached"
        command.status, command.detail, command.completed_at = "failed", detail[:255], utcnow()


def _confirm(db: Session, vehicle: Vehicle, attributes: dict) -> None:
    """Trackers confirm in one of two ways: a text answer, or the state of the engine relay."""
    result, blocked = attributes.get("result"), attributes.get("blocked")
    if result is None and not isinstance(blocked, bool):
        return
    command = db.scalar(select(Command).where(Command.vehicle_id == vehicle.id, Command.status == "sent").order_by(Command.id.desc()).limit(1).with_for_update())
    if command is None:
        return
    if isinstance(blocked, bool) and blocked == (command.type == "engine_stop"):
        command.status, command.detail, command.completed_at = "succeeded", "Confirmed by the tracker", utcnow()
    elif result is not None:
        text = str(result)
        bad = any(word in text.lower() for word in ("fail", "error", "invalid", "unsupport", "refuse", "illegal"))
        command.status, command.detail, command.completed_at = "failed" if bad else "succeeded", text[:255], utcnow()
