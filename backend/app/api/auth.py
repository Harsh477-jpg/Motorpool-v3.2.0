"""Signing in and up, passwords, two-step sign-in and each person's own message settings."""

import threading

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import audit, features, genuine, notify, push
from .. import schemas as sc
from ..config import DEMO_PASSWORD, get_settings
from ..db import get_db, utcnow
from ..models import Notification, PushDevice, User
from ..security import (
    CODE_MINUTES, COOKIE, INVITE_MINUTES, RESET_MINUTES, address_limiter, check_email_code, check_second_step, check_setup_code, check_totp, clear_two_step, create_reset_token, current_user, device_kind, end_session,
    hash_password, login_limiter, needs_first_admin, new_email_code, new_recovery_codes, new_session, new_totp, reset_limiter, session_open, signup_limiter, user_from_reset_token, verify_password, visitor,
)

settings = get_settings()
router = APIRouter()
_one_at_a_time = threading.Lock()  # the API is a single process


def can_email_links() -> bool:
    return notify.available()["email"] and bool(get_settings().public_url)


def can_sign_up(db: Session) -> bool:
    return get_settings().allow_signup and notify.available()["email"] and features.everything(db)


@router.get("/config")
def public_config(db: Session = Depends(get_db)):
    """Tells the sign-in page what to offer."""
    demo = settings.demo_data and settings.admin_password == DEMO_PASSWORD
    return {
        "demo_login": {"email": settings.admin_email, "password": settings.admin_password} if demo else None,
        "timezone": settings.fleet_timezone, "password_reset": can_email_links(),
        "demo": settings.demo_data, "signup": can_sign_up(db), "needs_first_admin": needs_first_admin(db), "admin_two_step": settings.require_admin_two_step, "all_features": features.everything(db),
    }


def _start_session(db: Session, response: Response, user: User, kind: str) -> None:
    """Call it last: it saves, and only then hands out the token. A script on the page cannot read this cookie."""
    token = new_session(user, kind)
    db.commit()
    response.set_cookie(COOKIE, token, max_age=settings.session_hours * 3600, httponly=True, samesite="strict", secure=settings.cookie_secure)


def _wrong(message: str, *limits: tuple) -> HTTPException:
    for limiter, key in limits:
        limiter.fail(key)
    return HTTPException(401, message)


def _password_ok(db: Session, request: Request, email: str, password: str) -> User:
    """Finds the person and checks the password. Never says which of the two was wrong."""
    who, key = visitor(request), f"{email} {visitor(request)}"  # by address too, or anyone could lock someone else out
    login_limiter.check(key)
    address_limiter.check(who)
    user = db.scalar(select(User).where(User.email == email).with_for_update())  # locked, so one code cannot be used twice at once
    if not verify_password(password, user.password_hash if user else None) or not user.active:
        raise _wrong("Wrong email or password", (login_limiter, key), (address_limiter, who))
    return user


