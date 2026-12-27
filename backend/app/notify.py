"""Sends alerts as browser notifications and by email, SMS and WhatsApp.

Messages are queued in the database first and sent by a background task, so a slow or broken
provider never holds up tracking, and nothing is lost if the server restarts.
"""

import json
import logging
import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage

import httpx
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, joinedload, object_session

from . import features, push
from .config import get_settings
from .db import SessionLocal, utcnow
from .models import Alert, Notification, PushDevice, User

log = logging.getLogger("motorpool")
LEVELS = {"critical": ("critical",), "warning": ("critical", "warning"), "info": ("critical", "warning", "info")}
CHANNELS = ("push", "email", "sms", "whatsapp")
MAX_ATTEMPTS = 5
STALE = timedelta(hours=1)


class Permanent(Exception):
    """Trying again would not help."""


def available() -> dict[str, bool]:
    s = get_settings()
    hook = {c.strip() for c in s.message_webhook_channels.split(",")} if s.message_webhook_url else set()
    twilio = bool(s.twilio_account_sid and s.twilio_auth_token)
    return {"push": True, "email": bool(s.smtp_host and s.smtp_from), "sms": bool(twilio and s.twilio_sms_from) or "sms" in hook, "whatsapp": bool(twilio and s.twilio_whatsapp_from) or "whatsapp" in hook}


def usable(db: Session) -> dict[str, bool]:
    """The launch version sends notifications and email only."""
    return available() | ({} if features.everything(db) else {"sms": False, "whatsapp": False})


def queue(db: Session, user: User, channel: str, subject: str, body: str, alert_id: int | None = None, secret: bool = False) -> None:
    if channel == "push":  # one for each device they switched on
        for device_id in db.scalars(select(PushDevice.id).where(PushDevice.user_id == user.id)):
            db.add(Notification(user_id=user.id, alert_id=alert_id, channel=channel, recipient=str(device_id), subject=subject[:200], body=body, secret=secret))
        return
    recipient = user.email if channel == "email" else user.phone
    if recipient:
        db.add(Notification(user_id=user.id, alert_id=alert_id, channel=channel, recipient=recipient, subject=subject[:200], body=body, secret=secret))


def fan_out(db: Session) -> None:
    """Turns new alerts into messages for the people who asked for them."""
    settings, now = get_settings(), utcnow()
    alerts = db.scalars(select(Alert).options(joinedload(Alert.vehicle), joinedload(Alert.driver)).where(Alert.notified.is_(False)).order_by(Alert.id).limit(200)).all()
    if not alerts:
        return
    ways = usable(db)
    has_push = User.id.in_(select(PushDevice.user_id))
    users = db.scalars(select(User).where(User.active, or_(has_push, User.notify_email, User.notify_sms, User.notify_whatsapp))).all()
    for alert in alerts:
        alert.notified = True
        if not users or now - alert.created_at > STALE or _repeated(db, alert, now - timedelta(minutes=settings.notify_cooldown_minutes)):
            continue
        about = alert.vehicle or alert.driver
        subject = f"{about.name}: {alert.message}"
        text = f"{alert.vehicle.name} ({alert.vehicle.plate}): {alert.message}" if alert.vehicle else f"{alert.driver.name}: {alert.message}"
        path = f"/vehicles/{alert.vehicle_id}" if alert.vehicle_id else "/drivers"
        link = f"\n{settings.public_url.rstrip('/')}{path}" if settings.public_url else ""
        for user in users:
            if alert.severity not in LEVELS[user.notify_level] or user.branch_id not in (None, about.branch_id):
                continue
            for channel in CHANNELS:
                if ways[channel] and wants(user, channel):
                    queue(db, user, channel, subject, text + link, alert.id)


def wants(user: User, channel: str) -> bool:
    return channel == "push" or getattr(user, f"notify_{channel}")


def _repeated(db: Session, alert: Alert, since) -> bool:
    """A vehicle that speeds ten times in a row should not send ten messages. Critical alerts always go out."""
    if alert.severity == "critical" or alert.vehicle_id is None:
        return False
    earlier = select(func.max(Notification.created_at)).join(Alert, Alert.id == Notification.alert_id).where(Alert.vehicle_id == alert.vehicle_id, Alert.type == alert.type, Alert.id != alert.id)
    if alert.type.startswith("geofence"):  # different zones are different news
        earlier = earlier.where(Alert.message == alert.message)
    last = db.scalar(earlier)
    return last is not None and last > since


