"""Putting wrong entries right, trips that never ended, each vehicle's own limits, and working hours."""

from datetime import datetime, time, timedelta, timezone

import pytest

from app.config import get_settings
from app.db import SessionLocal, utcnow
from app.models import Trip, VehicleState, WorkingHours
from app.telemetry import outside_hours, periodic_checks
from tests.conftest import CAR, approve, vin


@pytest.fixture
def car(client):
    vehicle = client.post("/api/vehicles", json=CAR | {"vin": vin()}).json()
    approve(client, "vehicle", vehicle["id"])
    client.body = {k: vehicle[k] for k in ("name", "plate", "vin", "make", "model", "year", "fuel_type", "speed_limit_kmh")}
    d = client.get(f"/api/vehicles/{vehicle['id']}/device").json()
    client.device = {"X-Device-Id": d["device_id"], "X-Device-Key": d["device_key"]}
    return vehicle["id"]


def send(client, at, lat=12.9, speed=40, ignition=True, **more):
    reply = client.post("/api/device/telemetry", headers=client.device, json={"ts": at.isoformat(), "lat": lat, "lng": 77.6, "speed_kmh": speed, "ignition": ignition, **more})
    assert reply.status_code == 200, reply.text


def show(client, car):
    return client.get(f"/api/vehicles/{car}").json()


def alerts(client):
    return {a["type"]: a for a in client.get("/api/alerts").json() if a["resolved_at"] is None}


def service(client, car, km, **more):
    return client.post("/api/maintenance", json={"vehicle_id": car, "type": "service", "description": "Service", "service_date": "2026-12-01", "odometer_km": km, **more}).json()


def trips(client):
    day = lambda n: (utcnow() + timedelta(days=n)).date().isoformat()  # noqa: E731
    return client.get(f"/api/trips?start={day(-3)}&end={day(1)}").json()


def test_mistyped_service_can_be_corrected_or_deleted(client, car):
    wrong = service(client, car, 50000)
    assert show(client, car)["service_due_in_km"] == 59000
    fixed = client.put(f"/api/maintenance/{wrong['id']}", json={**wrong, "odometer_km": 1500})
    assert fixed.status_code == 200 and fixed.json()["odometer_km"] == 1500
    assert show(client, car)["service_due_in_km"] == 10500
    service(client, car, 1200)  # entered late, so the counter keeps running from 1500
    assert show(client, car)["last_service_km"] == 1500
    assert client.delete(f"/api/maintenance/{wrong['id']}").status_code == 204
    assert show(client, car)["last_service_km"] == 1200
    client.delete(f"/api/maintenance/{client.get('/api/maintenance').json()[0]['id']}")
    v = show(client, car)
    assert (v["last_service_km"], v["last_service_date"]) == (1000, None)  # back to where it was added
    assert client.delete(f"/api/maintenance/{wrong['id']}").status_code == 404


def test_record_moved_to_the_right_vehicle_moves_the_counter_too(client, car):
    second = client.post("/api/vehicles", json={**CAR, "plate": "KA 02 AA 0002", "odometer_km": 3000}).json()["id"]
    record = service(client, car, 4000)
    moved = client.put(f"/api/maintenance/{record['id']}", json={**record, "vehicle_id": second}).json()
    assert moved["plate"] == "KA 02 AA 0002"
    assert show(client, car)["last_service_km"] == 1000 and show(client, second)["last_service_km"] == 4000


def test_service_alert_follows_a_correction(client, car):
    record = service(client, car, 1000)
    client.put(f"/api/vehicles/{car}/odometer", json={"odometer_km": 10800})
    assert "service_due" in alerts(client)
    client.put(f"/api/maintenance/{record['id']}", json={**record, "odometer_km": 10700})
    assert "service_due" not in alerts(client)


def test_fuel_bill_can_be_edited(client, car):
    bill = {"vehicle_id": car, "filled_on": "2026-12-01", "quantity": 10, "amount": 1000, "odometer_km": 1000, "station": "S", "bill_no": "1"}
    made = client.post("/api/fuel", json=bill).json()
    second = client.post("/api/fuel", json={**bill, "odometer_km": 1200, "bill_no": "2", "amount": 1010}).json()
    assert client.put(f"/api/fuel/{made['id']}", json={**bill, "odometer_km": 1100, "amount": 900}).json()["amount"] == 900
    approve(client, "fuel", made["id"]), approve(client, "fuel", second["id"])
    assert max(b["km_per_unit"] or 0 for b in client.get("/api/fuel").json()) == 10
    assert client.put("/api/fuel/9999", json=bill).status_code == 404


