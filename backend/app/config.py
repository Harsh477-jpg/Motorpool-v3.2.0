import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_SECRET = "dev-only-secret-change-me-before-real-use"  # public, so only the demo runs on it
DEMO_PASSWORD = "motorpool-demo"


class Settings(BaseSettings):
    # Both locations work: backend/.env, or the project root when started from backend/.
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "mysql+pymysql://motorpool:motorpool@127.0.0.1:3306/motorpool?charset=utf8mb4"
    # Left empty, a key is made at the first start and kept in this file.
    secret_key: str = ""
    secret_file: str = ".secret_key"
    cookie_secure: bool = False
    session_hours: int = 12

    # Left empty, the first administrator is made on the website, with a set-up code from the server's log.
    admin_email: str = ""
    admin_password: str = ""

    # For trying things out: sample vehicles, drivers and two weeks of trips, and a password everyone knows. Never for real use.
    demo_data: bool = False

    # Who may ask for an account. With domains here, such as "example.com, example.in", only people with such an address.
    allow_signup: bool = True
    allowed_email_domains: str = ""
    require_admin_two_step: bool = False  # administrators can only look until they switch it on
    proxy_hops: int = 1  # how many of our own proxies stand in front, to know a visitor's real address

    fleet_timezone: str = "Asia/Kolkata"
    position_retention_days: int = 90
    online_within_seconds: int = 120
    offline_alert_minutes: int = 15
    command_timeout_seconds: int = 120

    # Trackers on the road may stay quiet for a while when parked. This applies to vehicles linked through Traccar.
    parked_online_minutes: int = 70

    # Where people open the site. Links in messages use it, so password reset needs it.
    public_url: str = ""
    # True on a live server. Refuses to start with the demo password or key.
    production: bool = False
    background_tasks: bool = True  # off in the tests, which run these steps themselves

    # Email
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"

    # SMS and WhatsApp through Twilio...
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_sms_from: str = ""
    twilio_whatsapp_from: str = ""
    twilio_whatsapp_template: str = ""  # Content SID of an approved template with one variable, {{1}}
    # ...or through any other provider, by a small service that accepts {"channel", "to", "text"}.
    message_webhook_url: str = ""
    message_webhook_key: str = ""
    message_webhook_channels: str = "sms,whatsapp"
    notify_cooldown_minutes: int = 30

    # Real trackers. Traccar sends readings here with this key, and takes commands with its own token.
    gateway_key: str = ""
    traccar_url: str = ""
    traccar_token: str = ""

    # The backup container touches this file after each good backup, so the set-up page can tell how old the newest is.
    backup_marker: str = ""
    offsite_marker: str = ""  # the same, for the encrypted copies in a second place

    # Used by the simulator only.
    api_url: str = "http://127.0.0.1:8000"
    sim_interval_seconds: float = 3.0

    @model_validator(mode="after")
    def _safe_for_production(self):
        if self.demo_data:
            self.secret_key = self.secret_key or INSECURE_SECRET
            self.admin_email, self.admin_password = self.admin_email or "admin@example.com", self.admin_password or DEMO_PASSWORD
        else:
            if self.secret_key in ("", INSECURE_SECRET):
                self.secret_key = _own_key(Path(self.secret_file))
            if self.admin_password == DEMO_PASSWORD:
                self.admin_password = ""
        if self.production:
            wrong = []
            if len(self.secret_key) < 32:
                wrong.append("SECRET_KEY must have at least 32 characters")
            if self.demo_data:
                wrong.append("DEMO_DATA must be false")
            if not self.cookie_secure or not self.public_url.startswith("https://"):
                wrong.append("COOKIE_SECURE must be true and PUBLIC_URL must start with https://")
            if wrong:
                raise ValueError(". ".join(wrong))
        return self

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.fleet_timezone)


def _own_key(file: Path) -> str:
    try:
        with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    key = file.read_text().strip()
    if len(key) < 32:
        raise ValueError(f"{file} should hold a key of at least 32 characters. Restore it from a backup")
    return key


@lru_cache
def get_settings() -> Settings:
    return Settings()