@router.post("/login", response_model=sc.UserOut | sc.TwoStepNeeded | sc.Waiting)
def login(body: sc.LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user = _password_ok(db, request, body.email, body.password)
    if not user.approved:
        return sc.Waiting(waiting_for="approval" if user.email_verified_at else "email")
    if user.totp_enabled:
        if not body.code:
            return sc.TwoStepNeeded()
        if not check_second_step(user, body.code):
            raise _wrong("That code is not right. Codes change every 30 seconds and work once.", (login_limiter, f"{body.email} {visitor(request)}"), (address_limiter, visitor(request)))
    kind = device_kind(request)
    audit.record(db, user, "signed in", detail=f"on a {kind}" + (", which ended an earlier session" if session_open(user, kind) else ""))
    _start_session(db, response, user, kind)
    return user


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Cancels the token here too, so a copy of it is worth nothing afterwards."""
    response.delete_cookie(COOKIE)
    try:
        end_session(current_user(request, db), request.state.kind)
    except HTTPException:
        return  # already over
    db.commit()


# ---------- Signing up ----------


def _send_code(db: Session, user: User) -> None:
    notify.queue(db, user, "email", "Your Motorpool code", f"Hello {user.name},\n\nYour code is {new_email_code(user)}. It works for {CODE_MINUTES} minutes.\n\nIf you did not ask for a Motorpool account, ignore this message.", secret=True)


@router.post("/signup", status_code=204)
def signup(body: sc.SignupIn, request: Request, db: Session = Depends(get_db)):
    """Gives the same answer whether or not the address already has an account. The email tells its owner."""
    if not can_sign_up(db):
        raise HTTPException(409, "Signing up is not possible here. Ask your administrator for an account.")
    for limiter, key in ((signup_limiter, visitor(request)), (reset_limiter, f"signup:{body.email}")):
        limiter.check(key)
        limiter.fail(key)
    if not genuine.allowed_domain(body.email):
        raise HTTPException(422, "Use your work email address")
    if not genuine.accepts_mail(body.email):
        raise HTTPException(422, "This address cannot receive email. Check the part after the @")
    hashed = hash_password(body.password)  # before looking, so the time taken tells nothing
    user = db.scalar(select(User).where(User.email == body.email).with_for_update())
    if user is None:
        user = User(name=body.name, email=body.email, password_hash=hashed, role="viewer", approved=False)
        db.add(user)
        db.flush()
        _send_code(db, user)
    elif not user.approved and user.email_verified_at is None:
        user.name, user.password_hash = body.name, hashed  # nobody has proved to own the address yet
        _send_code(db, user)
    elif user.active:
        notify.queue(db, user, "email", "You already have a Motorpool account", f"Hello {user.name},\n\nSomeone, perhaps you, tried to sign up with this address. It already has an account, so nothing was changed. If you forgot your password, choose \"Forgot your password?\" on the sign-in page.")
    db.commit()


@router.post("/signup/confirm", response_model=sc.Waiting)
def confirm_email(body: sc.ConfirmEmailIn, request: Request, db: Session = Depends(get_db)):
    """Asks for the password as well, so nobody can slip their own password into someone else's sign-up."""
    user = _password_ok(db, request, body.email, body.password)
    if user.approved or user.email_verified_at:
        return sc.Waiting(waiting_for="approval")
    right = check_email_code(user, body.code)
    if right:
        _tell_admins(db, user)
    db.commit()
    if not right:
        raise HTTPException(400, "That code is not right, or it is too old. Ask for a new one if it does not work.")
    return sc.Waiting(waiting_for="approval")


@router.post("/signup/resend", status_code=204)
def resend_code(body: sc.LoginIn, request: Request, db: Session = Depends(get_db)):
    user = _password_ok(db, request, body.email, body.password)
    reset_limiter.check(f"signup:{user.email}")
    reset_limiter.fail(f"signup:{user.email}")
    if not user.approved and not user.email_verified_at:
        _send_code(db, user)
        db.commit()


def _tell_admins(db: Session, user: User) -> None:
    link = f"\n{settings.public_url.rstrip('/')}/approvals" if settings.public_url else ""
    for admin in db.scalars(select(User).where(User.role == "admin", User.active, User.approved)):
        for channel in ("push", "email"):
            notify.queue(db, admin, channel, "Someone asks for a Motorpool account", f"{user.name} ({user.email}) signed up and confirmed the address. Give them a role only if you know them.{link}")


@router.post("/first-admin", response_model=sc.UserOut, status_code=201)
def first_admin(body: sc.FirstAdminIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Only while nobody can administer this server, and only with the code from its log."""
    who = visitor(request)
    address_limiter.check(who)
    if not check_setup_code(body.setup_code):
        raise _wrong("That set-up code is not right. It is in the log of the API.", (address_limiter, who))
    with _one_at_a_time:
        if not needs_first_admin(db):
            raise HTTPException(409, "There is already an administrator. Sign in, or ask them for an account.")
        user = db.scalar(select(User).where(User.email == body.email))
        if user is None:
            user = User(email=body.email)
            db.add(user)
        user.name, user.role, user.branch_id, user.active, user.approved, user.password_hash = body.name, "admin", None, True, True, hash_password(body.password)
        clear_two_step(user)
        db.flush()
        audit.record(db, user, "became the first administrator")
        user.end_sessions()
        _start_session(db, response, user, device_kind(request))
    return user


@router.get("/me", response_model=sc.UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/me/password", status_code=204)
def change_password(body: sc.PasswordIn, request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(400, "Your current password is not right")
    set_password(user, body.new)
    user.end_sessions()
    _start_session(db, response, user, request.state.kind)


@router.get("/me/sessions")
def my_sessions(request: Request, user: User = Depends(current_user)):
    here = request.state.kind
    other = "phone" if here == "computer" else "computer"
    return {"here": here, "other": other if session_open(user, other) else None}


@router.delete("/me/sessions/other", status_code=204)
def end_other_session(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """For a phone that was lost, or a computer left signed in."""
    other = "phone" if request.state.kind == "computer" else "computer"
    if session_open(user, other):
        end_session(user, other)
        audit.record(db, user, "signed out", detail=f"their {other}, from the other device")
        db.commit()


def set_password(user: User, password: str) -> None:
    try:
        genuine.not_about(password, user.name, user.email)
    except ValueError as e:
        raise HTTPException(422, str(e).capitalize()) from e
    user.password_hash = hash_password(password)


# ---------- Forgotten password ----------


def send_link(db: Session, user: User, invite: bool = False) -> None:
    # After #, so the token never reaches server logs.
    link = f"{get_settings().public_url.rstrip('/')}/reset#{create_reset_token(user, INVITE_MINUTES if invite else RESET_MINUTES, mailed=True)}"
    if invite:
        subject = "Your Motorpool account"
        text = f"Hello {user.name},\n\nYou can now use Motorpool, the fleet tracker. Open this link to choose your password. It works once, for {INVITE_MINUTES // 1440} days.\n\n{link}\n\nThen sign in with {user.email}."
    else:
        subject = "Reset your Motorpool password"
        text = f"Hello {user.name},\n\nOpen this link to choose a new Motorpool password. It works once, for {RESET_MINUTES} minutes.\n\n{link}\n\nIf you did not ask for this, ignore this message. Your password has not changed."
    notify.queue(db, user, "email", subject, text, secret=True)


@router.post("/password/forgot", status_code=204)
def forgot(body: sc.ForgotIn, db: Session = Depends(get_db)):
    """Gives the same answer whether or not the address has an account."""
    if not can_email_links():
        raise HTTPException(409, "Email is not set up here. Ask your administrator for a new password.")
    reset_limiter.check(body.email)
    reset_limiter.fail(body.email)
    user = db.scalar(select(User).where(User.email == body.email, User.active, User.approved))
    if user:
        send_link(db, user)
        db.commit()


@router.post("/password/reset", status_code=204)
def reset(body: sc.ResetIn, db: Session = Depends(get_db)):
    user, mailed = user_from_reset_token(db, body.token)
    if user is None:
        raise HTTPException(400, "This link has expired or was already used. Ask for a new one.")
    set_password(user, body.new)
    user.end_sessions()
    if mailed:
        user.email_verified_at = user.email_verified_at or utcnow()
    audit.record(db, user, "chose a new password through a link")
    db.commit()


# ---------- Two-step sign-in ----------


def _confirm_password(user: User, password: str) -> None:
    login_limiter.check(user.email)
    if not verify_password(password, user.password_hash):
        login_limiter.fail(user.email)
        raise HTTPException(400, "Your password is not right")


@router.post("/me/two-step/start")
def start_two_step(body: sc.ConfirmIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.totp_enabled:
        raise HTTPException(409, "Two-step sign-in is already on")
    _confirm_password(user, body.password)
    secret, uri = new_totp(user)
    db.commit()
    return {"secret": secret, "uri": uri}


@router.post("/me/two-step/enable")
def enable_two_step(body: sc.CodeIn, request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.totp_enabled:
        raise HTTPException(409, "Two-step sign-in is already on")
    login_limiter.check(user.email)
    if not check_totp(user, body.code.replace(" ", "")):
        login_limiter.fail(user.email)
        raise HTTPException(400, "That code is not right. Check that your phone's clock is set automatically.")
    user.totp_enabled = True
    codes = new_recovery_codes(user)
    user.end_sessions()
    _start_session(db, response, user, request.state.kind)
    return {"recovery_codes": codes}


@router.post("/me/two-step/disable", status_code=204)
def disable_two_step(body: sc.DisableTwoStepIn, request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _confirm_password(user, body.password)
    if user.totp_enabled and not check_second_step(user, body.code):
        login_limiter.fail(user.email)
        raise HTTPException(400, "That code is not right")
    clear_two_step(user)
    user.end_sessions()
    _start_session(db, response, user, request.state.kind)


# ---------- Messages ----------


@router.get("/me/notifications")
def my_notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    recent = db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.secret.is_(False)).order_by(Notification.id.desc()).limit(5))
    return {
        "available": notify.usable(db), "phone": user.phone, "level": user.notify_level, "email": user.notify_email, "sms": user.notify_sms, "whatsapp": user.notify_whatsapp,
        "recent": [{"id": n.id, "channel": n.channel, "subject": n.subject, "status": n.status, "error": n.error if user.role == "admin" else None, "created_at": n.created_at} for n in recent],
    }


@router.put("/me/notifications", status_code=204)
def set_notifications(body: sc.NotifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if (body.sms or body.whatsapp) and not body.phone:
        raise HTTPException(422, "Add your phone number to get SMS or WhatsApp messages")
    user.phone, user.notify_level, user.notify_email, user.notify_sms, user.notify_whatsapp = body.phone, body.level, body.email, body.sms, body.whatsapp
    db.commit()


@router.post("/me/notifications/test", status_code=204)
def test_notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    devices = db.scalar(select(PushDevice.id).where(PushDevice.user_id == user.id).limit(1))
    chosen = [c for c, ok in notify.usable(db).items() if ok and notify.wants(user, c) and (c != "push" or devices)]
    if not chosen:
        raise HTTPException(409, "Choose at least one way to be told, and save, first")
    test_key = f"test:{user.id}"
    reset_limiter.check(test_key)
    reset_limiter.fail(test_key)
    for channel in chosen:
        notify.queue(db, user, channel, "Motorpool test message", "This is a test from Motorpool. Alerts will reach you here.")
    db.commit()


# ---------- Notifications on this device ----------

MAX_DEVICES = 10


@router.get("/me/push")
def push_key(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"key": push.public_key(), "devices": db.scalar(select(func.count()).select_from(PushDevice).where(PushDevice.user_id == user.id))}


@router.post("/me/push", status_code=204)
def add_push(body: sc.PushIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not push.allowed(body.endpoint):
        raise HTTPException(422, "This browser uses a notification service that is not supported")
    key = push.endpoint_hash(body.endpoint)
    device = db.scalar(select(PushDevice).where(PushDevice.endpoint_hash == key))
    if device is None:
        if db.scalar(select(func.count()).select_from(PushDevice).where(PushDevice.user_id == user.id)) >= MAX_DEVICES:
            raise HTTPException(409, f"Notifications are already on for {MAX_DEVICES} devices. Switch one off first.")
        device = PushDevice(endpoint=body.endpoint, endpoint_hash=key)
        db.add(device)
    # On a shared computer, the person who switched it on last gets the notifications.
    device.user_id, device.p256dh, device.auth = user.id, body.keys.p256dh, body.keys.auth
    db.commit()


@router.post("/me/push/remove", status_code=204)
def remove_push(body: sc.PushOut, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(PushDevice).where(PushDevice.user_id == user.id, PushDevice.endpoint_hash == push.endpoint_hash(body.endpoint)))
    db.commit()