def test_other_branches_and_viewers_cannot_correct(client, other, car):
    record = service(client, car, 1500)
    branch = client.post("/api/branches", json={"name": "North"}).json()["id"]
    for name, role, branch_id, expected in (("m", "manager", branch, 404), ("v", "viewer", None, 403)):
        client.post("/api/users", json={"name": name, "email": f"{name}@test.example", "role": role, "password": "Silver-Basket-7741", "branch_id": branch_id})
        other.post("/api/login", json={"email": f"{name}@test.example", "password": "Silver-Basket-7741"})
        assert other.put(f"/api/maintenance/{record['id']}", json=record).status_code == expected
        assert other.delete(f"/api/maintenance/{record['id']}").status_code == expected
        assert other.put(f"/api/vehicles/{car}/odometer", json={"odometer_km": 1}).status_code == expected
        assert other.put("/api/working-hours", json={"enabled": True, "days": [0], "start": "09:00", "end": "18:00"}).status_code == 403


def test_odometer_correction_holds_for_gps_and_for_trackers(client, car):
    now = utcnow() - timedelta(minutes=10)
    send(client, now)
    fixed = client.put(f"/api/vehicles/{car}/odometer", json={"odometer_km": 42000, "last_service_km": 40000}).json()
    assert fixed["state"]["odometer_km"] == 42000 and fixed["service_due_in_km"] == 8000
    send(client, now + timedelta(seconds=10), lat=12.901)
    assert 42000 < show(client, car)["state"]["odometer_km"] < 42000.2
    # A tracker with a count of its own continues from the corrected figure...
    client.put(f"/api/vehicles/{car}/odometer", json={"odometer_km": 42000})
    send(client, now + timedelta(seconds=20), odometer_km=700)
    assert show(client, car)["state"]["odometer_km"] == 42000
    send(client, now + timedelta(seconds=30), odometer_km=705)
    assert show(client, car)["state"]["odometer_km"] == 42005
    # ...and so it does after a second correction, without adding the difference to the trip.
    client.put(f"/api/vehicles/{car}/odometer", json={"odometer_km": 43000})
    send(client, now + timedelta(seconds=40), odometer_km=706)
    assert show(client, car)["state"]["odometer_km"] == 43001
    assert trips(client)[0]["distance_km"] == pytest.approx(6.1, abs=0.1)
    assert any("odometer from 42005 to 43000 km" in e["detail"] for e in client.get("/api/activity").json())


def test_tracker_without_corrections_works_as_before(client, car):
    now = utcnow() - timedelta(minutes=5)
    send(client, now, odometer_km=1000)
    send(client, now + timedelta(seconds=10), odometer_km=1001)
    assert show(client, car)["state"]["odometer_km"] == 1001


def test_silent_trip_is_closed_at_its_last_reading(client, car):
    start = utcnow() - timedelta(hours=10)
    for i in range(4):
        send(client, start + timedelta(seconds=10 * i), lat=12.9 + i / 1000)
    day = lambda n: (utcnow() + timedelta(days=n)).date().isoformat()  # noqa: E731
    report = f"/api/reports?start={day(-2)}&end={day(1)}"
    assert client.get(report).json()["vehicles"][0]["driving_seconds"] == pytest.approx(30)  # even before it is closed
    with SessionLocal() as db:
        periodic_checks(db)
        db.commit()
    (trip,) = trips(client)
    assert datetime.fromisoformat(trip["ended_at"]) - start == pytest.approx(timedelta(seconds=30), abs=timedelta(seconds=1)) and trip["score"] == 100


def test_trip_goes_on_when_a_phone_catches_up(client, car):
    start = utcnow() - timedelta(minutes=50)
    for i in range(3):
        send(client, start + timedelta(minutes=i), lat=12.9 + i / 1000)
    with SessionLocal() as db:
        periodic_checks(db)
        db.commit()
    assert trips(client)[0]["ended_at"] is not None
    for i in range(3, 50):  # what the phone kept while it had no signal
        send(client, start + timedelta(minutes=i), lat=12.9 + i / 1000)
    send(client, start + timedelta(minutes=50), lat=12.95, speed=0, ignition=False)
    (trip,) = trips(client)
    assert trip["ended_at"] and trip["distance_km"] == pytest.approx(5.5, abs=0.2)


