"""Version 2.1: phones as trackers, late readings, notifications on devices, invitations, the activity log and the set-up page."""

import json
from datetime import timedelta

import http_ece
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02
from sqlalchemy import select, text

from app import notify, push
from app.db import SessionLocal, engine, utcnow
from app.manage import check_share
from app.models import Alert, Driver, Notification, PushDevice, User
from app.security import hash_password
from app.seed import _demo
from app.telemetry import periodic_checks
from tests.test_api import today

FCM = "https://fcm.googleapis.com/fcm/send/abc"


def b64(raw: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class Browser:
    """Holds the keys a real browser would make."""

    def __init__(self, endpoint=FCM):
        self.key, self.auth = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"
        raw = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.subscription = {"endpoint": endpoint, "keys": {"p256dh": b64(raw), "auth": b64(self.auth)}}


def user(client, other, role="viewer", email="v@test.example", **more):
    made = client.post("/api/users", json={"name": "V", "email": email, "role": role, "password": "Green-Ladder-5528", **more}).json()
    other.post("/api/login", json={"email": email, "password": "Green-Ladder-5528"})
    return made


def activity(client):
    return [" ".join(x for x in (e["user_name"], e["action"], e["kind"], e["name"], e["detail"]) if x) for e in client.get("/api/activity").json()]


# ---------- Phones ----------


def test_phone_shares_its_position_but_takes_no_commands(client, tracker):
    tracker.accept_notice()
    phone = tracker.headers | {"X-Tracker": "phone"}
    seen = client.get("/api/device", headers=phone).json()
    assert (seen["name"], seen["plate"], seen["driver"]) == ("Car", "KA 01 AA 0001", None)
    assert client.get("/api/device", headers=phone | {"X-Device-Key": "wrong"}).status_code == 401
    body = {"lat": 12.95, "lng": 77.6, "speed_kmh": 0, "ignition": True}
    client.post("/api/device/telemetry", json=body, headers=phone)
    v = client.get(f"/api/vehicles/{tracker.id}").json()
    assert (v["phone"], v["commands"], v["activity"]) == (True, [], "idling")
    assert client.post(f"/api/vehicles/{tracker.id}/commands", json={"type": "lock"}).status_code == 409
    # A proper tracker takes over as soon as it reports.
    tracker.send()
    assert client.get(f"/api/vehicles/{tracker.id}").json()["phone"] is False


def test_phone_between_trips_is_parked_not_lost(client, tracker):
    tracker.accept_notice()
    long_ago = utcnow() - timedelta(days=2)
    send = lambda ignition: client.post("/api/device/telemetry", json={"ts": long_ago.isoformat(), "lat": 12.95, "lng": 77.6, "speed_kmh": 0, "ignition": ignition}, headers=tracker.headers | {"X-Tracker": "phone"})  # noqa: E731
    send(True)
    assert client.get(f"/api/vehicles/{tracker.id}").json()["activity"] == "offline"  # stopped in the middle of a trip
    long_ago += timedelta(seconds=5)
    send(False)
    assert client.get(f"/api/vehicles/{tracker.id}").json()["activity"] == "parked"
    with SessionLocal() as db:
        periodic_checks(db)
        db.commit()
        assert db.scalar(select(Alert).where(Alert.type == "offline")) is None


# ---------- Late readings ----------


def test_late_reading_joins_its_trip(client, tracker):
    t = utcnow() - timedelta(minutes=10)
    at = lambda s: t + timedelta(seconds=s)  # noqa: E731
    tracker.send(at(0), speed_kmh=40, lat=12.95, lng=77.60)
    tracker.send(at(60), speed_kmh=40, lat=12.96, lng=77.60)
    late = dict(speed_kmh=70, lat=12.955, lng=77.61)
    assert tracker.send(at(30), **late).json()["accepted"] is True
    assert tracker.send(at(30), **late).json()["accepted"] is False  # repeated
    assert tracker.send(at(-30), **late).json()["accepted"] is False  # before the trip
    assert client.get(f"/api/vehicles/{tracker.id}").json()["state"]["lat"] == 12.96
    [trip] = client.get("/api/trips", params={"start": today() - timedelta(days=1), "end": today()}).json()
    assert trip["max_speed_kmh"] == 70
    assert trip["distance_km"] == pytest.approx(2.44, abs=0.05)  # 1.11 km straight, 2.44 km by way of the late point
    points = client.get(f"/api/trips/{trip['id']}").json()["points"]
    assert [p["lat"] for p in points] == [12.95, 12.955, 12.96]


def test_late_reading_leaves_an_odometer_alone(client, tracker):
    t = utcnow() - timedelta(minutes=10)
    for s, odo, lat in ((0, 1000, 12.95), (60, 1002, 12.96)):
        tracker.send(t + timedelta(seconds=s), speed_kmh=40, odometer_km=odo, lat=lat)
    tracker.send(t + timedelta(seconds=30), speed_kmh=40, odometer_km=1001, lat=12.955, lng=77.7)
    [trip] = client.get("/api/trips", params={"start": today() - timedelta(days=1), "end": today()}).json()
    assert trip["distance_km"] == pytest.approx(2)
    assert client.get(f"/api/vehicles/{tracker.id}").json()["state"]["odometer_km"] == 1002


# ---------- Notifications on devices ----------


def test_only_known_push_services_are_called(client):
    good = Browser().subscription
    for endpoint in ("http://fcm.googleapis.com/x", "https://evil.example/x", "https://fcm.googleapis.com.evil.example/x", "https://fcm.googleapis.com:8443/x", "https://a@fcm.googleapis.com/x", "https://127.0.0.1/x", "https://notfcm.googleapis.com/", "https://[bad"):
        assert client.post("/api/me/push", json=good | {"endpoint": endpoint}).status_code == 422, endpoint
    for endpoint in (FCM, "https://updates.push.services.mozilla.com/wpush/v2/x", "https://web.push.apple.com/x", "https://wns2-bn3p.notify.windows.com/w/?token=x"):
        assert client.post("/api/me/push", json=good | {"endpoint": endpoint}).status_code == 204, endpoint


def test_alert_reaches_the_browser_encrypted(client, tracker, settings, monkeypatch):
    settings(public_url="https://fleet.example")
    browser, calls = Browser(), []
    assert client.post("/api/me/push", json=browser.subscription).status_code == 204

    class Reply:
        status_code, text, reason = 201, "", "Created"

    monkeypatch.setattr("pywebpush.requests.post", lambda url, **kw: calls.append((url, kw)) or Reply())
    tracker.send(coolant_c=120)
    notify.run_once()
    [(url, sent)] = calls
    assert url == FCM and b"overheating" not in sent["data"]
    message = json.loads(http_ece.decrypt(sent["data"], private_key=browser.key, auth_secret=browser.auth, version="aes128gcm"))
    assert message["title"] == "Car: Engine is overheating: 120 °C"
    assert message["path"] == f"/vehicles/{tracker.id}" and "http" not in message["body"]
    headers = {k.lower(): v for k, v in sent["headers"].items()}
    assert Vapid02.verify(headers["authorization"]) and push.public_key() in headers["authorization"]


def test_gone_browser_is_forgotten_and_devices_can_be_removed(client, tracker, monkeypatch):
    client.post("/api/me/push", json=Browser().subscription)
    monkeypatch.setattr(push, "send", lambda *_: 410)
    tracker.send(coolant_c=120)
    notify.run_once()
    with SessionLocal() as db:
        assert db.scalar(select(PushDevice)) is None
        assert db.scalar(select(Notification)).status == "failed"
    client.post("/api/me/push", json=Browser().subscription)
    assert client.get("/api/me/push").json()["devices"] == 1
    client.post("/api/me/push/remove", json={"endpoint": FCM})
    assert client.get("/api/me/push").json()["devices"] == 0


def test_shared_computer_notifies_the_last_person_only(client, other):
    user(client, other)
    client.post("/api/me/push", json=Browser().subscription)
    other.post("/api/me/push", json=Browser().subscription)
    assert client.get("/api/me/push").json()["devices"] == 0
    assert other.get("/api/me/push").json()["devices"] == 1


# ---------- Inviting people ----------


def test_invited_person_chooses_a_password_through_a_link(client, other):
    made = client.post("/api/users", json={"name": "New", "email": "new@test.example", "role": "manager"}).json()
    assert made["invited"] is True
    for guess in ("", "!", "anything-at-all"):
        assert other.post("/api/login", json={"email": "new@test.example", "password": guess}).status_code == 401
    link = client.post(f"/api/users/{made['id']}/link").json()
    token = link["path"].removeprefix("/reset#")
    assert other.post("/api/password/reset", json={"token": token, "new": "Cedar-Pebble-2285"}).status_code == 204
    assert other.post("/api/password/reset", json={"token": token, "new": "Linen-Harbor-3396"}).status_code == 400
    assert other.post("/api/login", json={"email": "new@test.example", "password": "Cedar-Pebble-2285"}).json()["invited"] is False
    assert other.post(f"/api/users/{made['id']}/link").status_code == 403


def test_import_people(client, other, settings):
    client.post("/api/branches", json={"name": "Mysuru"})
    head = "name,email,role,branch,phone\n"
    bad = client.post("/api/import/users?save=true", content=head + "A,a@x.in,boss,,\nB,admin@test.example,viewer,,\nC,c@x.in,admin,Mysuru,\nD,d@x.in,viewer,Nowhere,\nE,e@x.in,viewer,,\nF,E@x.in,viewer,,\n").json()
    assert [p["row"] for p in bad["problems"]] == [2, 3, 4, 5, 7] and bad["saved"] == 0
    settings(smtp_host="mail", smtp_from="a@b.c", public_url="https://fleet.example")
    assert client.post("/api/import/users?save=true", content=head + "Asha,asha@x.in,Manager,mysuru,+91 98765 43210\nRavi,ravi@x.in,administrator,,\n").json()["saved"] == 2
    people = {u["name"]: u for u in client.get("/api/users").json()}
    assert people["Asha"]["role"] == "manager" and people["Asha"]["branch_id"] and people["Ravi"]["role"] == "admin"
    with SessionLocal() as db:
        invitations = db.scalars(select(Notification)).all()
        assert {n.recipient for n in invitations} == {"asha@x.in", "ravi@x.in"} and all("https://fleet.example/reset#" in n.body and n.secret for n in invitations)
    user(client, other, role="manager")
    assert other.post("/api/import/users", content=head + "Z,z@x.in,admin,,\n").status_code == 403


# ---------- Activity ----------


def test_activity_says_who_changed_what(client, other, tracker):
    user(client, other, role="manager")
    body = tracker.body | {"speed_limit_kmh": 60}
    assert other.put(f"/api/vehicles/{tracker.id}", json=body).status_code == 200
    other.put(f"/api/vehicles/{tracker.id}", json=body)  # nothing new, so not logged
    tracker.send()
    other.post(f"/api/vehicles/{tracker.id}/commands", json={"type": "horn_lights"})
    client.post(f"/api/vehicles/{tracker.id}/device/rotate")
    client.post("/api/import/drivers?save=true", content="name\nOne\nTwo\n")
    log = activity(client)
    assert log[:4] == ["Administrator imported 2 drivers", "Administrator changed vehicle Car tracker key", "V sent command horn lights for Car", "V changed vehicle Car speed limit kmh from 80 to 60"]
    assert "V signed in on a computer" in log and "Administrator added person V" in log
    assert other.get("/api/activity").status_code == 403


def test_activity_never_holds_secrets_and_outlives_the_person(client, other):
    made = user(client, other)
    client.patch(f"/api/users/{made['id']}", json={"password": "Ivory-Meadow-4407"})
    other.post("/api/login", json={"email": "v@test.example", "password": "Ivory-Meadow-4407"})
    other.post("/api/me/two-step/start", json={"password": "Ivory-Meadow-4407"})
    log = activity(client)
    assert "Administrator changed person V password" in log and "V changed person V two-step sign-in" in log
    assert "argon2" not in " ".join(log)
    with engine.begin() as db:
        db.execute(text("delete from users where email = 'v@test.example'"))
    assert "V signed in on a computer" in activity(client)
    page = client.get("/api/activity").json()
    assert client.get("/api/activity", params={"before": page[0]["id"]}).json() == page[1:]


# ---------- Set-up ----------


def items(client):
    return {i["key"]: i for i in client.get("/api/setup").json()["items"]}


def test_setup_page_follows_real_progress(client, other, tracker, settings, tmp_path):
    tracker.accept_notice()
    before = items(client)
    assert before["vehicles"]["done"] and not any(before[k]["done"] for k in ("tracking", "notifications", "email", "address", "backup", "relay", "two_step"))
    client.post("/api/device/telemetry", json={"lat": 12.95, "lng": 77.6, "speed_kmh": 0, "ignition": True}, headers=tracker.headers | {"X-Tracker": "phone"})
    client.post("/api/me/push", json=Browser().subscription)
    marker = tmp_path / "last"
    settings(public_url="https://fleet.example", backup_marker=str(marker))
    assert items(client)["backup"]["detail"] == "None yet"
    marker.touch()
    after = items(client)
    assert all(after[k]["done"] for k in ("tracking", "notifications", "address", "backup")) and "1 by phone" in after["tracking"]["detail"]
    user(client, other, role="manager")
    assert other.get("/api/setup").status_code == 403


def test_removing_the_sample_fleet_keeps_everything_else(client, tracker):
    mine = client.post("/api/drivers", json={"name": "Real driver", "license_no": "KA0120200001234"}).json()
    with SessionLocal() as db:
        _demo(db)
        db.commit()
        kept = db.scalar(select(Driver).where(Driver.name == "Arun Kumar"))
        kept_id, kept_branch = kept.id, kept.branch_id
    body = tracker.body | {"driver_id": kept_id}
    client.put(f"/api/vehicles/{tracker.id}", json=body)
    assert client.get("/api/setup").json()["sample_vehicles"] == 12
    assert client.delete("/api/setup/sample").status_code == 204
    assert [v["name"] for v in client.get("/api/vehicles").json()] == ["Car"]
    assert {d["id"] for d in client.get("/api/drivers").json()} == {mine["id"], kept_id}  # one is now driving a real vehicle
    assert [b["id"] for b in client.get("/api/branches").json()] == [kept_branch]
    assert client.get("/api/geofences").json() == [] and {b["vehicle_name"] for b in client.get("/api/fuel").json()} == {"Car"}
    assert client.delete("/api/setup/sample").status_code == 409


def test_public_test_address_needs_own_password_and_key(client, settings):
    settings(secret_key="x" * 40)
    check_share()
    client.post("/api/login", json={"email": "admin@test.example", "password": "Blue-Kettle-4417"})
    client.post("/api/users", json={"name": "W", "email": "w@test.example", "role": "viewer"})
    with SessionLocal() as db:
        db.scalar(select(User).where(User.email == "w@test.example")).password_hash = hash_password("motorpool-demo")
        db.commit()
    with pytest.raises(SystemExit, match="w@test.example"):
        check_share()
