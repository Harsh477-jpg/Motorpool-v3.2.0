"""Turns raw tracker readings into vehicle state, trips and alerts."""

import math
from datetime import date, datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import utcnow
from .features import LATER_ALERTS, everything
from .models import Alert, Command, Document, Driver, Geofence, GeofencePresence, Maintenance, Position, Trip, Vehicle, VehicleState, WorkingHours
from .schemas import TelemetryIn

HARSH_KMH_PER_S = 10  # about 2.8 m/s2
SERVICE_WARNING_KM = 500
INSURANCE_WARNING_DAYS = 15
DOCUMENT_WARNING_DAYS = 30
LICENCE_WARNING_DAYS = 30
TRIP_GAP = timedelta(minutes=30)
MIN_TRIP_KM = 0.1
# Nothing on the road moves like this, so the position is wrong or made up.
MAX_KMH = 250
JUMP_M = 500
BELIEVE_AFTER = 3  # so many readings in a row from one new place mean the vehicle really is there

OPTIONAL_FIELDS = (
    "heading", "locked", "climate_on", "climate_temp_c", "energy_pct", "battery_v", "coolant_c",
    "tyre_fl_psi", "tyre_fr_psi", "tyre_rl_psi", "tyre_rr_psi",
)
DOCUMENT_NAMES = {"permit": "Permit", "puc": "Pollution certificate", "fitness": "Fitness certificate", "registration": "Registration", "road_tax": "Road tax", "other": "Document"}
TYRES = {"tyre_fl_psi": "front left", "tyre_fr_psi": "front right", "tyre_rl_psi": "rear left", "tyre_rr_psi": "rear right"}


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(min(1, h)))


def add_leg(trip: Trip, *, seconds: float, km: float, old_speed: float, speed: float, limit: float, energy_drop: float) -> None:
    """Adds one reading's worth of driving to a trip."""
    trip.distance_km += km
    trip.max_speed_kmh = max(trip.max_speed_kmh, speed)
    trip.energy_used_pct += max(0, energy_drop)
    if speed < 1 and old_speed < 1:
        trip.idle_seconds += seconds
    # Readings far apart say nothing about how sharply the speed changed.
    if 0 < seconds <= 10:
        rate = (speed - old_speed) / seconds
        trip.harsh_accels += rate >= HARSH_KMH_PER_S
        trip.harsh_brakes += rate <= -HARSH_KMH_PER_S
    trip.speeding_events += old_speed <= limit < speed


def score_trip(trip: Trip) -> int:
    """100 is a clean trip. Penalties are per 10 km, so long trips are not punished for their length."""
    per_10km = 10 / max(trip.distance_km, 5)
    penalty = (6 * trip.speeding_events + 4 * trip.harsh_brakes + 3 * trip.harsh_accels) * per_10km
    return max(0, round(100 - penalty))


def close_trip(db: Session, trip: Trip, at: datetime) -> None:
    if trip.distance_km < MIN_TRIP_KM:
        db.delete(trip)  # engine was started but the vehicle did not go anywhere
        return
    trip.ended_at = at
    trip.score = score_trip(trip)


def open_condition(db: Session, vehicle_id: int, type_: str) -> Alert | None:
    return db.scalar(select(Alert).where(Alert.vehicle_id == vehicle_id, Alert.type == type_, Alert.resolved_at.is_(None)).limit(1))


def raise_event(db: Session, vehicle_id: int, type_: str, severity: str, message: str, at: datetime, lat=None, lng=None) -> None:
    """A one-off, such as entering a zone. There is nothing to clear, so it is resolved from the start."""
    if _wanted(db, type_):
        db.add(Alert(vehicle_id=vehicle_id, type=type_, severity=severity, message=message, created_at=at, resolved_at=at, lat=lat, lng=lng))


def _wanted(db: Session, type_: str) -> bool:
    return type_ not in LATER_ALERTS or everything(db)