def test_trip_still_reporting_is_left_open(client, car):
    send(client, utcnow() - timedelta(minutes=5))
    with SessionLocal() as db:
        periodic_checks(db)
        db.commit()
        assert db.query(Trip).filter(Trip.ended_at.is_(None)).count() == 1


def test_limits_belong_to_the_vehicle(client, car):
    now = utcnow() - timedelta(minutes=5)
    send(client, now, tyre_fl_psi=60, battery_v=23, coolant_c=100, energy_pct=18)
    assert not alerts(client)
    truck = {**client.body, "tyre_min_psi": 90, "battery_min_v": 23.6, "coolant_max_c": 95, "energy_min_pct": 20}
    assert client.put(f"/api/vehicles/{car}", json=truck).json()["tyre_min_psi"] == 90
    assert set(alerts(client)) == {"tyre_pressure", "low_battery", "overheating", "low_energy"}  # without waiting for a reading
    client.put(f"/api/vehicles/{car}", json=client.body)
    assert set(alerts(client)) <= {"low_energy"}  # 18 is above 15, but clears only at 20
    assert client.put(f"/api/vehicles/{car}", json={**client.body, "tyre_min_psi": 500}).status_code == 422


@pytest.mark.parametrize("start, end, when, outside", [
    ("08:00", "20:00", "2026-12-21 09:00", False), ("08:00", "20:00", "2026-12-21 07:59", True), ("08:00", "20:00", "2026-12-21 20:00", True),
    ("08:00", "20:00", "2026-12-27 12:00", True),  # a Sunday
    ("22:00", "06:00", "2026-12-26 23:00", False), ("22:00", "06:00", "2026-12-27 05:00", False), ("22:00", "06:00", "2026-12-27 23:00", True), ("22:00", "06:00", "2026-12-28 05:00", True),
    ("00:00", "00:00", "2026-12-26 03:00", False), ("00:00", "00:00", "2026-12-27 03:00", True),
])
def test_working_hours(start, end, when, outside):
    hours = WorkingHours(enabled=True, days=[0, 1, 2, 3, 4, 5], start=time.fromisoformat(start), end=time.fromisoformat(end))
    assert outside_hours(hours, datetime.fromisoformat(when)) is outside
    hours.enabled = False
    assert outside_hours(hours, datetime.fromisoformat(when)) is False


def test_after_hours_alert(client, car):
    assert client.get("/api/working-hours").json()["enabled"] is False
    night = (datetime.now(get_settings().tz) - timedelta(days=1)).replace(hour=2, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    send(client, night)
    assert not alerts(client)
    saved = client.put("/api/working-hours", json={"enabled": True, "days": [6, 0, 1, 2, 3, 4, 5, 5], "start": "08:00", "end": "20:00"}).json()
    assert saved["days"] == [0, 1, 2, 3, 4, 5, 6]
    send(client, night + timedelta(minutes=1), lat=12.901)
    assert alerts(client)["after_hours"]["message"] == "Driving outside working hours, at 02:01"
    send(client, night + timedelta(minutes=2), lat=12.902, speed=0)  # at a light
    send(client, night + timedelta(minutes=3), lat=12.903)
    assert sum(a["type"] == "after_hours" for a in client.get("/api/alerts").json()) == 1
    send(client, night + timedelta(minutes=4), speed=0, ignition=False)
    assert "after_hours" not in alerts(client)
    client.put(f"/api/vehicles/{car}", json={**client.body, "any_hours": True})
    send(client, night + timedelta(minutes=5))
    assert "after_hours" not in alerts(client)


def test_silence_ends_an_after_hours_alert(client, car):
    client.put("/api/working-hours", json={"enabled": True, "days": [], "start": "08:00", "end": "20:00"})
    send(client, utcnow() - timedelta(hours=1))
    assert "after_hours" in alerts(client)
    with SessionLocal() as db:
        periodic_checks(db)
        db.commit()
        assert db.query(VehicleState).one().ignition
    assert "after_hours" not in alerts(client)
