"""Creates the first administrator and, if asked, a sample fleet."""

import logging
import random
from datetime import datetime, time, timedelta

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from .config import DEMO_PASSWORD, get_settings
from .db import utcnow
from .driving import Drive
from .models import Alert, Branch, Document, Driver, FuelBill, Geofence, Maintenance, Position, Trip, User, Vehicle, VehicleState
from .notify import hush
from .roads import get_roads
from .security import hash_password, needs_first_admin, no_password, setup_code, verify_password
from .telemetry import active_conditions, add_leg, check_documents, check_insurance, check_licences, reset_presence, score_trip

log = logging.getLogger("motorpool")

DRIVERS = ["Arun Kumar", "Priya Nair", "Rahul Shetty", "Sana Khan", "Vikram Rao", "Deepa Iyer", "Joseph Mathew", "Kavya Reddy", "Imran Sheikh", "Nisha Patil", "Suresh Gowda"]
# name, make, model, year, fuel, base odometer, daily pace, roughness, service interval
FLEET = [
    ("Sales 1", "Hyundai", "Creta", 2023, "petrol", 38200, 1.0, 0.2, 10000),
    ("Sales 2", "Hyundai", "Verna", 2022, "petrol", 51400, 1.05, 0.5, 10000),
    ("Sales 3", "Toyota", "Glanza", 2024, "petrol", 14800, 0.95, 0.1, 10000),
    ("Executive 1", "Toyota", "Innova Crysta", 2023, "diesel", 46700, 1.0, 0.1, 10000),
    ("Executive 2", "Toyota", "Fortuner", 2022, "diesel", 60300, 1.3, 1.6, 10000),
    ("Delivery 1", "Tata", "Ace Gold", 2021, "diesel", 88400, 0.85, 0.4, 8000),
    ("Delivery 2", "Tata", "Ace Gold", 2022, "cng", 71250, 0.85, 0.3, 8000),
    ("Delivery 3", "Mahindra", "Bolero Pickup", 2021, "diesel", 94100, 0.95, 1.1, 8000),
    ("Service van 1", "Maruti Suzuki", "Eeco", 2023, "cng", 33900, 0.95, 0.2, 10000),
    ("Service van 2", "Maruti Suzuki", "Eeco", 2022, "cng", 42600, 1.0, 0.6, 10000),
    ("City EV 1", "Tata", "Nexon EV", 2024, "electric", 17400, 1.0, 0.1, 15000),
    ("City EV 2", "Hyundai", "Creta Electric", 2025, "electric", 6100, 1.05, 0.2, 15000),
]
ZONES = [("Main depot, Koramangala", 12.9352, 77.6245, 700, "both"), ("Indiranagar warehouse", 12.9784, 77.6408, 600, "both"), ("City centre", 12.9763, 77.5929, 1200, "none")]
HISTORY_DAYS = 14
SAMPLE_LICENCE = "KA-DEMO-"


def seed(db: Session) -> None:
    settings = get_settings()
    if not settings.demo_data:
        _shut_out_demo_password(db)
    if db.scalar(select(User.id).limit(1)):
        return _say_how_to_begin(db)
    if not settings.admin_email or not settings.admin_password:
        return _say_how_to_begin(db)
    db.add(User(name="Administrator", email=settings.admin_email.strip().lower(), password_hash=hash_password(settings.admin_password), role="admin"))
    if settings.demo_data:
        log.info("Creating the sample fleet, this takes a few seconds")
        _demo(db)
    db.commit()


def _shut_out_demo_password(db: Session) -> None:
    """The password of the sample set-up is in the public guide, so it must not open a real fleet."""
    for user in db.scalars(select(User).where(User.role == "admin", User.password_hash.not_like("!%"))):
        if verify_password(DEMO_PASSWORD, user.password_hash):
            user.password_hash = no_password()
            user.end_sessions()
            log.warning("The demo password of %s no longer works", user.email)
    db.commit()


def _say_how_to_begin(db: Session) -> None:
    if needs_first_admin(db):
        log.warning("\n\n  There is no administrator yet. Open the website and enter this set-up code:  %s\n", setup_code())


