"""Version 3.2: the launch version, one computer and one phone for each person, and the notice for drivers."""

import os
import time

from fastapi.testclient import TestClient

from app.db import SessionLocal, utcnow
from app.main import app
from app.models import Alert, NoticeAccepted, Notification, User, Vehicle
from app.telemetry import periodic_checks
from tests.conftest import Tracker, new_driver

ADMIN = {"email": "admin@test.example", "password": "Blue-Kettle-4417"}
PHONE = {"User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/143.0 Mobile Safari/537.36 MotorpoolAndroid/1.1"}


# ---------- What the launch version shows ----------


def test_a_real_fleet_starts_with_the_launch_version(launch):
    assert launch.get("/api/config").json()["all_features"] is False
    for path in ("geofences", "maintenance", "fuel", "working-hours", "reports?start=2026-01-01&end=2026-01-02", "import/fuel/template.csv"):
        r = launch.get(f"/api/{path}")
        assert r.status_code == 403 and "switched off" in r.json()["detail"], path
    for path in ("vehicles", "drivers", "documents", "alerts", "summary", "approvals", "users", "import/vehicles/template.csv", "trips.csv?start=2026-01-01&end=2026-01-02"):
        assert launch.get(f"/api/{path}").status_code == 200, path


def test_the_vehicle_cannot_be_controlled(launch):
    t = Tracker(launch)
    t.send()
    assert launch.post(f"/api/vehicles/{t.id}/commands", json={"type": "lock"}).status_code == 403


def test_only_launch_alerts_are_raised(launch):
    t = Tracker(launch)
    t.send(speed_kmh=120, energy_pct=3, tyre_fl_psi=10, battery_v=9, coolant_c=140, fault_code="P0300")
    assert [a["type"] for a in launch.get("/api/alerts").json()] == ["speeding"]
    assert launch.get("/api/summary").json()["open_alerts"] == 1


def test_switching_shows_and_hides_the_rest_without_losing_it(launch):
    t = Tracker(launch)
    assert launch.put("/api/fleet", json={"all_features": True}).status_code == 204
    launch.post("/api/geofences", json={"name": "Depot", "lat": 12.95, "lng": 77.6, "radius_m": 500, "alert_on": "both"})
    t.send(coolant_c=140)
    assert {a["type"] for a in launch.get("/api/alerts").json()} == {"overheating", "geofence_enter"}
    launch.put("/api/fleet", json={"all_features": False})
    assert launch.get("/api/alerts").json() == [] and launch.get("/api/summary").json()["open_alerts"] == 0
    t.send(coolant_c=140)
    with SessionLocal() as db:
        assert db.query(Alert).filter(Alert.type == "overheating", Alert.resolved_at.is_(None)).count() == 0
    launch.put("/api/fleet", json={"all_features": True})
    assert [z["name"] for z in launch.get("/api/geofences").json()] == ["Depot"]
    assert [e["action"] for e in launch.get("/api/activity").json()].count("switched on") == 2


def test_fuel_bills_do_not_wait_for_approval_while_fuel_is_hidden(launch):
    t = Tracker(launch)
    launch.put("/api/fleet", json={"all_features": True})
    bill = {"vehicle_id": t.id, "filled_on": utcnow().date().isoformat(), "quantity": 10, "amount": 1000, "odometer_km": 1000, "bill_no": "1", "station": "S"}
    assert launch.post("/api/fuel", json=bill).status_code == 201
    assert launch.get("/api/summary").json()["waiting"] == 1
    launch.put("/api/fleet", json={"all_features": False})
    assert launch.get("/api/summary").json()["waiting"] == 0 and launch.get("/api/approvals").json()["records"] == []


def test_no_sign_up_and_no_text_messages_at_launch(launch, other, settings):
    settings(smtp_host="mail.test", smtp_from="f@test.example", public_url="https://fleet.test", message_webhook_url="https://sms.test")
    assert launch.get("/api/config").json()["signup"] is False
    assert other.post("/api/signup", json={"name": "Asha", "email": "a@test.example", "password": "Quiet-Teapot-3391"}).status_code == 409
    launch.put("/api/me/notifications", json={"phone": "+919876543210", "level": "info", "email": True, "sms": True, "whatsapp": False})
    assert launch.get("/api/me/notifications").json()["available"] == {"push": True, "email": True, "sms": False, "whatsapp": False}
    launch.post("/api/me/notifications/test")
    with SessionLocal() as db:
        assert [n.channel for n in db.query(Notification)] == ["email"]
    launch.put("/api/fleet", json={"all_features": True})
    assert launch.get("/api/config").json()["signup"] is True


def test_expiring_papers_still_raise_alerts(launch):
    t = Tracker(launch, insurance_expiry=utcnow().date().isoformat())
    launch.post("/api/documents", json={"vehicle_id": t.id, "type": "permit", "expires_on": "2020-01-01"})
    with SessionLocal() as db:
        periodic_checks(db)
        db.commit()
    assert {a["type"].split("_")[0] for a in launch.get("/api/alerts").json()} == {"insurance", "document"}


def test_only_administrators_choose(client, other):
    client.post("/api/users", json={"name": "V", "email": "v@test.example", "role": "manager", "password": "Copper-Lantern-8852"})
    other.post("/api/login", json={"email": "v@test.example", "password": "Copper-Lantern-8852"})
    assert other.get("/api/fleet").status_code == 403 and other.put("/api/fleet", json={"all_features": False}).status_code == 403


