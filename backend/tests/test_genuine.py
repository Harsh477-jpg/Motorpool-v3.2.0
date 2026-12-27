"""Version 3: one session for each person, signing up, the first administrator, approvals and doubtful positions."""

import re
from datetime import timedelta

import dns.resolver
import pytest
from sqlalchemy import func, select, text

from app import genuine
from app.config import DEMO_PASSWORD, INSECURE_SECRET, Settings
from app.db import SessionLocal, engine, utcnow
from app.main import _run_purge
from app.models import Notification, Proof, User
from app.security import hash_password, setup_code
from app.seed import seed
from tests.conftest import CAR, approve, new_driver, photo, vin

ADMIN = {"email": "admin@test.example", "password": "Blue-Kettle-4417"}
ASHA = {"name": "Asha Rao", "email": "asha.rao@test.example", "password": "Quiet-Teapot-3391"}


# ---------- One session ----------


def test_a_new_sign_in_ends_the_older_one(client, other):
    assert other.post("/api/login", json=ADMIN).status_code == 200
    old = client.get("/api/me")
    assert old.status_code == 401 and "another computer" in old.json()["detail"]
    assert client.get("/api/vehicles").status_code == 401
    assert other.get("/api/me").status_code == 200
    # Being shut out does not let the old device end the new session
    client.post("/api/logout")
    assert other.get("/api/me").status_code == 200


def test_signing_out_cancels_the_token_on_the_server(client, other):
    token = client.cookies["motorpool_session"]
    assert client.post("/api/logout").status_code == 204
    r = other.get("/api/me", headers={"Cookie": f"motorpool_session={token}"})
    assert r.status_code == 401 and r.json()["detail"] == "Please sign in"
    with SessionLocal() as db:
        assert db.scalar(select(User)).session_id is None


def test_the_token_is_not_readable_by_scripts_or_kept_in_the_database(client, other):
    r = other.post("/api/login", json=ADMIN)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "token" not in r.text
    with SessionLocal() as db:
        assert db.scalar(select(User)).session_id not in other.cookies["motorpool_session"]