def set_condition(db: Session, active: dict[str, Alert], state: VehicleState, type_: str, on: bool, clear: bool, severity: str, message: str, at: datetime) -> None:
    """Raises one alert when a condition starts, and resolves that alert when it clears."""
    if (on or type_ in active) and not _wanted(db, type_):
        on, clear = False, True
    if on and type_ not in active:
        alert = Alert(vehicle_id=state.vehicle_id, type=type_, severity=severity, message=message, created_at=at, lat=state.lat, lng=state.lng)
        db.add(alert)
        active[type_] = alert
    elif clear and type_ in active:
        active.pop(type_).resolved_at = at


def is_online(vehicle: Vehicle, s: VehicleState, now: datetime | None = None) -> bool:
    return s.last_seen is not None and (now or utcnow()) - s.last_seen < quiet_limit(vehicle, s, timedelta(seconds=get_settings().online_within_seconds))


def quiet_limit(vehicle: Vehicle, s: VehicleState, normal: timedelta) -> timedelta:
    """Real trackers save power by reporting rarely while parked, so silence means less then.

    A phone says nothing at all between trips, so its vehicle stays parked where the last trip ended.
    """
    if vehicle.phone and not s.ignition:
        return timedelta(days=36500)
    return max(normal, timedelta(minutes=get_settings().parked_online_minutes)) if vehicle.tracker_uid and not s.ignition else normal


