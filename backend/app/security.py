import base64
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict
from datetime import timedelta

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, utcnow
from .models import User, Vehicle

COOKIE = "motorpool_session"
_hasher = PasswordHasher()
_dummy_hash = _hasher.hash("no such user")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    """Runs a hash even for unknown users so response time does not reveal which emails exist."""
    try:
        return _hasher.verify(hashed or _dummy_hash, password) and hashed is not None
    except InvalidHashError:  # invited, but no password yet. Take as long as for anyone else.
        return verify_password(password, None)
    except VerificationError:
        return False


def no_password() -> str:
    """Matches no password. Random, because links to set the first one are tied to it."""
    return "!" + secrets.token_hex(32)


def _derived_key(purpose: bytes) -> bytes:
    return hashlib.sha256(purpose + b":" + get_settings().secret_key.encode()).digest()


def _signing_key() -> bytes:
    return _derived_key(b"session")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# Each kind of device has its own session: the columns that hold its hash and its end.
SESSIONS = {"computer": ("session_id", "session_until"), "phone": ("phone_session_id", "phone_session_until")}


def device_kind(request: Request) -> str:
    """Goes by what the browser says about itself. Someone who lies about it still gets two sessions at most."""
    return "phone" if re.search(r"Mobi|Android|iPhone|iPad", request.headers.get("user-agent", "")) else "computer"


def new_session(user: User, kind: str) -> str:
    """Starts a session and returns its token. The one the person had until now on that kind of device ends."""
    session_id = secrets.token_urlsafe(32)
    exp = utcnow() + timedelta(hours=get_settings().session_hours)
    hashed, until = SESSIONS[kind]
    setattr(user, hashed, _digest(session_id))
    setattr(user, until, exp)
    # `pw` ties the session to the current password and two-step set-up, so changing either ends it as well.
    return jwt.encode({"sub": str(user.id), "exp": exp, "sid": session_id, "on": kind, "pw": _pw_tag(user)}, _signing_key(), "HS256")


def session_open(user: User, kind: str) -> bool:
    hashed, until = SESSIONS[kind]
    end = getattr(user, until)
    return getattr(user, hashed) is not None and (end is None or end > utcnow())


def end_session(user: User, kind: str) -> None:
    for column in SESSIONS[kind]:
        setattr(user, column, None)


def _pw_tag(user: User) -> str:
    two_step = (user.totp_secret or "") if user.totp_enabled else ""
    return hashlib.sha256((user.password_hash + two_step).encode()).hexdigest()[:16]


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    try:
        claims = jwt.decode(request.cookies.get(COOKIE, ""), _signing_key(), ["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Please sign in")
    user = db.get(User, int(claims["sub"]))
    kind = "phone" if claims.get("on") == "phone" else "computer"  # tokens from before version 3.2 do not say
    current = getattr(user, SESSIONS[kind][0]) if user else None
    if not user or not user.active or not user.approved or claims.get("pw") != _pw_tag(user) or not current:
        raise HTTPException(401, "Please sign in")
    if not hmac.compare_digest(current, _digest(str(claims.get("sid")))):
        raise HTTPException(401, f"You were signed out here because your account was signed in on another {kind}. If that was not you, sign in and change your password.")
    request.state.kind = kind
    db.info["actor"] = user  # for the activity log
    return user


RESET_MINUTES = 30
INVITE_MINUTES = 3 * 24 * 60


def create_reset_token(user: User, minutes: int = RESET_MINUTES, mailed: bool = False) -> str:
    """Works once: setting a new password changes `pw`, which makes the link useless. A mailed one also proves the address."""
    return jwt.encode({"sub": str(user.id), "exp": utcnow() + timedelta(minutes=minutes), "pw": _pw_tag(user), "mail": user.email if mailed else None}, _derived_key(b"reset"), "HS256")


def user_from_reset_token(db: Session, token: str) -> tuple[User | None, bool]:
    """The person, and whether the link reached them by email."""
    try:
        claims = jwt.decode(token, _derived_key(b"reset"), ["HS256"])
    except jwt.PyJWTError:
        return None, False
    user = db.scalar(select(User).where(User.id == int(claims["sub"])).with_for_update())
    if user is None or not user.active or claims.get("pw") != _pw_tag(user):
        return None, False
    return user, claims.get("mail") == user.email


# ---------- Codes sent by email ----------

CODE_MINUTES = 15
CODE_TRIES = 5


def new_email_code(user: User) -> str:
    code = f"{secrets.randbelow(1_000_000):06d}"
    user.email_code, user.email_code_until, user.email_code_tries = _email_digest(user, code), utcnow() + timedelta(minutes=CODE_MINUTES), 0
    return code


def _email_digest(user: User, code: str) -> str:
    return hmac.new(_derived_key(b"email"), f"{user.email}:{code}".encode(), hashlib.sha256).hexdigest()


def check_email_code(user: User, code: str) -> bool:
    if not user.email_code or user.email_code_until < utcnow() or user.email_code_tries >= CODE_TRIES:
        return False
    user.email_code_tries += 1
    if not hmac.compare_digest(user.email_code, _email_digest(user, code.replace(" ", ""))):
        return False
    user.email_code = user.email_code_until = None
    user.email_verified_at = utcnow()
    return True


# ---------- The first administrator ----------


def setup_code() -> str:
    """Printed in the server's log, so that only someone who runs the server can make the first administrator."""
    code = hmac.new(_derived_key(b"setup"), b"first administrator", hashlib.sha256).hexdigest()[:16].upper()
    return "-".join(code[i:i + 4] for i in range(0, 16, 4))


def check_setup_code(code: str) -> bool:
    tidy = lambda v: v.replace("-", "").replace(" ", "").upper().encode()  # noqa: E731
    return hmac.compare_digest(tidy(code), tidy(setup_code()))


def needs_first_admin(db: Session) -> bool:
    return db.scalar(select(User.id).where(User.role == "admin", User.active, User.approved, User.password_hash.not_like("!%")).limit(1)) is None


# ---------- Two-step sign-in ----------


def _box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_derived_key(b"totp")))