def _demo(db: Session) -> None:
    rng = random.Random(7)
    settings, now = get_settings(), utcnow()
    today = now.astimezone(settings.tz).date()
    office, depot = Branch(name="Head office"), Branch(name="Delivery depot")
    db.add_all([office, depot])
    db.flush()
    branch = [depot.id if row[0].startswith(("Delivery", "Service")) else office.id for row in FLEET]
    drivers = [
        Driver(branch_id=branch[i - 1], name=n, phone=f"+91 90000 000{i:02d}", license_no=f"{SAMPLE_LICENCE}{1000 + i}", approved_at=now, license_expiry=today + timedelta(days=19 if i == 5 else rng.randint(40, 2500)))
        for i, n in enumerate(DRIVERS, 1)
    ]
    db.add_all(drivers)
    zones = [Geofence(name=n, lat=la, lng=ln, radius_m=r, alert_on=a) for n, la, ln, r, a in ZONES]
    db.add_all(zones)
    db.flush()

    roads = get_roads()
    for i, (name, make, model, year, fuel, odometer, pace, rough, interval) in enumerate(FLEET, 1):
        vehicle = Vehicle(
            name=name, plate=f"KA 01 DM {1000 + i}", vin=f"MZZDEM{i:011d}", approved_at=now, make=make, model=model, year=year, fuel_type=fuel,
            driver_id=drivers[i - 1].id if i <= len(drivers) else None, speed_limit_kmh=70, service_interval_km=interval,
            insurance_expiry=today + timedelta(days=9 if i == 7 else 60 + 23 * i), device_id=f"SIM-{i:04d}", simulated=True,
            status="workshop" if i == 10 else "active", branch_id=branch[i - 1],
        )
        vehicle.state = VehicleState(speed_kmh=0, heading=0, ignition=False)
        db.add(vehicle)
        db.flush()
        end_node, km = _history(db, rng, vehicle, roads, now, pace, rough)
        s = vehicle.state
        s.lat, s.lng = roads.nodes[end_node]
        s.odometer_km, s.last_seen = odometer + km, now
        s.locked, s.climate_on, s.climate_temp_c, s.coolant_c = True, False, 24, 32
        s.energy_pct = 17 if i == 9 else rng.randint(45, 92)
        s.battery_v = 11.6 if i == 6 else 12.6
        base = 33 if i not in (5, 6, 7, 8) else 36
        s.tyre_fl_psi, s.tyre_fr_psi, s.tyre_rl_psi, s.tyre_rr_psi = (base + rng.uniform(-1, 1) for _ in range(4))
        if i == 2:
            s.tyre_rl_psi = 23.5
        if i == 10:
            s.fault_code = "P0301"

        since_service = interval - 320 if i == 4 else rng.randint(1500, 6500)
        vehicle.last_service_km = vehicle.service_base_km = round(s.odometer_km - since_service)
        vehicle.last_service_date = today - timedelta(days=max(20, since_service // 60))
        db.add(Maintenance(
            vehicle_id=vehicle.id, type="service", description="Periodic service, oil and filters" if fuel != "electric" else "Periodic service, brakes and coolant",
            service_date=vehicle.last_service_date, odometer_km=vehicle.last_service_km, cost=rng.randrange(3500, 14000, 50), vendor="Demo Service Centre",
        ))
        if i in (2, 5, 8):
            db.add(Maintenance(
                vehicle_id=vehicle.id, type="tyres", description="Replaced two front tyres", service_date=today - timedelta(days=30 * i),
                odometer_km=round(s.odometer_km - 1800 * i), cost=rng.randrange(9000, 22000, 50), vendor="Demo Tyres",
            ))
    db.flush()
    for zone in zones:
        reset_presence(db, zone)
    for vehicle in db.scalars(select(Vehicle)):
        check_insurance(db, active_conditions(db, vehicle.id), vehicle, vehicle.state, today, now)
    _papers_and_fuel(db, rng, today)
    check_documents(db, today, now)
    check_licences(db, today, now)
    db.flush()
    hush(db)


def _papers_and_fuel(db: Session, rng: random.Random, today) -> None:
    for i, vehicle in enumerate(db.scalars(select(Vehicle).order_by(Vehicle.id)).all(), 1):
        if vehicle.fuel_type != "electric":
            db.add(Document(vehicle_id=vehicle.id, type="puc", number=f"DEMO-PUC-{i:03d}", expires_on=today + timedelta(days=-4 if i == 8 else 12 if i == 3 else 40 + 11 * i)))
        if vehicle.name.startswith(("Delivery", "Service")):
            db.add(Document(vehicle_id=vehicle.id, type="permit", number=f"DEMO-PER-{i:03d}", expires_on=today + timedelta(days=21 if i == 6 else 200 + 17 * i)))
            db.add(Document(vehicle_id=vehicle.id, type="fitness", number=f"DEMO-FIT-{i:03d}", expires_on=today + timedelta(days=150 + 23 * i)))
        economy, price = {"petrol": (15.5, 103), "diesel": (12.5, 91), "cng": (19, 88), "electric": (6.8, 14)}[vehicle.fuel_type]
        odometer = vehicle.state.odometer_km
        for back in (3, 10, 17, 24):
            km = rng.uniform(230, 420)
            quantity = round(km / (economy * rng.uniform(0.9, 1.08)), 1)
            db.add(FuelBill(
                vehicle_id=vehicle.id, filled_on=today - timedelta(days=back), quantity=quantity, amount=round(quantity * price), odometer_km=round(odometer - 40),
                approved_at=utcnow(), station="Demo Charging Hub" if vehicle.fuel_type == "electric" else "Demo Fuels", bill_no=f"D{i:02d}{back:02d}",
            ))
            odometer -= km


def _history(db: Session, rng: random.Random, vehicle: Vehicle, roads, now: datetime, pace: float, rough: float) -> tuple[int, float]:
    tz = get_settings().tz
    node, total = roads.nearest(12.9352, 77.6245), 0.0
    today = now.astimezone(tz).date()
    for back in range(HISTORY_DAYS, -1, -1):
        day = today - timedelta(days=back)
        if day.weekday() == 6 or (day.weekday() == 5 and rng.random() < 0.5):
            continue
        start = datetime.combine(day, time(8, 30), tz) + timedelta(minutes=rng.randint(0, 60))
        for _ in range(rng.randint(2, 4)):
            end, path = roads.random_trip(rng, node)
            finish = _record_trip(db, rng, vehicle, start, now, Drive(path, rng, pace, rough))
            if finish is None:
                break
            total += finish[1]
            node, start = end, finish[0] + timedelta(minutes=rng.randint(25, 130))
    return node, total


def _record_trip(db: Session, rng, vehicle: Vehicle, start: datetime, now: datetime, drive: Drive):
    """Drives the route on paper. Returns (finish time, km), or None if it would end in the future."""
    trip = Trip(
        vehicle_id=vehicle.id, driver_id=vehicle.driver_id, started_at=start, start_lat=drive.lat, start_lng=drive.lng, end_lat=drive.lat, end_lng=drive.lng,
        distance_km=0, max_speed_kmh=0, idle_seconds=0, harsh_brakes=0, harsh_accels=0, speeding_events=0, energy_used_pct=0,
    )
    use = 0.32 if vehicle.fuel_type == "electric" else 0.18  # percent per km
    points, seconds, speed = [(start, drive.lat, drive.lng, 0.0)], 0, 0.0
    alerts = []
    while not drive.done:
        metres = sum(drive.step() for _ in range(3))
        seconds += 3
        old, speed = speed, drive.speed
        add_leg(trip, seconds=3, km=metres / 1000, old_speed=old, speed=speed, limit=vehicle.speed_limit_kmh, energy_drop=metres / 1000 * use)
        if seconds % 12 == 0 and (speed or old):
            points.append((start + timedelta(seconds=seconds), drive.lat, drive.lng, speed))
        if old <= vehicle.speed_limit_kmh < speed:
            at = start + timedelta(seconds=seconds)
            alerts.append(Alert(
                vehicle_id=vehicle.id, type="speeding", severity="warning", message=f"Driving at {speed:.0f} km/h, limit is {vehicle.speed_limit_kmh} km/h",
                created_at=at, resolved_at=at + timedelta(seconds=20), acknowledged_at=at + timedelta(hours=1) if at < now - timedelta(days=1) else None, lat=drive.lat, lng=drive.lng,
            ))
    finish = start + timedelta(seconds=seconds)
    if finish > now - timedelta(minutes=5):
        return None
    points.append((finish, drive.lat, drive.lng, 0.0))
    trip.ended_at, trip.end_lat, trip.end_lng, trip.score = finish, drive.lat, drive.lng, score_trip(trip)
    db.add_all([trip, *alerts])
    db.flush()
    db.execute(insert(Position), [{"trip_id": trip.id, "ts": t, "lat": la, "lng": ln, "speed_kmh": v} for t, la, ln, v in points])
    return finish, trip.distance_km