def test_the_checklist_knows_about_the_second_backup(launch, settings, tmp_path):
    marker = tmp_path / "last"
    marker.touch()
    settings(backup_marker=str(marker), offsite_marker=str(tmp_path / "offsite"))
    items = lambda: {i["key"]: i for i in launch.get("/api/setup").json()["items"]}  # noqa: E731
    assert items()["backup"]["done"] and not items()["offsite"]["done"] and "relay" not in items() and "texts" not in items()
    (tmp_path / "offsite").touch()
    assert items()["offsite"]["done"]
    os.utime(tmp_path / "offsite", (time.time() - 3 * 86400,) * 2)
    assert not items()["offsite"]["done"]


# ---------- One computer and one phone ----------


def test_a_computer_and_a_phone_stay_signed_in_together(client, other):
    assert other.post("/api/login", json=ADMIN, headers=PHONE).status_code == 200
    assert client.get("/api/me/sessions").json() == {"here": "computer", "other": "phone"}
    assert other.get("/api/me/sessions").json() == {"here": "phone", "other": "computer"}


def test_a_second_phone_ends_the_first_and_leaves_the_computer(client, other):
    second = TestClient(app)
    other.post("/api/login", json=ADMIN, headers=PHONE)
    second.post("/api/login", json=ADMIN, headers=PHONE)
    old = other.get("/api/me")
    assert old.status_code == 401 and "another phone" in old.json()["detail"]
    assert second.get("/api/me").status_code == 200 and client.get("/api/me").status_code == 200


def test_signing_out_on_the_phone_leaves_the_computer(client, other):
    other.post("/api/login", json=ADMIN, headers=PHONE)
    token = other.cookies["motorpool_session"]
    other.post("/api/logout")
    assert client.get("/api/me/sessions").json()["other"] is None
    assert other.get("/api/me", headers={"Cookie": f"motorpool_session={token}"}).status_code == 401


def test_a_lost_phone_can_be_signed_out_from_the_computer(client, other):
    other.post("/api/login", json=ADMIN, headers=PHONE)
    assert client.delete("/api/me/sessions/other").status_code == 204
    assert other.get("/api/me").status_code == 401 and client.get("/api/me").status_code == 200
    assert client.get("/api/me/sessions").json()["other"] is None


def test_a_new_password_ends_the_other_session_and_keeps_this_one(client, other):
    other.post("/api/login", json=ADMIN, headers=PHONE)
    assert other.post("/api/me/password", json={"current": ADMIN["password"], "new": "Velvet-Harbour-2290"}).status_code == 204
    assert client.get("/api/me").status_code == 401
    assert other.get("/api/me/sessions").json() == {"here": "phone", "other": None}
    with SessionLocal() as db:
        assert db.query(User).one().session_id is None


# ---------- The notice for drivers ----------


def by_phone(t, **fields):
    return t.client.post("/api/device/telemetry", json={"lat": 12.95, "lng": 77.6, "speed_kmh": 0, "ignition": True} | fields, headers=t.headers | {"X-Tracker": "phone"})


def test_nothing_is_recorded_by_phone_before_the_driver_accepts(launch):
    driver = new_driver(launch)
    t = Tracker(launch, driver_id=driver)
    r = by_phone(t)
    assert r.status_code == 403 and "notice" in r.json()["detail"]
    with SessionLocal() as db:
        assert db.get(Vehicle, t.id).state.last_seen is None
    device = launch.get("/api/device", headers=t.headers).json()
    assert device["driver"] == "Asha" and "90 days" in device["notice"]["text"] and not device["notice"]["accepted"]
    assert launch.get("/api/drivers").json()[0]["notice_accepted_at"] is None
    assert t.accept_notice().status_code == 204 and t.accept_notice().status_code == 204
    assert by_phone(t).status_code == 200
    assert launch.get("/api/drivers").json()[0]["notice_accepted_at"]
    with SessionLocal() as db:
        row = db.query(NoticeAccepted).one()
        assert (row.driver_name, row.vehicle_name, row.text) == ("Asha", "Car", device["notice"]["text"])


def test_a_tracker_fitted_in_the_vehicle_needs_no_tap(launch):
    assert Tracker(launch).send().status_code == 200


def test_each_driver_accepts_once_for_all_vehicles(launch):
    asha, ravi = new_driver(launch), new_driver(launch, name="Ravi")
    a = Tracker(launch, driver_id=asha)
    a.accept_notice()
    b = Tracker(launch, plate="KA 01 AA 2", driver_id=asha)
    assert by_phone(b).status_code == 200
    launch.put(f"/api/vehicles/{b.id}", json=b.body | {"driver_id": ravi})
    assert by_phone(b).status_code == 403
    b.accept_notice()
    assert by_phone(b).status_code == 200


def test_accepting_for_a_vehicle_without_a_driver_does_not_count_for_a_later_driver(launch):
    t = Tracker(launch)
    t.accept_notice()
    assert by_phone(t).status_code == 200
    launch.put(f"/api/vehicles/{t.id}", json=t.body | {"driver_id": new_driver(launch)})
    assert by_phone(t).status_code == 403


def test_new_words_are_accepted_again_and_the_old_ones_are_kept(launch):
    t = Tracker(launch)
    old = launch.get("/api/device", headers=t.headers).json()["notice"]["version"]
    t.accept_notice()
    launch.put("/api/fleet", json={"notice": "  Test Transport records your trips.  \nCall 98765 43210.\n"})
    assert launch.get("/api/fleet").json() == {"all_features": False, "notice": "Test Transport records your trips.\nCall 98765 43210.", "own_notice": True}
    assert by_phone(t).status_code == 403
    assert launch.post("/api/device/notice", json={"version": old}, headers=t.headers).status_code == 409
    t.accept_notice()
    assert by_phone(t).status_code == 200
    with SessionLocal() as db:
        assert db.query(NoticeAccepted).count() == 2
    launch.put("/api/fleet", json={"notice": ""})
    assert launch.get("/api/fleet").json()["own_notice"] is False and by_phone(t).status_code == 200