def test_wrong_passwords_elsewhere_do_not_lock_someone_out(client, other):
    for _ in range(12):
        other.post("/api/login", json=ADMIN | {"password": "x"}, headers={"X-Forwarded-For": "1.2.3.4, 9.9.9.9"})
    assert other.post("/api/login", json=ADMIN, headers={"X-Forwarded-For": "5.5.5.5, 9.9.9.9"}).status_code == 429  # only what our own proxy wrote counts
    assert other.post("/api/login", json=ADMIN, headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 200


# ---------- Signing up ----------


@pytest.fixture
def mail(settings, monkeypatch):
    settings(smtp_host="mail.test", smtp_from="fleet@test.example", public_url="https://fleet.test")
    monkeypatch.setattr(genuine, "accepts_mail", lambda address: "nomail" not in address)


def letters(to=ASHA["email"]):
    with SessionLocal() as db:
        return [n.body for n in db.scalars(select(Notification).where(Notification.recipient == to).order_by(Notification.id))]


def code(to=ASHA["email"]):
    return re.search(r"code is (\d{6})", letters(to)[-1])[1]


def test_sign_up_from_start_to_finish(client, other, mail):
    login = {k: ASHA[k] for k in ("email", "password")}
    assert other.get("/api/config").json()["signup"] is True
    assert other.post("/api/signup", json=ASHA).status_code == 204
    assert other.post("/api/login", json=login).json() == {"waiting_for": "email"}
    assert client.get("/api/approvals").json()["people"] == [] and len(client.get("/api/users").json()) == 1
    wrong = "000000" if code() != "000000" else "111111"
    assert other.post("/api/signup/confirm", json=login | {"code": wrong}).status_code == 400
    assert other.post("/api/signup/confirm", json=login | {"code": code()}).json() == {"waiting_for": "approval"}
    assert other.post("/api/login", json=login).json() == {"waiting_for": "approval"}
    assert other.get("/api/me").status_code == 401 and other.get("/api/vehicles").status_code == 401
    assert "Asha Rao" in letters(ADMIN["email"])[-1]
    [person] = client.get("/api/approvals").json()["people"]
    assert client.get("/api/summary").json()["waiting"] == 1
    assert client.post(f"/api/users/{person['id']}/approve", json={"role": "manager"}).json()["approved"] is True
    assert "now sign in" in letters()[-1]
    assert other.post("/api/login", json=login).json()["role"] == "manager"
    assert client.post(f"/api/users/{person['id']}/approve", json={"role": "admin"}).status_code == 409
    assert client.delete(f"/api/users/{person['id']}").status_code == 409


def test_codes_cannot_be_guessed_and_run_out(client, other, mail):
    other.post("/api/signup", json=ASHA)
    right = code()
    for i in range(5):
        assert other.post("/api/signup/confirm", json=ASHA | {"code": f"{(int(right) + 1 + i) % 1_000_000:06d}"}).status_code == 400
    assert other.post("/api/signup/confirm", json=ASHA | {"code": right}).status_code == 400  # too many tries
    assert other.post("/api/signup/resend", json=ASHA).status_code == 204
    with engine.begin() as db:
        db.execute(text("update users set email_code_until = :t where email = :e"), {"t": (utcnow() - timedelta(minutes=1)).replace(tzinfo=None), "e": ASHA["email"]})
    assert other.post("/api/signup/confirm", json=ASHA | {"code": code()}).status_code == 400  # too old


def test_nobody_can_slip_their_own_password_into_a_sign_up(client, other, mail):
    other.post("/api/signup", json=ASHA)
    other.post("/api/signup", json=ASHA | {"password": "Attacker-Horse-771"})
    assert other.post("/api/signup/confirm", json=ASHA | {"code": code()}).status_code == 401  # her password no longer fits, so she notices


def test_an_address_with_an_account_is_not_given_away_or_changed(client, other, mail):
    r = other.post("/api/signup", json=ASHA | {"email": ADMIN["email"]})
    assert r.status_code == 204 and "already has an account" in letters(ADMIN["email"])[-1]
    assert other.post("/api/login", json=ADMIN).status_code == 200


@pytest.mark.parametrize("change", [
    {"email": "x@mailinator.com"}, {"email": "not-an-address"}, {"email": "a@nomail.example"}, {"password": "Short-1"}, {"password": "alllowercase-123"}, {"password": "NoDigitsInHere-"}, {"password": "NoSymbolsHere12"},
    {"password": "Password-is-2468"}, {"password": "Xy-12345-kettle"}, {"password": "Asha-likes-Tea-7"}, {"password": "Kettle-aaaa-77X"},
])
def test_weak_sign_ups_are_refused(client, other, mail, change):
    assert other.post("/api/signup", json=ASHA | change).status_code == 422


def test_mail_domains_are_looked_up(monkeypatch):
    known = {"gmail.com", "company.in"}
    monkeypatch.setattr(genuine, "_has_mail_server", lambda address: address.split("@")[1] in known)
    assert genuine.accepts_mail("a@company.in") and not genuine.accepts_mail("a@typo.in")
    known.clear()  # a network that answers "no such name" for everything
    assert genuine.accepts_mail("a@typo.in")


def test_a_domain_without_a_mail_server(monkeypatch):
    def resolve(self, name, kind):
        raise {"gone.in": dns.resolver.NXDOMAIN, "quiet.in": dns.resolver.NoAnswer, "slow.in": dns.resolver.LifetimeTimeout}[name]
    monkeypatch.setattr(dns.resolver.Resolver, "resolve", resolve)
    assert [genuine._has_mail_server(f"a@{d}") for d in ("gone.in", "quiet.in", "slow.in")] == [False, False, True]


def test_sign_up_limits(client, other, mail, settings):
    settings(allowed_email_domains="company.example, @company.in")
    assert other.post("/api/signup", json=ASHA).status_code == 422
    assert other.post("/api/signup", json=ASHA | {"email": "asha.rao@company.in"}).status_code == 204
    settings(allow_signup=False)
    assert other.post("/api/signup", json=ASHA).status_code == 409 and other.get("/api/config").json()["signup"] is False
    settings(allow_signup=True, smtp_host="")
    assert other.post("/api/signup", json=ASHA).status_code == 409
    settings(smtp_host="mail.test", allowed_email_domains="")
    codes = [other.post("/api/signup", json=ASHA | {"email": f"p{i}@test.example"}).status_code for i in range(12)]
    assert codes[-1] == 429


def test_sign_ups_nobody_confirmed_are_cleared_away(client, other, mail):
    other.post("/api/signup", json=ASHA)
    _run_purge()
    with engine.begin() as db:
        assert db.scalar(text("select count(*) from users")) == 2
        db.execute(text("update users set created_at = created_at - interval 3 day"))
    _run_purge()
    with engine.begin() as db:
        assert db.scalar(text("select count(*) from users")) == 1


def test_refused_person_is_gone(client, other, mail):
    other.post("/api/signup", json=ASHA)
    other.post("/api/signup/confirm", json=ASHA | {"code": code()})
    [person] = client.get("/api/approvals").json()["people"]
    assert client.delete(f"/api/users/{person['id']}").status_code == 204
    assert other.post("/api/login", json=ASHA).status_code == 401


def test_only_a_mailed_link_confirms_the_address(client, other, mail):
    client.post("/api/users", json={"name": "R", "email": "r@test.example", "role": "viewer"})
    person = next(u for u in client.get("/api/users").json() if u["email"] == "r@test.example")
    passed_on = client.post(f"/api/users/{person['id']}/link").json()["path"].split("#")[1]
    assert other.post("/api/password/reset", json={"token": passed_on, "new": "Quiet-Teapot-3391"}).status_code == 204
    confirmed = lambda: next(u for u in client.get("/api/users").json() if u["id"] == person["id"])["email_verified_at"]  # noqa: E731
    assert confirmed() is None
    other.post("/api/password/forgot", json={"email": "r@test.example"})
    mailed = re.search(r"#(\S+)", letters("r@test.example")[-1])[1]
    assert other.post("/api/password/reset", json={"token": mailed, "new": "Second-Teapot-3392"}).status_code == 204
    assert confirmed()


# ---------- The first administrator ----------


def test_first_administrator_needs_the_code_from_the_log(client, other):
    mine = {"name": "Mo", "email": "boss@test.example", "password": "Quiet-Teapot-3391", "setup_code": setup_code()}
    assert other.post("/api/first-admin", json=mine).status_code == 409  # there is one
    with engine.begin() as db:
        db.execute(text("delete from users"))
    assert other.get("/api/config").json()["needs_first_admin"] is True
    assert other.post("/api/first-admin", json=mine | {"setup_code": "AAAA-BBBB-CCCC-DDDD"}).status_code == 401
    assert other.post("/api/first-admin", json=mine | {"setup_code": setup_code().lower().replace("-", " ")}).json()["role"] == "admin"
    assert other.get("/api/me").json()["email"] == "boss@test.example"
    assert other.get("/api/config").json()["needs_first_admin"] is False


def test_the_demo_password_stops_working_in_real_use(client, other):
    with SessionLocal() as db:
        db.scalar(select(User)).password_hash = hash_password(DEMO_PASSWORD)
        db.commit()
        seed(db)
    assert other.post("/api/login", json=ADMIN | {"password": DEMO_PASSWORD}).status_code == 401
    assert other.get("/api/config").json()["needs_first_admin"] is True


def test_a_real_set_up_makes_its_own_key(tmp_path):
    file = tmp_path / "key"
    first = Settings(secret_key="", secret_file=str(file), demo_data=False)
    again = Settings(secret_key=INSECURE_SECRET, secret_file=str(file), demo_data=False, admin_password=DEMO_PASSWORD)
    assert len(first.secret_key) == 64 and again.secret_key == first.secret_key and again.admin_password == ""
    assert Settings(secret_key="", secret_file=str(file), demo_data=True).secret_key == INSECURE_SECRET


def test_administrators_can_be_made_to_use_two_step(client, settings):
    settings(require_admin_two_step=True)
    assert client.get("/api/vehicles").status_code == 200
    assert client.post("/api/vehicles", json=CAR).status_code == 403 and client.get("/api/users").status_code == 403
    assert client.post("/api/me/two-step/start", json={"password": ADMIN["password"]}).status_code == 200


# ---------- Records ----------


@pytest.mark.parametrize("typed, kept", [("ka01ab1234", "KA 01 AB 1234"), ("KA-1-AB-1234", "KA 01 AB 1234"), ("DL01CAB1234", "DL 1 CAB 1234"), ("22bh1234aa", "22 BH 1234 AA"), ("T0126KA1234A", "T0126 KA 1234 A"), ("XX01AB1234", None), ("HELLO", None), ("KA01AB0000", None)])
def test_number_plates(typed, kept):
    if kept is None:
        with pytest.raises(ValueError):
            genuine.plate_number(typed)
    else:
        assert genuine.plate_number(typed) == kept == genuine.plate_number(kept)


@pytest.mark.parametrize("typed, good", [("KA01 2020 0001234", True), ("KA-0120200001234", True), ("KA012020000123", False), ("KA0120990001234", False), ("ZZ0120200001234", False)])
def test_licence_numbers(typed, good):
    if good:
        assert genuine.licence_number(typed) == "KA0120200001234"
    else:
        with pytest.raises(ValueError):
            genuine.licence_number(typed)


def test_chassis_and_phone_numbers():
    assert genuine.chassis_number("ma1ab2cd3ef456789") == "MA1AB2CD3EF456789"
    for bad in ("MA1AB2CD3EF45678", "MA1AB2CD3EF45678O", "11111111111111111"):
        with pytest.raises(ValueError):
            genuine.chassis_number(bad)
    assert genuine.phone_number("098765 43210") == "+919876543210" and genuine.phone_number("+1 415 555 0100") == "+14155550100"
    for bad in ("12345", "+91 12345 67890", "phone"):
        with pytest.raises(ValueError):
            genuine.phone_number(bad)


def pending(client, kind="vehicle"):
    return next(r for r in client.get("/api/approvals").json()["records"] if r["kind"] == kind)


@pytest.fixture
def manager(client, other):
    client.post("/api/users", json=ASHA | {"role": "manager"})
    assert other.post("/api/login", json=ASHA).status_code == 200
    return other


def test_a_vehicle_does_nothing_until_it_is_approved(client):
    v = client.post("/api/vehicles", json=CAR).json()
    d = client.get(f"/api/vehicles/{v['id']}/device").json()
    keys = {"X-Device-Id": d["device_id"], "X-Device-Key": d["device_key"]}
    reading = {"lat": 12.9, "lng": 77.6, "speed_kmh": 0, "ignition": True}
    assert v["approved"] is False and client.post("/api/device/telemetry", json=reading, headers=keys).status_code == 403
    assert client.post(f"/api/vehicles/{v['id']}/commands", json={"type": "lock"}).status_code == 409
    fuel = {"vehicle_id": v["id"], "filled_on": str(utcnow().date()), "quantity": 10, "amount": 1000, "odometer_km": 1000, "station": "S", "bill_no": "1"}
    assert client.post("/api/fuel", json=fuel).status_code == 409
    r = pending(client)
    assert len(r["missing"]) == 2 and client.post(f"/api/approvals/vehicle/{v['id']}", json={"seen": r["seen"]}).status_code == 409
    client.put(f"/api/vehicles/{v['id']}", json={k: x for k, x in CAR.items() if k != "odometer_km"} | {"vin": vin()})
    approve(client, "vehicle", v["id"])
    assert client.post("/api/device/telemetry", json=reading, headers=keys).status_code == 200


def test_a_plate_can_only_be_added_once_however_it_is_written(client):
    assert client.post("/api/vehicles", json=CAR | {"plate": "KA01AB1234"}).status_code == 201
    assert client.post("/api/vehicles", json=CAR | {"plate": "ka-1-ab-1234"}).status_code == 409


def test_made_up_vehicles_are_for_the_demo(client):
    assert client.post("/api/vehicles", json=CAR | {"simulated": True}).status_code == 422


def test_someone_else_must_approve(client, manager):
    id_ = manager.post("/api/vehicles", json=CAR | {"vin": vin()}).json()["id"]
    manager.post(f"/api/vehicle/{id_}/proofs", content=photo())
    r = pending(manager)
    assert r["own"] and r["entered_by"] == "Asha Rao" and not r["missing"]
    assert manager.post(f"/api/approvals/vehicle/{id_}", json={"seen": r["seen"]}).status_code == 403
    assert client.post(f"/api/approvals/vehicle/{id_}", json={"seen": r["seen"]}).status_code == 204
    # Changing what the certificate shows needs a new look. Changing anything else does not.
    v = manager.get(f"/api/vehicles/{id_}").json()
    body = {k: v[k] for k in ("name", "plate", "vin", "make", "model", "year", "fuel_type")}
    assert manager.put(f"/api/vehicles/{id_}", json=body | {"speed_limit_kmh": 60}).json()["approved"] is True
    assert manager.put(f"/api/vehicles/{id_}", json=body | {"plate": "KA 05 AB 9999"}).json()["approved"] is False


def test_approval_is_for_what_was_on_the_screen(client, manager):
    id_ = manager.post("/api/drivers", json={"name": "Ravi", "phone": "9876543210", "license_no": "KA0120200001234", "license_expiry": "2040-01-01"}).json()["id"]
    manager.post(f"/api/driver/{id_}/proofs", content=photo())
    seen = pending(client, "driver")["seen"]
    manager.put(f"/api/drivers/{id_}", json={"name": "Ravi", "phone": "9876543210", "license_no": "KA0120200009999", "license_expiry": "2040-01-01"})
    assert client.post(f"/api/approvals/driver/{id_}", json={"seen": seen}).status_code == 409


def test_only_approved_drivers_with_a_valid_licence_drive(client):
    waiting = client.post("/api/drivers", json={"name": "Ravi"}).json()["id"]
    assert client.post("/api/vehicles", json=CAR | {"driver_id": waiting}).status_code == 409
    fine = new_driver(client)
    with engine.begin() as db:
        db.execute(text("update drivers set license_expiry = '2020-01-01' where id = :i"), {"i": fine})
    assert "expired" in client.post("/api/vehicles", json=CAR | {"driver_id": fine}).json()["detail"]


def test_photos_are_checked_and_private(client, manager, tracker):
    url = f"/api/vehicle/{tracker.id}/proofs"
    assert client.post(url, content=b"<html><script>alert(1)</script>").status_code == 422
    assert client.post(url, content=b"\xff\xd8\xff" + b"0" * 5_000_000).status_code == 413
    same = photo()
    made = client.post(url, content=same).json()
    second = client.post("/api/drivers", json={"name": "Ravi"}).json()["id"]
    assert client.post(f"/api/driver/{second}/proofs", content=same).status_code == 409  # one bill cannot be claimed twice
    r = manager.get(f"/api/proofs/{made['id']}")
    assert r.content == same and r.headers["content-type"] == "image/png" and "sandbox" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff"
    assert manager.delete(f"/api/proofs/{made['id']}").status_code == 409  # it backs an approval
    client.patch(f"/api/users/{manager.get('/api/me').json()['id']}", json={"role": "viewer"})
    assert manager.get(f"/api/proofs/{made['id']}").status_code == 403 and manager.get("/api/approvals").status_code == 403
    assert client.delete(f"/api/proofs/{made['id']}").status_code == 204 and client.get(f"/api/vehicles/{tracker.id}").json()["approved"] is False
    assert client.get("/api/nonsense/1/proofs").status_code == 404


def test_other_branches_papers_are_hidden(client, manager, tracker):
    mine, theirs = (client.post("/api/branches", json={"name": n}).json()["id"] for n in ("A", "B"))
    client.patch(f"/api/users/{manager.get('/api/me').json()['id']}", json={"branch_id": mine})
    client.put(f"/api/vehicles/{tracker.id}", json=tracker.body | {"branch_id": theirs, "year": 2023})
    with SessionLocal() as db:
        proof = db.scalar(select(Proof.id))
    assert manager.get(f"/api/proofs/{proof}").status_code == 404 and manager.get(f"/api/vehicle/{tracker.id}/proofs").status_code == 404
    assert manager.get("/api/approvals").json()["records"] == [] and manager.get("/api/summary").json()["waiting"] == 0
    assert manager.post(f"/api/approvals/vehicle/{tracker.id}", json={"seen": "x"}).status_code == 404


def test_answers_are_not_kept_by_browsers_and_the_endpoint_list_is_hidden(client):
    assert client.get("/api/vehicles").headers["cache-control"] == "no-store"
    assert client.get("/api/openapi.json").status_code == client.get("/api/docs").status_code == 404


def test_viewers_do_not_see_licence_numbers(client, manager):
    driver = new_driver(client)
    client.post("/api/vehicles", json=CAR | {"driver_id": driver})
    assert manager.get("/api/drivers").json()[0]["license_no"].startswith("KA01")
    client.patch(f"/api/users/{manager.get('/api/me').json()['id']}", json={"role": "viewer"})
    assert manager.get("/api/drivers").json()[0]["license_no"].startswith("…")
    assert manager.get("/api/vehicles").json()[0]["driver"]["license_no"] is None


# ---------- Positions ----------


def test_one_impossible_position_is_left_out(client, tracker):
    t = utcnow() - timedelta(minutes=10)
    tracker.send(t, speed_kmh=40)
    tracker.send(t + timedelta(seconds=10), speed_kmh=40, lat=12.951)
    tracker.send(t + timedelta(seconds=20), speed_kmh=40, lat=28.6, battery_v=12.1)
    s = client.get(f"/api/vehicles/{tracker.id}").json()["state"]
    assert s["lat"] == 12.951 and s["battery_v"] == 12.1  # the rest of the reading counts
    tracker.send(t + timedelta(seconds=30), speed_kmh=40, lat=12.953)
    s = client.get(f"/api/vehicles/{tracker.id}").json()["state"]
    assert s["lat"] == 12.953 and s["odometer_km"] < 1001
    [a] = [a for a in client.get("/api/alerts").json() if a["type"] == "doubtful_position"]
    assert "impossible" in a["message"]
    assert tracker.send(t + timedelta(seconds=25), speed_kmh=40, lat=28.6).json()["accepted"] is False  # nor when it arrives late


def test_a_vehicle_that_stays_in_the_new_place_is_believed(client, tracker):
    t = utcnow() - timedelta(minutes=10)
    tracker.send(t, speed_kmh=40)
    tracker.send(t + timedelta(seconds=60), speed_kmh=40, lat=12.955)
    shown = []
    for i in range(4):
        tracker.send(t + timedelta(seconds=70 + 10 * i), speed_kmh=40, lat=28.6 + i / 1000)
        shown.append(client.get(f"/api/vehicles/{tracker.id}").json()["state"]["lat"])
    assert shown == [12.955, 12.955, 28.602, 28.603]
    v = client.get(f"/api/vehicles/{tracker.id}").json()
    assert v["state"]["lat"] == 28.603 and v["state"]["odometer_km"] < 1002
    span = {"start": str(utcnow().date() - timedelta(days=1)), "end": str(utcnow().date() + timedelta(days=1))}
    trips = client.get("/api/trips", params=span).json()
    assert len(trips) == 2 and all(x["distance_km"] < 1 for x in trips)


def test_a_made_up_location_is_not_used_and_the_manager_is_told(client, tracker):
    t = utcnow() - timedelta(minutes=10)
    assert tracker.send(t, speed_kmh=40, mock=True).json()["accepted"] is False  # there is no true place to keep yet
    tracker.send(t + timedelta(seconds=10), speed_kmh=40)
    assert tracker.send(t + timedelta(seconds=20), speed_kmh=70, lat=12.951, mock=True).json()["accepted"] is True
    state = client.get(f"/api/vehicles/{tracker.id}").json()["state"]
    assert (state["lat"], state["speed_kmh"]) == (12.95, 0)
    assert tracker.send(t + timedelta(seconds=15), speed_kmh=40, lat=12.9505, mock=True).json()["accepted"] is False
    assert [a["type"] for a in client.get("/api/alerts").json()].count("doubtful_position") == 1
    tracker.send(t + timedelta(seconds=30), speed_kmh=40, lat=28.6)  # a jump is another reason, so it is told too
    assert [a["type"] for a in client.get("/api/alerts").json()].count("doubtful_position") == 2


def test_fast_but_possible_driving_counts(client, tracker):
    t = utcnow() - timedelta(minutes=10)
    tracker.send(t, speed_kmh=120)
    assert tracker.send(t + timedelta(seconds=60), speed_kmh=120, lat=12.968).json()["accepted"] is True


def test_nothing_is_left_after_a_record_goes(client, tracker):
    with engine.begin() as db:
        assert db.scalar(select(func.count()).select_from(Proof)) == 1
        db.execute(text("delete from vehicles"))
        assert db.scalar(select(func.count()).select_from(Proof)) == 0
