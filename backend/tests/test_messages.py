"""Alerts by email, SMS and WhatsApp."""

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app import notify
from app.db import SessionLocal, utcnow
from app.models import Alert, Notification
from tests.conftest import Tracker


@pytest.fixture
def outbox(settings, monkeypatch):
    settings(smtp_host="mail.test", smtp_from="fleet@test.example", message_webhook_url="https://sms.test/send", message_webhook_channels="sms", public_url="https://fleet.test")
    out = []
    for channel in notify.CHANNELS:
        monkeypatch.setitem(notify.SENDERS, channel, lambda item: out.append((item.channel, item.recipient, item.body)))
    return out


def choose(client, **change):
    body = {"phone": "+91 98765 43210", "level": "critical", "email": True, "sms": False, "whatsapp": False} | change
    return client.put("/api/me/notifications", json=body).status_code


def test_messages_follow_each_persons_choices(client, tracker, outbox):
    tracker.send(speed_kmh=100)
    notify.run_once()
    assert outbox == []  # nobody asked for any
    assert choose(client, sms=True, whatsapp=True) == 204
    tracker.send(fault_code="P0301")
    tracker.send(energy_pct=5)
    notify.run_once()
    notify.run_once()
    text = f"Car (KA 01 AA 0001): Fault code P0301 reported\nhttps://fleet.test/vehicles/{tracker.id}"
    assert outbox == [("email", "admin@test.example", text), ("sms", "+919876543210", text)]  # WhatsApp is not set up, and low fuel is only a warning


def test_repeats_are_held_back_but_critical_ones_are_not(client, tracker, outbox):
    choose(client, level="warning")
    for _ in range(3):
        tracker.send(speed_kmh=100)
        tracker.send(speed_kmh=20, fault_code="P0301")
        tracker.send(fault_code="")
        notify.run_once()
    assert sum("Driving at" in body for *_, body in outbox) == 1
    assert sum("P0301" in body for *_, body in outbox) == 3


def test_branch_people_hear_about_their_branch_only(client, other, outbox):
    a, b = (client.post("/api/branches", json={"name": n}).json()["id"] for n in "AB")
    person = {"name": "P", "email": "p@test.example", "role": "viewer", "password": "Coral-Thimble-5518", "branch_id": a}
    client.post("/api/users", json=person)
    other.post("/api/login", json=person)
    choose(other)
    for plate, branch in (("KA 01 A 0001", a), ("KA 01 B 0001", b), ("KA 01 X 0001", None)):
        Tracker(client, plate=plate, branch_id=branch).send(fault_code="P1")
    client.post("/api/drivers", json={"name": "Asha", "branch_id": a, "license_expiry": "2020-01-01"})
    notify.run_once()
    assert [body.split(":")[0] for *_, body in outbox] == ["Car (KA 01 A 0001)", "Asha"]


def test_old_alerts_are_not_sent_after_a_long_outage(client, tracker, outbox):
    choose(client)
    tracker.send(fault_code="P1")
    with SessionLocal() as db:
        db.execute(update(Alert).values(created_at=utcnow() - timedelta(hours=2)))
        db.commit()
    notify.run_once()
    assert outbox == []


def test_failures_are_retried_then_given_up(client, tracker, outbox, monkeypatch):
    choose(client)

    def broken(_):
        raise OSError("connection refused")

    monkeypatch.setitem(notify.SENDERS, "email", broken)
    tracker.send(fault_code="P1")
    for attempt in range(1, 7):
        notify.run_once()
        with SessionLocal() as db:
            item = db.scalar(select(Notification))
            assert item.attempts == min(attempt, 5) and item.status == ("queued" if attempt < 5 else "failed")
            assert attempt >= 5 or item.next_attempt_at > utcnow()
            item.next_attempt_at = utcnow() - timedelta(seconds=1)
            db.commit()
    assert "connection refused" in client.get("/api/me/notifications").json()["recent"][0]["error"]


def test_phone_is_checked(client, outbox):
    assert choose(client, phone="12345 67890") == 422
    assert choose(client, phone=None, sms=True) == 422
    assert choose(client, phone=None) == 204


def test_test_message(client, outbox):
    assert client.post("/api/me/notifications/test").status_code == 409
    choose(client)
    assert client.post("/api/me/notifications/test").status_code == 204
    notify.run_once()
    assert len(outbox) == 1


def test_what_the_providers_are_sent(settings, monkeypatch):
    calls = []

    def post(url, **kw):
        calls.append((url, kw.get("data") or kw.get("json")))
        return httpx.Response(status[0], text="answer")

    status = [201]
    monkeypatch.setattr(notify.httpx, "post", post)
    settings(twilio_account_sid="AC1", twilio_auth_token="t", twilio_sms_from="+1555", twilio_whatsapp_from="+1666", twilio_whatsapp_template="HX1")
    for channel in ("sms", "whatsapp"):
        notify._send_text(Notification(channel=channel, recipient="+91987", body="Van: fault\nlink"))
    url = "https://api.twilio.com/2010-04-01/Accounts/AC1/Messages.json"
    assert calls == [
        (url, {"To": "+91987", "From": "+1555", "Body": "Van: fault\nlink"}),
        (url, {"To": "whatsapp:+91987", "From": "whatsapp:+1666", "ContentSid": "HX1", "ContentVariables": '{"1": "Van: fault link"}'}),
    ]
    for code, kind in ((400, notify.Permanent), (429, RuntimeError), (503, RuntimeError)):
        status[0] = code
        with pytest.raises(kind):
            notify._send_text(Notification(channel="sms", recipient="+91987", body="x"))