def deliver(limit: int = 50) -> None:
    """Sends what is due. Each result is saved at once, so a crash cannot send a whole batch twice."""
    with SessionLocal() as db:
        ids = db.scalars(select(Notification.id).where(Notification.status == "queued", Notification.next_attempt_at <= utcnow()).order_by(Notification.id).limit(limit)).all()
        for id_ in ids:
            item = db.get(Notification, id_)
            item.attempts += 1
            try:
                SENDERS[item.channel](item)
                item.status, item.sent_at, item.error = "sent", utcnow(), None
            except Exception as e:  # any provider or network failure
                item.error = f"{type(e).__name__}: {e}"[:255]
                if isinstance(e, Permanent) or item.attempts >= MAX_ATTEMPTS:
                    item.status = "failed"
                    log.warning("Could not send a %s message: %s", item.channel, item.error)
                else:
                    item.next_attempt_at = utcnow() + timedelta(minutes=2 ** item.attempts)
            if item.secret and item.status != "queued":
                item.body = ""
            db.commit()


def purge(db: Session) -> None:
    old = utcnow() - timedelta(days=90)
    db.query(Notification).where(Notification.created_at < old).delete(synchronize_session=False)
    db.commit()


def run_once() -> None:
    with SessionLocal() as db:
        fan_out(db)
        db.commit()
    deliver()


def hush(db: Session) -> None:
    """Marks everything as already told. Used for the sample fleet's made-up history."""
    db.execute(update(Alert).values(notified=True))


# ---------- Providers ----------


def _send_push(item: Notification) -> None:
    db = object_session(item)
    device = db.get(PushDevice, int(item.recipient))
    if device is None:
        raise Permanent("Notifications were switched off on that device")
    # The link travels separately, so that a tap opens it.
    text, _, link = item.body.partition("\nhttp")
    path = "/" + link.split("/", 3)[3] if link.count("/") >= 3 else "/alerts"
    status = push.send(device, {"title": item.subject, "body": text, "path": path, "tag": f"alert-{item.alert_id}"})
    if status in (404, 410):  # the person removed the permission, or the browser is gone
        db.delete(device)
        raise Permanent("That device no longer accepts notifications")
    if status >= 400:
        raise (RuntimeError if status == 429 or status >= 500 else Permanent)(f"The push service answered {status}")


def _send_email(item: Notification) -> None:
    s = get_settings()
    if not available()["email"]:
        raise Permanent("Email is not set up")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, item.recipient, " ".join(item.subject.split())
    msg.set_content(item.body)
    context = ssl.create_default_context()
    server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=20, context=context) if s.smtp_security == "tls" else smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20)
    with server:
        if s.smtp_security == "starttls":
            server.starttls(context=context)
        if s.smtp_user:
            server.login(s.smtp_user, s.smtp_password)
        try:
            server.send_message(msg)
        except smtplib.SMTPRecipientsRefused as e:
            code = next(iter(e.recipients.values()))[0]
            raise (Permanent if code >= 500 else RuntimeError)(f"The mail server refused the address ({code})") from e


def _send_text(item: Notification) -> None:
    s = get_settings()
    sender = s.twilio_whatsapp_from if item.channel == "whatsapp" else s.twilio_sms_from
    if s.twilio_account_sid and s.twilio_auth_token and sender:
        prefix = "whatsapp:" if item.channel == "whatsapp" else ""
        data = {"To": prefix + item.recipient, "From": prefix + sender}
        if item.channel == "whatsapp" and s.twilio_whatsapp_template:
            # WhatsApp only lets a business start a chat with an approved template, and its variables cannot hold line breaks.
            data |= {"ContentSid": s.twilio_whatsapp_template, "ContentVariables": json.dumps({"1": " ".join(item.body.split())})}
        else:
            data["Body"] = item.body
        reply = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Messages.json", data=data, auth=(s.twilio_account_sid, s.twilio_auth_token), timeout=20)
    elif available()[item.channel]:
        headers = {"Authorization": f"Bearer {s.message_webhook_key}"} if s.message_webhook_key else {}
        reply = httpx.post(s.message_webhook_url, json={"channel": item.channel, "to": item.recipient, "text": item.body}, headers=headers, timeout=20)
    else:
        raise Permanent(f"{item.channel} is not set up")
    if reply.status_code >= 400:
        busy = reply.status_code in (408, 429) or reply.status_code >= 500
        raise (RuntimeError if busy else Permanent)(f"The provider answered {reply.status_code}: {reply.text[:150]}")


SENDERS = {"push": _send_push, "email": _send_email, "sms": _send_text, "whatsapp": _send_text}