def ingest(db: Session, vehicle: Vehicle, data: TelemetryIn, harsh_brakes: int = 0, harsh_accels: int = 0) -> bool:
    """Returns False when the reading brings nothing new: a repeat, or an old one that fits no trip."""
    now = utcnow()
    ts = data.ts or now
    ts = ts.replace(microsecond=ts.microsecond // 1000 * 1000)  # as stored, or a repeat would look newer
    # Lock the state row so two readings for one vehicle are never processed at once.
    state = db.scalar(select(VehicleState).where(VehicleState.vehicle_id == vehicle.id).with_for_update().execution_options(populate_existing=True))
    prev_seen, prev_lat, prev_lng = state.last_seen, state.lat, state.lng
    prev_speed, prev_energy, prev_ignition = state.speed_kmh, state.energy_pct, state.ignition
    if data.mock:
        _doubt(db, vehicle.id, "An app on the phone made up its location. The position was not used.", ts)
        if prev_lat is None or ts <= prev_seen:
            return False
        data = data.model_copy(update={"lat": prev_lat, "lng": prev_lng, "speed_kmh": 0})
    if prev_seen and ts <= prev_seen:
        return _add_late(db, state, data, ts)

    moved_m = distance_m(prev_lat, prev_lng, data.lat, data.lng) if prev_lat is not None else 0
    jumped = False
    if moved_m > JUMP_M and moved_m / max((ts - prev_seen).total_seconds(), 1) * 3.6 > MAX_KMH:
        moved_m = 0
        if _believe_jump(db, vehicle, state, data, ts):
            # Really elsewhere, so it did not drive there. The trip ends where it was last sure, and a new one starts here.
            for trip in db.scalars(select(Trip).where(Trip.vehicle_id == vehicle.id, Trip.ended_at.is_(None))):
                close_trip(db, trip, prev_seen)
            db.flush()
            jumped, prev_ignition, prev_speed = True, False, 0
            state.doubt_count, state.doubt_lat, state.doubt_lng = 0, None, None
        else:  # the rest of the reading still counts, such as the engine going off or an SOS
            data = data.model_copy(update={"lat": prev_lat, "lng": prev_lng})
    else:
        state.doubt_count, state.doubt_lat, state.doubt_lng = 0, None, None
    if data.odometer_km is not None:
        # The first reading sets the baseline. A lower value means a replaced unit, not negative driving.
        if state.odometer_offset_km is None:
            state.odometer_offset_km = state.odometer_km - data.odometer_km
        reading = max(0, data.odometer_km + state.odometer_offset_km)
        km = max(0, reading - state.odometer_km) if prev_seen and not jumped else 0
        state.odometer_km, state.tracker_odometer_km = reading, data.odometer_km
    else:
        # GPS drifts by a few metres while parked, so only count movement when driving.
        km = moved_m / 1000 if (data.ignition or prev_ignition) and (data.speed_kmh > 3 or prev_speed > 3) else 0
        state.odometer_km += km

    state.last_seen, state.lat, state.lng = ts, data.lat, data.lng
    state.speed_kmh, state.ignition = data.speed_kmh, data.ignition
    for field in OPTIONAL_FIELDS:
        value = getattr(data, field)
        if value is not None:
            setattr(state, field, value)
    if "fault_code" in data.model_fields_set:
        state.fault_code = data.fault_code or None

    trip = _update_trip(db, vehicle, state, ts, prev_seen, prev_speed, prev_energy, prev_ignition, km)
    if trip:  # events the tracker measured itself, which readings far apart cannot show
        trip.harsh_brakes += harsh_brakes
        trip.harsh_accels += harsh_accels
    _check_conditions(db, vehicle, state, ts)
    if prev_lat is None or moved_m > 1 or jumped:
        _check_geofences(db, vehicle, state, ts)
    return True


def _doubt(db: Session, vehicle_id: int, message: str, ts: datetime, lat=None, lng=None) -> None:
    """Tells the fleet manager once an hour for each reason, which the first word of the message sets apart."""
    recent = select(Alert.id).where(Alert.vehicle_id == vehicle_id, Alert.type == "doubtful_position", Alert.message.startswith(message.split()[0] + " "), Alert.created_at > ts - timedelta(hours=1)).limit(1)
    if db.scalar(recent) is None:
        raise_event(db, vehicle_id, "doubtful_position", "warning", message, ts, lat, lng)


def _believe_jump(db: Session, vehicle: Vehicle, state: VehicleState, data: TelemetryIn, ts: datetime) -> bool:
    near = state.doubt_count and distance_m(state.doubt_lat, state.doubt_lng, data.lat, data.lng) < 5000
    state.doubt_count = state.doubt_count + 1 if near else 1
    state.doubt_lat, state.doubt_lng = data.lat, data.lng
    if state.doubt_count >= BELIEVE_AFTER:
        return True
    if state.doubt_count == 1:
        _doubt(db, vehicle.id, f"Reported {distance_m(state.lat, state.lng, data.lat, data.lng) / 1000:.0f} km away within {(ts - state.last_seen).total_seconds():.0f} seconds, which is impossible. The position was not used.", ts, data.lat, data.lng)
    return False


def _impossible(p: Position, data: TelemetryIn, ts: datetime) -> bool:
    metres = distance_m(p.lat, p.lng, data.lat, data.lng)
    return metres > JUMP_M and metres / max(abs((ts - p.ts).total_seconds()), 1) * 3.6 > MAX_KMH


def _add_late(db: Session, state: VehicleState, data: TelemetryIn, ts: datetime) -> bool:
    """Fits a reading that was held up, such as by a dead spot, into its trip. It changes the route but not the current state."""
    if not data.ignition or data.speed_kmh <= 0:
        return False
    trip = db.scalar(select(Trip).where(Trip.vehicle_id == state.vehicle_id, Trip.started_at < ts, or_(Trip.ended_at.is_(None), Trip.ended_at > ts)).order_by(Trip.id.desc()).limit(1))
    if trip is None:
        return False
    points = select(Position).where(Position.trip_id == trip.id)
    before = db.scalar(points.where(Position.ts <= ts).order_by(Position.ts.desc()).limit(1))
    after = db.scalar(points.where(Position.ts > ts).order_by(Position.ts).limit(1))
    if before is None or before.ts == ts or any(_impossible(p, data, ts) for p in (before, after) if p is not None):
        return False
    db.add(Position(trip_id=trip.id, ts=ts, lat=data.lat, lng=data.lng, speed_kmh=data.speed_kmh))
    trip.max_speed_kmh = max(trip.max_speed_kmh, data.speed_kmh)
    if data.odometer_km is None and after is not None:  # an odometer has already counted these metres
        leg = distance_m(before.lat, before.lng, data.lat, data.lng) + distance_m(data.lat, data.lng, after.lat, after.lng)
        extra = max(0, leg - distance_m(before.lat, before.lng, after.lat, after.lng)) / 1000
        trip.distance_km += extra
        state.odometer_km += extra
        if trip.ended_at:
            trip.score = score_trip(trip)
    return True


def _update_trip(db, vehicle, state, ts, prev_seen, prev_speed, prev_energy, prev_ignition, km) -> Trip | None:
    trip = db.scalar(select(Trip).where(Trip.vehicle_id == vehicle.id, Trip.ended_at.is_(None)).order_by(Trip.id.desc()).limit(1))
    if trip and prev_seen and ts - prev_seen > TRIP_GAP:
        close_trip(db, trip, prev_seen)
        trip = None
    elif trip is None and prev_seen and prev_ignition and ts - prev_seen <= TRIP_GAP:
        # Closed for its silence, but the tracker had only been out of signal and is now catching up.
        trip = db.scalar(select(Trip).where(Trip.vehicle_id == vehicle.id, Trip.ended_at == prev_seen).order_by(Trip.id.desc()).limit(1))
        if trip:
            trip.ended_at = trip.score = None
    started = trip is None
    if started:
        if not state.ignition:
            return None
        trip = Trip(
            vehicle_id=vehicle.id, driver_id=vehicle.driver_id, started_at=ts, start_lat=state.lat, start_lng=state.lng,
            end_lat=state.lat, end_lng=state.lng, distance_km=0, max_speed_kmh=state.speed_kmh, idle_seconds=0,
            harsh_brakes=0, harsh_accels=0, speeding_events=0, energy_used_pct=0,
        )
        db.add(trip)
        db.flush()
    elif prev_seen:
        add_leg(
            trip, seconds=(ts - prev_seen).total_seconds(), km=km, old_speed=prev_speed, speed=state.speed_kmh,
            limit=vehicle.speed_limit_kmh,
            energy_drop=(prev_energy - state.energy_pct) if prev_energy is not None and state.energy_pct is not None else 0,
        )
    trip.end_lat, trip.end_lng = state.lat, state.lng
    if started or state.speed_kmh > 0 or prev_speed > 0 or not state.ignition:  # skip repeats while idling
        db.add(Position(trip_id=trip.id, ts=ts, lat=state.lat, lng=state.lng, speed_kmh=state.speed_kmh))
    if not state.ignition:
        close_trip(db, trip, ts)
        return None
    return trip


def active_conditions(db: Session, vehicle_id: int) -> dict[str, Alert]:
    return {a.type: a for a in db.scalars(select(Alert).where(Alert.vehicle_id == vehicle_id, Alert.resolved_at.is_(None)))}


def _check_conditions(db: Session, vehicle: Vehicle, s: VehicleState, ts: datetime) -> None:
    active = active_conditions(db, vehicle.id)
    limit = vehicle.speed_limit_kmh
    # Clears a little below the limit, so that a speed hovering around it raises one alert.
    set_condition(db, active, s, "speeding", s.speed_kmh > limit, s.speed_kmh < limit - 5, "warning", f"Driving at {s.speed_kmh:.0f} km/h, limit is {limit} km/h", ts)
    check_limits(db, active, vehicle, s, ts)
    set_condition(db, active, s, "engine_fault", bool(s.fault_code), not s.fault_code, "critical", f"Fault code {s.fault_code} reported", ts)
    set_condition(db, active, s, "offline", False, True, "warning", "", ts)
    check_service(db, active, vehicle, s, ts)
    _check_hours(db, active, vehicle, s, ts)


def _check_hours(db: Session, active: dict[str, Alert], vehicle: Vehicle, s: VehicleState, ts: datetime) -> None:
    moving = s.ignition and s.speed_kmh > 5
    if not moving and "after_hours" not in active:
        return
    local = ts.astimezone(get_settings().tz)
    outside = not vehicle.any_hours and outside_hours(db.get(WorkingHours, 1), local)
    # Stopping at a light does not clear it. Switching the engine off does.
    set_condition(db, active, s, "after_hours", moving and outside, not s.ignition or not outside, "warning", f"Driving outside working hours, at {local:%H:%M}", ts)


def outside_hours(hours: WorkingHours | None, local: datetime) -> bool:
    if hours is None or not hours.enabled:
        return False
    now, today, yesterday = local.time(), local.weekday(), (local.weekday() - 1) % 7
    if hours.start < hours.end:
        return not (today in hours.days and hours.start <= now < hours.end)
    # A shift past midnight belongs to the day it starts on. The same time twice means the whole day.
    return not (today in hours.days and now >= hours.start or yesterday in hours.days and now < hours.end)


def check_limits(db: Session, active: dict[str, Alert], vehicle: Vehicle, s: VehicleState, ts: datetime) -> None:
    """Compares the last reading with the vehicle's own limits. Also used right after someone changes them."""

    def check(type_, on, clear, severity, message):
        set_condition(db, active, s, type_, on, clear, severity, message, ts)

    # Each clear threshold sits a little away from its trigger so a value hovering at the limit raises one alert.
    if s.energy_pct is not None:
        what = "Battery charge" if vehicle.fuel_type == "electric" else "Fuel"
        check("low_energy", s.energy_pct < vehicle.energy_min_pct, s.energy_pct > min(vehicle.energy_min_pct + 5, 99), "warning", f"{what} is down to {s.energy_pct:.0f}%")
    tyres = {label: getattr(s, f) for f, label in TYRES.items() if getattr(s, f) is not None}
    if tyres:
        label, psi = min(tyres.items(), key=lambda t: t[1])
        check("tyre_pressure", psi < vehicle.tyre_min_psi, psi > vehicle.tyre_min_psi + 2, "warning", f"Low tyre pressure, {label}: {psi:.0f} psi")
    if s.battery_v is not None and vehicle.fuel_type != "electric":
        check("low_battery", s.battery_v < vehicle.battery_min_v, s.battery_v > vehicle.battery_min_v + 0.4, "warning", f"Starter battery is weak: {s.battery_v:.1f} V")
    if s.coolant_c is not None:
        check("overheating", s.coolant_c > vehicle.coolant_max_c, s.coolant_c < vehicle.coolant_max_c - 7, "critical", f"Engine is overheating: {s.coolant_c:.0f} °C")


def check_service(db: Session, active: dict[str, Alert], vehicle: Vehicle, s: VehicleState, at: datetime) -> None:
    due_in = service_due_in_km(vehicle, s)
    text = f"Service is due in {due_in:.0f} km" if due_in > 0 else f"Service is overdue by {-due_in:.0f} km"
    set_condition(db, active, s, "service_due", due_in <= SERVICE_WARNING_KM, due_in > SERVICE_WARNING_KM, "warning", text, at)


def recount_service(db: Session, vehicle: Vehicle) -> None:
    """The counter runs from the service at the highest odometer reading, so a late or corrected entry falls into place."""
    db.flush()
    last = db.scalar(select(Maintenance).where(Maintenance.vehicle_id == vehicle.id, Maintenance.type == "service", Maintenance.odometer_km >= vehicle.service_base_km)
                     .order_by(Maintenance.odometer_km.desc(), Maintenance.service_date.desc()).limit(1))
    vehicle.last_service_km, vehicle.last_service_date = (last.odometer_km, last.service_date) if last else (vehicle.service_base_km, None)
    check_service(db, active_conditions(db, vehicle.id), vehicle, vehicle.state, utcnow())


def service_due_in_km(vehicle: Vehicle, s: VehicleState) -> float:
    return vehicle.last_service_km + vehicle.service_interval_km - s.odometer_km


def _check_geofences(db: Session, vehicle: Vehicle, s: VehicleState, ts: datetime) -> None:
    inside = set(db.scalars(select(GeofencePresence.geofence_id).where(GeofencePresence.vehicle_id == vehicle.id)))
    for zone in db.scalars(select(Geofence)):
        dist = distance_m(zone.lat, zone.lng, s.lat, s.lng)
        if zone.id not in inside and dist <= zone.radius_m:
            db.add(GeofencePresence(geofence_id=zone.id, vehicle_id=vehicle.id))
            if zone.alert_on in ("enter", "both"):
                raise_event(db, vehicle.id, "geofence_enter", "info", f"Entered {zone.name}", ts, s.lat, s.lng)
        elif zone.id in inside and dist > zone.radius_m + 30:
            db.execute(delete(GeofencePresence).where(GeofencePresence.geofence_id == zone.id, GeofencePresence.vehicle_id == vehicle.id))
            if zone.alert_on in ("exit", "both"):
                raise_event(db, vehicle.id, "geofence_exit", "info", f"Left {zone.name}", ts, s.lat, s.lng)


def reset_presence(db: Session, zone: Geofence) -> None:
    """Records who is already inside a new or moved zone, without raising alerts for them."""
    db.execute(delete(GeofencePresence).where(GeofencePresence.geofence_id == zone.id))
    for s in db.scalars(select(VehicleState).where(VehicleState.lat.is_not(None))):
        if distance_m(zone.lat, zone.lng, s.lat, s.lng) <= zone.radius_m:
            db.add(GeofencePresence(geofence_id=zone.id, vehicle_id=s.vehicle_id))


def expire_commands(db: Session, vehicle_id: int) -> None:
    now = utcnow()
    cutoff = now - timedelta(seconds=get_settings().command_timeout_seconds)
    stale = select(Command).where(Command.vehicle_id == vehicle_id, Command.status.in_(("queued", "sent")), Command.created_at < cutoff)
    for cmd in db.scalars(stale.with_for_update()):
        cmd.detail = "The vehicle did not confirm in time" if cmd.status == "sent" else "The vehicle did not pick this up in time"
        cmd.status, cmd.completed_at = "expired", now


def close_silent_trips(db: Session) -> None:
    """Ends trips whose tracker went quiet with the engine on, at the last reading. Otherwise they would count as driving for ever."""
    cutoff = utcnow() - TRIP_GAP
    silent = select(Trip.vehicle_id).join(VehicleState, VehicleState.vehicle_id == Trip.vehicle_id).where(Trip.ended_at.is_(None), VehicleState.last_seen < cutoff).distinct()
    for vehicle_id in db.scalars(silent).all():
        # The same lock that readings take, and another look, in case one has just come in.
        state = db.scalar(select(VehicleState).where(VehicleState.vehicle_id == vehicle_id).with_for_update().execution_options(populate_existing=True))
        if state is not None and state.last_seen < cutoff:
            for trip in db.scalars(select(Trip).where(Trip.vehicle_id == vehicle_id, Trip.ended_at.is_(None))):
                close_trip(db, trip, state.last_seen)
            if alert := open_condition(db, vehicle_id, "after_hours"):
                alert.resolved_at = state.last_seen
        db.commit()


def periodic_checks(db: Session) -> None:
    """Conditions that no reading can trigger: silence from a tracker, and dates passing."""
    close_silent_trips(db)
    settings, now = get_settings(), utcnow()
    today = now.astimezone(settings.tz).date()
    for vehicle in db.scalars(select(Vehicle).where(Vehicle.status == "active")):
        s = vehicle.state
        active = active_conditions(db, vehicle.id)
        limit = quiet_limit(vehicle, s, timedelta(minutes=settings.offline_alert_minutes))
        silent = s.last_seen is not None and now - s.last_seen > limit
        set_condition(db, active, s, "offline", silent, False, "warning", f"No signal for {limit.total_seconds() / 60:.0f} minutes", now)
        check_insurance(db, active, vehicle, s, today, now)
        check_service(db, active, vehicle, s, now)
    check_documents(db, today, now)
    check_licences(db, today, now)


def expiry_conditions(name: str, key: str, expiry: date | None, today: date, warn_days: int) -> dict[str, tuple[str, str]]:
    """What should be open for one date: a warning first, then a critical alert once it has passed."""
    if expiry is None or expiry > today + timedelta(days=warn_days):
        return {}
    if expiry >= today:
        return {key: ("warning", f"{name} expires on {expiry:%d %b %Y}")}
    return {f"{key}_expired": ("critical", f"{name} expired on {expiry:%d %b %Y}")}


def _sync_expiries(db: Session, prefix: str, wanted: dict[tuple[int, str], tuple[str, str]], at: datetime, column: str) -> None:
    """Opens what is missing, and resolves what was renewed, removed or replaced by a later stage."""
    owner = getattr(Alert, column)
    open_now = {(getattr(a, column), a.type): a for a in db.scalars(select(Alert).where(owner.is_not(None), Alert.type.startswith(prefix, autoescape=True), Alert.resolved_at.is_(None)))}
    for key, alert in open_now.items():
        if key not in wanted or alert.message != wanted[key][1]:
            alert.resolved_at = at
    for key, (severity, message) in wanted.items():
        if key not in open_now or open_now[key].message != message:
            db.add(Alert(**{column: key[0]}, type=key[1], severity=severity, message=message, created_at=at))


def check_documents(db: Session, today: date, at: datetime) -> None:
    wanted = {}
    for doc, vehicle_id in db.execute(select(Document, Vehicle.id).join(Vehicle).where(Vehicle.status != "retired")):
        for type_, alert in expiry_conditions(DOCUMENT_NAMES[doc.type], f"document_{doc.id}", doc.expires_on, today, DOCUMENT_WARNING_DAYS).items():
            wanted[vehicle_id, type_] = alert
    _sync_expiries(db, "document_", wanted, at, column="vehicle_id")


def check_licences(db: Session, today: date, at: datetime) -> None:
    wanted = {}
    for d in db.scalars(select(Driver).where(Driver.active)):
        for type_, alert in expiry_conditions("Driving licence", "licence", d.license_expiry, today, LICENCE_WARNING_DAYS).items():
            wanted[d.id, type_] = alert
    _sync_expiries(db, "licence", wanted, at, column="driver_id")


def check_insurance(db: Session, active: dict[str, Alert], vehicle: Vehicle, s: VehicleState, today, at: datetime) -> None:
    expiry = vehicle.insurance_expiry
    due = expiry is not None and expiry <= today + timedelta(days=INSURANCE_WARNING_DAYS)
    text = "" if not due else f"Insurance expires on {expiry:%d %b %Y}" if expiry >= today else f"Insurance expired on {expiry:%d %b %Y}"
    set_condition(db, active, s, "insurance", due, not due, "warning", text, at)


def purge_positions(db: Session) -> None:
    cutoff = utcnow() - timedelta(days=get_settings().position_retention_days)
    while True:  # small batches, so incoming readings are not blocked by one long delete
        ids = db.scalars(select(Position.id).where(Position.ts < cutoff).limit(5000)).all()
        if not ids:
            return
        db.execute(delete(Position).where(Position.id.in_(ids)))
        db.commit()
