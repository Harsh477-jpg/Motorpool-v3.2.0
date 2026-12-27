"""Branches, password reset, two-step sign-in and start-up safety."""

import re

import pyotp
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app import notify
from app.config import Settings
from app.db import SessionLocal
from app.models import Notification, User
from tests.conftest import CAR, Tracker

ADMIN = {"email": "admin@test.example", "password": "Blue-Kettle-4417"}


@pytest.fixture
def branches(client):
    return [client.post("/api/branches", json={"name": n}).json()["id"] for n in ("North", "South")]


@pytest.fixture
def north(client, other, branches):
    """The manager of the North branch, in their own browser."""
    person = {"name": "N", "email": "n@test.example", "role": "manager", "password": "Amber-Window-6639", "branch_id": branches[0]}
    assert client.post("/api/users", json=person).status_code == 201
    assert other.post("/api/login", json=person).status_code == 200
    return other


def test_branch_manager_sees_only_their_branch(client, north, branches):
    ours, theirs = Tracker(client, plate="KA 01 N 0001", branch_id=branches[0]), Tracker(client, plate="KA 01 S 0001", branch_id=branches[1])
    for t in (ours, theirs):
        t.send(speed_kmh=100, fault_code="P0001")
        t.send(lat=12.954, speed_kmh=0, ignition=False)
    trip = client.get("/api/trips", params={"start": "2020-01-01", "end": "2020-02-01"})
    assert trip.status_code == 200
    drivers = [client.post("/api/drivers", json={"name": n, "branch_id": b, "license_expiry": "2020-01-01"}).json()["id"] for n, b in zip("AB", branches)]

    assert [v["plate"] for v in north.get("/api/vehicles").json()] == ["KA 01 N 0001"]
    assert {a["plate"] or a["driver_name"] for a in north.get("/api/alerts").json()} == {"KA 01 N 0001", "A"}
    assert [d["name"] for d in north.get("/api/drivers").json()] == ["A"]
    assert north.get("/api/summary").json()["trips_today"] == 1 and client.get("/api/summary").json()["trips_today"] == 2
    assert north.get("/api/branches").json() == [{"id": branches[0], "name": "North"}]

    hidden = f"/api/vehicles/{theirs.id}"
    assert north.get(hidden).status_code == 404
    assert north.put(hidden, json=CAR | {"plate": "KA 01 S 0001"}).status_code == 404
    assert north.get(f"{hidden}/commands").status_code == 404
    assert north.post(f"{hidden}/commands", json={"type": "lock"}).status_code == 404
    record = {"vehicle_id": theirs.id, "odometer_km": 1}
    assert north.post("/api/maintenance", json=record | {"type": "service", "description": "x", "service_date": "2025-01-01"}).status_code == 404
    assert north.post("/api/fuel", json=record | {"filled_on": "2025-01-01", "quantity": 1, "amount": 100, "station": "S", "bill_no": "1"}).status_code == 404
    assert north.post("/api/documents", json=record | {"type": "puc", "expires_on": "2030-01-01"}).status_code == 404
    assert north.put(f"/api/drivers/{drivers[1]}", json={"name": "B"}).status_code == 404
    alert = next(a for a in client.get("/api/alerts").json() if a["plate"] == "KA 01 S 0001")
    assert north.post(f"/api/alerts/{alert['id']}/acknowledge").status_code == 404
    assert north.get(f"/api/fuel?vehicle_id={theirs.id}").json() == north.get(f"/api/documents?vehicle_id={theirs.id}").json() == []


def test_other_branches_trips_and_reports_are_hidden(client, north, branches):
    from app.telemetry import utcnow
    theirs = Tracker(client, plate="KA 01 S 0001", branch_id=branches[1])
    theirs.send(speed_kmh=30)
    theirs.send(lat=12.954, speed_kmh=0, ignition=False)
    day = utcnow().date().isoformat()
    span = {"start": "2026-01-01" if day < "2027-01-01" else day, "end": "2026-12-31" if day < "2027-01-01" else day}
    trip = client.get("/api/trips", params=span).json()[0]
    assert north.get("/api/trips", params=span).json() == []
    assert north.get(f"/api/trips/{trip['id']}").status_code == 404
    assert "KA 01 S 0001" not in north.get("/api/trips.csv", params=span).text
    assert north.get("/api/reports", params=span).json()["vehicles"] == []