def new_totp(user: User) -> tuple[str, str]:
    """Stores a new secret, not yet switched on. Returns it with the address that QR codes carry."""
    secret = pyotp.random_base32()
    user.totp_secret, user.totp_enabled, user.totp_last_step = _box().encrypt(secret.encode()).decode(), False, 0
    return secret, pyotp.TOTP(secret).provisioning_uri(user.email, issuer_name="Motorpool")


def _clock() -> int:
    return int(time.time())


def check_totp(user: User, code: str) -> bool:
    """Accepts each code once, and allows a phone clock that is up to 30 seconds off."""
    if not user.totp_secret:
        return False
    try:
        totp = pyotp.TOTP(_box().decrypt(user.totp_secret.encode()).decode())
    except InvalidToken:  # SECRET_KEY was changed. `python -m app.manage` can switch two-step off.
        return False
    now = _clock() // 30
    for step in (now - 1, now, now + 1):
        if step > user.totp_last_step and hmac.compare_digest(totp.at(step * 30).encode(), code.encode()):
            user.totp_last_step = step
            return True
    return False


def _hash_recovery(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").strip().upper().encode()).hexdigest()


def new_recovery_codes(user: User) -> list[str]:
    codes = [f"{(c := secrets.token_hex(5).upper())[:5]}-{c[5:]}" for _ in range(8)]
    user.recovery_codes = [_hash_recovery(c) for c in codes]
    return codes


def check_second_step(user: User, code: str) -> bool:
    code = code.replace(" ", "")
    if len(code) == 6 and code.isascii() and code.isdigit():
        return check_totp(user, code)
    hashed = _hash_recovery(code)
    if hashed in (user.recovery_codes or []):
        user.recovery_codes = [c for c in user.recovery_codes if c != hashed]
        return True
    return False


def clear_two_step(user: User) -> None:
    user.totp_secret, user.totp_enabled, user.totp_last_step, user.recovery_codes = None, False, 0, []


def _two_step_first(user: User) -> None:
    if get_settings().require_admin_two_step and user.role == "admin" and not user.totp_enabled:
        raise HTTPException(403, "Administrators must switch on two-step sign-in first, under Settings")


def manager(user: User = Depends(current_user)) -> User:
    if user.role not in ("admin", "manager"):
        raise HTTPException(403, "Your account is read-only")
    _two_step_first(user)
    return user


def admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Only an administrator can do this")
    _two_step_first(user)
    return user


def device_key(vehicle: Vehicle) -> str:
    """Derived rather than stored, so a database leak does not expose tracker keys."""
    msg = f"device:{vehicle.device_id}:{vehicle.key_version}".encode()
    return hmac.new(get_settings().secret_key.encode(), msg, hashlib.sha256).hexdigest()


def current_device(x_device_id: str = Header(), x_device_key: str = Header(), db: Session = Depends(get_db)) -> Vehicle:
    vehicle = db.scalar(select(Vehicle).where(Vehicle.device_id == x_device_id))
    if not vehicle or not hmac.compare_digest(device_key(vehicle).encode(), x_device_key.encode()):
        raise HTTPException(401, "Unknown device or wrong key")
    if vehicle.status == "retired":
        raise HTTPException(403, "This vehicle is retired. Ask your fleet manager.")
    if not vehicle.approved:
        raise HTTPException(403, "This vehicle has not been approved yet. Ask your fleet manager.")
    return vehicle


class LoginLimiter:
    """By default, at most 10 failed sign-ins per email in 5 minutes. In memory, so it is per API process."""

    def __init__(self, limit: int = 10, window: int = 300):
        self.limit, self.window = limit, window
        self.failures: dict[str, list[float]] = defaultdict(list)

    def check(self, email: str) -> None:
        now = time.monotonic()
        recent = [t for t in self.failures.get(email, []) if now - t < self.window]
        if recent:
            self.failures[email] = recent
        else:
            self.failures.pop(email, None)
        if len(recent) >= self.limit:
            raise HTTPException(429, "Too many attempts. Try again in a few minutes.")

    def fail(self, email: str) -> None:
        if len(self.failures) > 10_000:
            self.failures.clear()
        self.failures[email].append(time.monotonic())


login_limiter = LoginLimiter()
reset_limiter = LoginLimiter(limit=3, window=900)
# Many people can share an office address, so these are wide. They stop one machine from trying many accounts.
address_limiter = LoginLimiter(limit=50, window=900)
signup_limiter = LoginLimiter(limit=10, window=3600)


def visitor(request: Request) -> str:
    """The address someone comes from. Only the entries that our own proxies added can be trusted."""
    chain = [x.strip() for x in request.headers.get("x-forwarded-for", "").split(",") if x.strip()]
    hops = get_settings().proxy_hops
    if hops and len(chain) >= hops:
        return chain[-hops]
    return request.client.host if request.client else ""
