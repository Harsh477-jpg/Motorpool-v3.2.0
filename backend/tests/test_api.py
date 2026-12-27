from datetime import date, timedelta

import pytest

from app.db import SessionLocal, utcnow
from app.models import Command, Vehicle, VehicleState
from app.telemetry import periodic_checks
from tests.conftest import CAR, Tracker, new_driver


def alerts(client, **kw):
    return client.get("/api/alerts", params={"open_only": False} | kw).json()


def types(client):
    return [a["type"] for a in alerts(client)]


def today():
    from app.config import get_settings
    return utcnow().astimezone(get_settings().tz).date()


# ---------- Access ----------


def test_everything_needs_sign_in(other, client):
    for path in ("vehicles", "alerts", "drivers", "geofences", "maintenance", "summary", "users", "me", "documents", "fuel", "branches", "trackers/unlinked", "me/notifications", "import/fuel/template.csv", "trips/1", "trips.csv?start=2025-01-01&end=2025-01-01"):
        assert other.get(f"/api/{path}").status_code == 401, path


def test_viewer_can_read_but_not_change(client, other, tracker):
    client.post("/api/users", json={"name": "V", "email": "v@test.example", "role": "viewer", "password": "Green-Ladder-5528"})
    other.post("/api/login", json={"email": "V@test.example", "password": "Green-Ladder-5528"})
    assert other.get("/api/vehicles").status_code == 200
    assert other.post(f"/api/vehicles/{tracker.id}/commands", json={"type": "lock"}).status_code == 403
    assert other.post("/api/vehicles", json=CAR | {"plate": "KA 01 X 0002"}).status_code == 403
    assert other.get(f"/api/vehicles/{tracker.id}/device").status_code == 403
    assert other.get("/api/users").status_code == 403


def test_password_change_makes_old_tokens_worthless(client, other):
    old = client.cookies["motorpool_session"]
    assert client.post("/api/me/password", json={"current": "nope", "new": "Copper-Lantern-8852"}).status_code == 400
    assert client.post("/api/me/password", json={"current": "Blue-Kettle-4417", "new": "Copper-Lantern-8852"}).status_code == 204
    assert client.get("/api/me").status_code == 200
    assert other.get("/api/me", headers={"Cookie": f"motorpool_session={old}"}).status_code == 401