def test_branch_manager_cannot_reach_outside_their_branch(client, north, branches):
    outsider = client.post("/api/drivers", json={"name": "B", "branch_id": branches[1]}).json()["id"]
    made = north.post("/api/vehicles", json=CAR | {"branch_id": branches[1]}).json()
    assert made["branch_id"] == branches[0]
    assert north.post("/api/vehicles", json=CAR | {"plate": "KA 01 N 0002", "driver_id": outsider}).status_code == 422
    assert north.post("/api/geofences", json={"name": "Z", "lat": 1, "lng": 1, "radius_m": 100}).status_code == 403


def test_branch_rules(client, branches):
    admin_with_branch = {"name": "A", "email": "a@test.example", "role": "admin", "password": "Copper-Lantern-8852", "branch_id": branches[0]}
    assert client.post("/api/users", json=admin_with_branch).status_code == 422
    person = client.post("/api/users", json=admin_with_branch | {"role": "viewer"}).json()
    assert client.patch(f"/api/users/{person['id']}", json={"active": True}).json()["branch_id"] == branches[0]
    assert client.patch(f"/api/users/{person['id']}", json={"role": "admin"}).status_code == 422
    assert client.delete(f"/api/branches/{branches[0]}").status_code == 409  # would open the whole fleet to that person
    assert client.delete(f"/api/branches/{branches[1]}").status_code == 204
    assert client.patch(f"/api/users/{person['id']}", json={"branch_id": None}).json()["branch_id"] is None


# ---------- Forgotten password ----------


def sent():
    with SessionLocal() as db:
        return db.scalars(select(Notification).order_by(Notification.id)).all()


@pytest.fixture
def email_on(settings):
    settings(smtp_host="mail.test", smtp_from="fleet@test.example", public_url="https://fleet.test")


def test_reset_link_works_once(client, other, email_on):
    assert other.post("/api/password/forgot", json={"email": "nobody@test.example"}).status_code == 204
    assert sent() == []
    assert other.post("/api/password/forgot", json={"email": ADMIN["email"]}).status_code == 204
    token = re.search(r"https://fleet\.test/reset#(\S+)", sent()[0].body)[1]
    assert other.post("/api/password/reset", json={"token": token + "x", "new": "Velvet-Orchid-9963"}).status_code == 400
    assert other.post("/api/password/reset", json={"token": token, "new": "Velvet-Orchid-9963"}).status_code == 204
    assert other.post("/api/password/reset", json={"token": token, "new": "Marble-Falcon-1174"}).status_code == 400
    assert client.get("/api/me").status_code == 401  # signed out everywhere
    assert other.post("/api/login", json=ADMIN | {"password": "Velvet-Orchid-9963"}).status_code == 200


def test_reset_token_is_not_a_session_and_is_not_kept(client, other, email_on, monkeypatch):
    other.post("/api/password/forgot", json={"email": ADMIN["email"]})
    token = re.search(r"#(\S+)", sent()[0].body)[1]
    assert other.get("/api/me", headers={"Cookie": f"motorpool_session={token}"}).status_code == 401
    assert client.post("/api/password/reset", json={"token": client.cookies["motorpool_session"], "new": "Velvet-Orchid-9963"}).status_code == 400
    monkeypatch.setitem(notify.SENDERS, "email", lambda item: None)
    notify.deliver()
    assert sent()[0].status == "sent" and sent()[0].body == ""


def test_reset_needs_email_and_is_limited(other, client, settings, email_on):
    codes = [other.post("/api/password/forgot", json={"email": ADMIN["email"]}).status_code for _ in range(4)]
    assert codes == [204] * 3 + [429]
    settings(smtp_host="")
    assert other.post("/api/password/forgot", json={"email": ADMIN["email"]}).status_code == 409
    assert other.get("/api/config").json()["password_reset"] is False


