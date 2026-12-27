"""Notifications straight to phones and computers, through the browser's own push service. Free, and needs no account.

The signing key comes from SECRET_KEY, so there is nothing to set up. Changing SECRET_KEY means each device has to
switch notifications on again.
"""

import base64
import hashlib
import json
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush

from .config import get_settings
from .models import PushDevice

# Chrome and Android, Firefox, Edge, and Safari. Anything else could make this server call an address of someone's choosing.
HOSTS = ("fcm.googleapis.com", ".push.services.mozilla.com", ".notify.windows.com", ".push.apple.com")
CURVE_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
KEEP_SECONDS = 4 * 3600  # how long the push service holds a message for a phone that is off


def allowed(endpoint: str) -> bool:
    try:
        url = urlsplit(endpoint)
        plain = url.port in (None, 443) and url.username is None
    except ValueError:
        return False
    host = url.hostname or ""
    return url.scheme == "https" and plain and any(host.endswith(h) if h[0] == "." else host == h for h in HOSTS)


def _private_key() -> ec.EllipticCurvePrivateKey:
    seed = hashlib.sha512(b"push:" + get_settings().secret_key.encode()).digest()
    return ec.derive_private_key(int.from_bytes(seed) % (CURVE_ORDER - 1) + 1, ec.SECP256R1())


def public_key() -> str:
    raw = _private_key().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def endpoint_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


def send(device: PushDevice, message: dict) -> int:
    """Returns the push service's status code. The message is encrypted, so only that browser can read it."""
    s = get_settings()
    contact = s.public_url if s.public_url.startswith("https://") else f"mailto:{s.admin_email}"
    try:
        reply = webpush(
            {"endpoint": device.endpoint, "keys": {"p256dh": device.p256dh, "auth": device.auth}}, json.dumps(message),
            vapid_private_key=Vapid02(_private_key()), vapid_claims={"sub": contact}, ttl=KEEP_SECONDS, timeout=20, headers={"Urgency": "high"},
        )
        return reply.status_code
    except WebPushException as e:
        if e.response is None:
            raise requests.ConnectionError(str(e)) from e
        return e.response.status_code