def test_repeated_bad_passwords_are_blocked(other, client):
    codes = [other.post("/api/login", json={"email": "admin@test.example", "password": "x"}).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_admin_cannot_lock_themselves_out(client):
    me = client.get("/api/me").json()["id"]
    assert client.patch(f"/api/users/{me}", json={"active": False}).status_code == 400
    assert client.patch(f"/api/users/{me}", json={"role": "viewer"}).status_code == 400


# ---------- Trackers ----------


def test_tracker_key_is_checked_and_can_be_replaced(client, tracker):
    good = dict(tracker.headers)
    tracker.headers["X-Device-Key"] = "0" * 64
    assert tracker.send().status_code == 401
    tracker.headers = good
    assert tracker.send().status_code == 200
    client.post(f"/api/vehicles/{tracker.id}/device/rotate")
    assert tracker.send().status_code == 401


def test_old_duplicate_and_future_readings(client, tracker):
    now = utcnow()
    assert tracker.send(now, speed_kmh=20).json()["accepted"] is True
    assert tracker.send(now, speed_kmh=30).json()["accepted"] is False
    assert tracker.send(now - timedelta(seconds=5), speed_kmh=30).json()["accepted"] is False
    assert tracker.send(now + timedelta(hours=1)).status_code == 422
    assert client.get(f"/api/vehicles/{tracker.id}").json()["state"]["speed_kmh"] == 20


# ---------- Trips ----------


def test_trip_is_recorded_from_ignition_on_to_off(client, tracker):
    t = utcnow() - timedelta(minutes=10)
    readings = [(0, 0, 1000.0), (5, 30, 1000.0), (10, 60, 1000.5), (15, 85, 1001.0), (20, 20, 1001.5), (25, 0, 1002.0), (85, 0, 1002.0)]
    for sec, speed, odo in readings:
        assert tracker.send(t + timedelta(seconds=sec), speed_kmh=speed, odometer_km=odo, energy_pct=50 - (odo - 1000), lat=12.95 + (odo - 1000) / 222).json()["accepted"]
    tracker.send(t + timedelta(seconds=90), ignition=False, odometer_km=1002.0, lat=12.959)
    [trip] = client.get("/api/trips", params={"start": today() - timedelta(days=1), "end": today()}).json()
    assert trip["distance_km"] == pytest.approx(2.0)
    assert trip["max_speed_kmh"] == 85
    assert trip["energy_used_pct"] == pytest.approx(2.0)
    assert trip["idle_seconds"] == pytest.approx(65)
    assert (trip["harsh_brakes"], trip["harsh_accels"], trip["speeding_events"]) == (1, 0, 1)
    assert trip["score"] == 80  # (6 + 4) x 10 km / 5 km minimum
    points = client.get(f"/api/trips/{trip['id']}").json()["points"]
    assert len(points) == 7  # the reading that only repeats standing still is not stored
    csv = client.get("/api/trips.csv", params={"start": today() - timedelta(days=1), "end": today()}).text
    assert "KA 01 AA 0001" in csv and "2.0" in csv


def test_engine_on_without_moving_is_not_a_trip(client, tracker):
    t = utcnow() - timedelta(minutes=5)
    tracker.send(t)
    tracker.send(t + timedelta(seconds=30), ignition=False)
    assert client.get("/api/trips", params={"start": today() - timedelta(days=1), "end": today()}).json() == []


def test_long_silence_splits_a_trip(client, tracker):
    t = utcnow() - timedelta(hours=2)
    tracker.send(t, speed_kmh=30, odometer_km=1000)
    tracker.send(t + timedelta(minutes=1), speed_kmh=30, odometer_km=1001)
    tracker.send(t + timedelta(hours=1), speed_kmh=30, odometer_km=1001.5)
    trips = client.get("/api/trips", params={"start": today() - timedelta(days=1), "end": today()}).json()
    assert [x["ended_at"] is None for x in trips] == [True, False]


def test_distance_without_an_odometer_comes_from_gps_and_ignores_drift(client, tracker):
    t = utcnow() - timedelta(minutes=5)
    tracker.send(t, speed_kmh=40, lat=12.95)
    tracker.send(t + timedelta(seconds=60), speed_kmh=40, lat=12.96)
    tracker.send(t + timedelta(seconds=70), speed_kmh=0, lat=12.96)
    tracker.send(t + timedelta(seconds=90), speed_kmh=0, lat=12.9602)
    odo = client.get(f"/api/vehicles/{tracker.id}").json()["state"]["odometer_km"]
    assert odo == pytest.approx(1001.112, abs=0.01)


# ---------- Alerts ----------


def test_speeding_raises_one_alert_until_it_clears(client, tracker):
    t = utcnow() - timedelta(minutes=5)
    for i, speed in enumerate([70, 90, 95, 78, 90, 60, 90]):
        tracker.send(t + timedelta(seconds=10 * i), speed_kmh=speed)
    found = [a for a in alerts(client) if a["type"] == "speeding"]
    assert [a["resolved_at"] is None for a in found] == [True, False]  # newest first


def test_health_alerts(client, tracker):
    tracker.send(energy_pct=9, tyre_fl_psi=33, tyre_rr_psi=20, battery_v=11.2, coolant_c=120, fault_code="P0301")
    assert set(types(client)) == {"low_energy", "tyre_pressure", "low_battery", "overheating", "engine_fault"}
    tracker.send(energy_pct=90, tyre_fl_psi=33, tyre_rr_psi=33, battery_v=12.6, coolant_c=90, fault_code=None)
    assert all(a["resolved_at"] for a in alerts(client))


def test_a_reading_without_a_fault_field_keeps_the_fault(client, tracker):
    tracker.send(fault_code="P0301")
    tracker.send()
    assert client.get(f"/api/vehicles/{tracker.id}").json()["state"]["fault_code"] == "P0301"


def test_acknowledged_alerts_leave_the_open_list(client, tracker):
    tracker.send(energy_pct=5)
    [a] = client.get("/api/alerts").json()
    assert client.get("/api/summary").json()["open_alerts"] == 1
    client.post(f"/api/alerts/{a['id']}/acknowledge")
    assert client.get("/api/alerts").json() == []
    tracker.send(energy_pct=4)  # still low: the same condition must not raise a second alert
    assert client.get("/api/alerts").json() == []


def test_zone_crossings(client, tracker):
    tracker.send(lat=12.95)
    zone = client.post("/api/geofences", json={"name": "Depot", "lat": 12.95, "lng": 77.6, "radius_m": 200}).json()
    assert types(client) == []  # already inside when the zone was drawn
    assert client.get("/api/geofences").json()[0]["vehicles_inside"] == 1
    tracker.send(lat=12.954, speed_kmh=20)
    tracker.send(lat=12.95, speed_kmh=20)
    assert types(client) == ["geofence_enter", "geofence_exit"]
    client.put(f"/api/geofences/{zone['id']}", json={"name": "Depot", "lat": 12.95, "lng": 77.6, "radius_m": 200, "alert_on": "enter"})
    tracker.send(lat=12.954, speed_kmh=20)
    assert len(types(client)) == 2
    assert client.delete(f"/api/geofences/{zone['id']}").status_code == 204


def test_silence_and_insurance_alerts(client, tracker):
    client.put(f"/api/vehicles/{tracker.id}", json=tracker.body | {"insurance_expiry": str(today() + timedelta(days=5))})
    tracker.send(utcnow() - timedelta(hours=1), ignition=False)
    for _ in range(2):
        with SessionLocal() as db:
            periodic_checks(db)
            db.commit()
    assert sorted(types(client)) == ["insurance", "offline"]
    assert client.get("/api/vehicles").json()[0]["activity"] == "offline"
    tracker.send(ignition=False)
    assert [a["type"] for a in alerts(client) if not a["resolved_at"]] == ["insurance"]


def test_service_due_and_reset(client):
    t = Tracker(client, service_interval_km=5000)
    t.send(ignition=False, odometer_km=5700)
    assert types(client) == ["service_due"]
    record = {"vehicle_id": t.id, "type": "service", "description": "Oil", "service_date": str(date.today()), "odometer_km": 5700, "cost": 100}
    assert client.post("/api/maintenance", json=record).status_code == 201
    assert alerts(client)[0]["resolved_at"]
    client.post("/api/maintenance", json=record | {"odometer_km": 2000})  # late paperwork for an older service
    assert client.get(f"/api/vehicles/{t.id}").json()["last_service_km"] == 5700


# ---------- Commands ----------


def test_command_round_trip(client, tracker):
    url = f"/api/vehicles/{tracker.id}/commands"
    assert client.post(url, json={"type": "lock"}).status_code == 409  # never reported, so offline
    tracker.send(ignition=False)
    assert client.post(url, json={"type": "climate_on", "temp_c": 20}).status_code == 201
    assert client.post(url, json={"type": "lock"}).status_code == 409  # one at a time
    [cmd] = tracker.send(ignition=False).json()["commands"]
    assert (cmd["type"], cmd["params"]) == ("climate_on", {"temp_c": 20})
    assert tracker.send(ignition=False).json()["commands"] == []  # delivered once
    assert tracker.finish(cmd["id"]).status_code == 204
    assert client.get(url).json()[0]["status"] == "succeeded"


def test_unsafe_commands_are_refused_while_moving(client, tracker):
    tracker.send(speed_kmh=40)
    url = f"/api/vehicles/{tracker.id}/commands"
    for unsafe in ("engine_stop", "engine_start", "unlock"):
        assert client.post(url, json={"type": unsafe}).status_code == 409
    assert client.post(url, json={"type": "horn_lights"}).status_code == 201


def test_command_expires_and_is_never_delivered_late(client, tracker):
    tracker.send(ignition=False)
    url = f"/api/vehicles/{tracker.id}/commands"
    cmd = client.post(url, json={"type": "unlock"}).json()
    with SessionLocal() as db:
        db.get(Command, cmd["id"]).created_at = utcnow() - timedelta(minutes=10)
        db.commit()
    assert tracker.send(ignition=False).json()["commands"] == []
    assert client.get(url).json()[0]["status"] == "expired"


def test_one_tracker_cannot_answer_for_another(client, tracker):
    second = Tracker(client, plate="KA 01 Z 0002")
    tracker.send(ignition=False)
    cmd = client.post(f"/api/vehicles/{tracker.id}/commands", json={"type": "lock"}).json()
    tracker.send(ignition=False)
    assert second.finish(cmd["id"]).status_code == 404


# ---------- Records ----------


def test_duplicate_plate_and_missing_driver(client, tracker):
    assert client.post("/api/vehicles", json=CAR).status_code == 409
    assert client.post("/api/vehicles", json=CAR | {"plate": "KA 01 Q 0001", "driver_id": 999}).status_code == 422
    # Blank VINs are stored as empty, not as a value that must be unique.
    assert [client.post("/api/vehicles", json=CAR | {"plate": p, "vin": ""}).status_code for p in ("KA 01 Q 0002", "KA 01 Q 0003")] == [201, 201]


def test_retired_vehicle_disappears_and_its_tracker_stops(client, tracker):
    client.put(f"/api/vehicles/{tracker.id}", json=tracker.body | {"status": "retired"})
    assert client.get("/api/vehicles").json() == []
    assert len(client.get("/api/vehicles?include_retired=true").json()) == 1
    assert tracker.send().status_code == 403


def test_driver_totals_and_deactivation(client):
    driver = new_driver(client)
    t = Tracker(client, driver_id=driver)
    start = utcnow() - timedelta(minutes=5)
    t.send(start, speed_kmh=30, odometer_km=1000)
    t.send(start + timedelta(seconds=60), speed_kmh=30, odometer_km=1003)
    t.send(start + timedelta(seconds=90), ignition=False, odometer_km=1003)
    [d] = client.get("/api/drivers").json()
    assert (d["trips"], d["distance_km"], d["score"], d["vehicle"]) == (1, 3, 100, "Car")
    client.put(f"/api/drivers/{driver}", json={"name": "Asha", "active": False})
    assert client.get(f"/api/vehicles/{t.id}").json()["driver_id"] is None


def test_report_totals_match_trips(client, tracker):
    t = utcnow() - timedelta(minutes=5)
    tracker.send(t, speed_kmh=30, odometer_km=1000)
    tracker.send(t + timedelta(seconds=60), ignition=False, odometer_km=1004)
    r = client.get("/api/reports", params={"start": today() - timedelta(days=6), "end": today()}).json()
    assert len(r["days"]) == 7
    assert sum(d["distance_km"] for d in r["days"]) == r["vehicles"][0]["distance_km"] == 4
    assert client.get("/api/reports", params={"start": "2025-02-01", "end": "2025-01-01"}).status_code == 422


def test_csv_text_cannot_become_a_formula(client):
    t = Tracker(client, name="=HYPERLINK(1)")
    start = utcnow() - timedelta(minutes=5)
    t.send(start, speed_kmh=30, odometer_km=1000)
    t.send(start + timedelta(seconds=60), ignition=False, odometer_km=1004)
    assert "'=HYPERLINK(1)" in client.get("/api/trips.csv", params={"start": today() - timedelta(days=1), "end": today()}).text


def test_concurrent_readings_keep_one_open_trip(client, tracker):
    from concurrent.futures import ThreadPoolExecutor

    from app.models import Trip

    now = utcnow() - timedelta(minutes=1)
    with ThreadPoolExecutor(8) as pool:
        codes = {r.status_code for r in pool.map(lambda i: tracker.send(now + timedelta(seconds=i), speed_kmh=30), range(16))}
    assert codes == {200}
    with SessionLocal() as db:
        assert db.query(Trip).filter(Trip.vehicle_id == tracker.id, Trip.ended_at.is_(None)).count() == 1
        assert db.get(Vehicle, tracker.id) and db.get(VehicleState, tracker.id).last_seen