# ---------- Two-step sign-in ----------


def turn_on(client, monkeypatch, at=1_800_000_000):
    clock = {"now": at}
    monkeypatch.setattr("app.security._clock", lambda: clock["now"])
    secret = client.post("/api/me/two-step/start", json={"password": ADMIN["password"]}).json()["secret"]
    totp = pyotp.TOTP(secret)
    codes = client.post("/api/me/two-step/enable", json={"code": totp.at(at)}).json()["recovery_codes"]
    return totp, codes, clock


def test_two_step_sign_in(client, other, monkeypatch):
    totp, codes, clock = turn_on(client, monkeypatch)
    assert client.get("/api/me").json()["two_step"] is True
    assert other.post("/api/login", json=ADMIN).json() == {"two_step_needed": True}
    assert other.get("/api/me").status_code == 401
    used = totp.at(clock["now"])
    assert other.post("/api/login", json=ADMIN | {"code": used}).status_code == 401  # already used to switch it on
    clock["now"] += 30
    assert other.post("/api/login", json=ADMIN | {"code": totp.at(clock["now"])}).status_code == 200
    assert other.post("/api/login", json=ADMIN | {"code": totp.at(clock["now"])}).status_code == 401
    assert other.post("/api/login", json=ADMIN | {"code": codes[0].lower()}).status_code == 200
    assert other.post("/api/login", json=ADMIN | {"code": codes[0]}).status_code == 401
    with SessionLocal() as db:
        stored = db.scalar(select(User))
        assert totp.secret not in stored.totp_secret and codes[1] not in stored.recovery_codes


def test_two_step_needs_the_password_and_a_code_to_switch_off(client, other, monkeypatch):
    assert client.post("/api/me/two-step/start", json={"password": "wrong"}).status_code == 400
    client.post("/api/me/two-step/start", json={"password": ADMIN["password"]})
    assert client.post("/api/me/two-step/enable", json={"code": "000000"}).status_code == 400
    assert client.post("/api/login", json=ADMIN).json()["email"] == ADMIN["email"]  # not on until a code proves it works
    totp, _, clock = turn_on(client, monkeypatch)
    off = "/api/me/two-step/disable"
    assert client.post(off, json={"password": ADMIN["password"], "code": "000000"}).status_code == 400
    clock["now"] += 60
    assert client.post(off, json={"password": "wrong", "code": totp.at(clock["now"])}).status_code == 400
    assert client.post(off, json={"password": ADMIN["password"], "code": totp.at(clock["now"])}).status_code == 204
    assert client.get("/api/me").json()["two_step"] is False


def test_administrator_can_help_someone_locked_out(client, other, monkeypatch):
    person = client.post("/api/users", json={"name": "V", "email": "v@test.example", "role": "viewer", "password": "Green-Ladder-5528"}).json()
    other.post("/api/login", json={"email": "v@test.example", "password": "Green-Ladder-5528"})
    other.post("/api/me/two-step/start", json={"password": "Green-Ladder-5528"})
    with SessionLocal() as db:
        db.get(User, person["id"]).totp_enabled = True
        db.commit()
    assert other.post("/api/login", json={"email": "v@test.example", "password": "Green-Ladder-5528"}).json() == {"two_step_needed": True}
    client.patch(f"/api/users/{person['id']}", json={"reset_two_step": True})
    assert other.post("/api/login", json={"email": "v@test.example", "password": "Green-Ladder-5528"}).json()["name"] == "V"
    me = client.get("/api/me").json()["id"]
    assert client.patch(f"/api/users/{me}", json={"reset_two_step": True}).status_code == 400


# ---------- Start-up ----------


def test_a_live_server_refuses_demo_settings():
    good = {"production": True, "secret_key": "k" * 40, "admin_password": "Walnut-Bridge-6629", "demo_data": False, "cookie_secure": True, "public_url": "https://fleet.test"}
    Settings(**good)
    for change in ({"secret_key": "short"}, {"demo_data": True}, {"cookie_secure": False}, {"public_url": "http://fleet.test"}):
        with pytest.raises(ValidationError):
            Settings(**good | change)
