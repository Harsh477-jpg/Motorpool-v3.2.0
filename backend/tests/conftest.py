import itertools
import os

TEST_DB = os.environ.get("TEST_DATABASE_URL", "mysql+pymysql://motorpool:motorpool@127.0.0.1:3306/motorpool_test?charset=utf8mb4")
if "test" not in TEST_DB.rsplit("/", 1)[-1]:
    raise SystemExit("The tests wipe their database, so its name must contain 'test'")
os.environ.update(DATABASE_URL=TEST_DB, DEMO_DATA="false", ADMIN_EMAIL="admin@test.example", ADMIN_PASSWORD="Blue-Kettle-4417", SECRET_KEY="test-secret-that-is-long-enough", BACKGROUND_TASKS="false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from sqlalchemy import text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.migrate import migrate  # noqa: E402
from app.security import address_limiter, login_limiter, reset_limiter, signup_limiter  # noqa: E402


def drop_everything():
    with engine.begin() as db:
        db.execute(text("set foreign_key_checks = 0"))
        for (name,) in db.execute(text("select table_name from information_schema.tables where table_schema = database()")).all():
            db.execute(text(f"drop table `{name}`"))
        db.execute(text("set foreign_key_checks = 1"))


@pytest.fixture(scope="session")
def tables():
    drop_everything()
    migrate()


@pytest.fixture
def settings(monkeypatch):
    """Lets a test change settings, and puts them back afterwards."""
    current = get_settings()
    return lambda **values: [monkeypatch.setattr(current, k, v) for k, v in values.items()]


@pytest.fixture
def client(tables):
    with engine.begin() as db:
        for table in reversed(Base.metadata.sorted_tables):
            db.execute(table.delete())
    for limiter in (login_limiter, reset_limiter, address_limiter, signup_limiter):
        limiter.failures.clear()
    with TestClient(app) as c:  # start-up recreates the administrator
        assert c.post("/api/login", json={"email": "admin@test.example", "password": "Blue-Kettle-4417"}).status_code == 200
        with engine.begin() as db:  # most tests are about features beyond the launch version
            db.execute(text("insert into fleet_settings (id, all_features) values (1, 1)"))
        yield c


@pytest.fixture
def launch(client):
    """The version that a real fleet starts with."""
    with engine.begin() as db:
        db.execute(text("delete from fleet_settings"))
    return client


@pytest.fixture
def other():
    """A second browser, not signed in."""
    return TestClient(app)


def photo() -> bytes:
    """A different picture each time, as far as the app can tell."""
    return b"\x89PNG\r\n\x1a\n" + os.urandom(16)


def vin() -> str:
    return "MA1" + os.urandom(7).hex().upper()


def approve(client, kind, id_):
    """What an administrator does: adds a photo of the paper, looks, and approves."""
    assert client.post(f"/api/{kind}/{id_}/proofs", content=photo()).status_code == 201
    seen = next(r for r in client.get("/api/approvals").json()["records"] if (r["kind"], r["id"]) == (kind, id_))
    assert client.post(f"/api/approvals/{kind}/{id_}", json={"seen": seen["seen"]}).status_code == 204, seen["missing"]
    return id_


_licences = itertools.count(1)


def new_driver(client, name="Asha", **more):
    """An approved driver."""
    body = {"name": name, "phone": "98765 43210", "license_no": f"KA01 2020 {next(_licences):07d}", "license_expiry": "2040-01-01"} | more
    return approve(client, "driver", client.post("/api/drivers", json=body).json()["id"])


CAR = {"name": "Car", "plate": "ka 01 aa 1", "make": "Test", "model": "One", "year": 2024, "fuel_type": "petrol", "speed_limit_kmh": 80, "odometer_km": 1000}


class Tracker:
    """Drives one vehicle through the tracker API with a controllable clock."""

    def __init__(self, client, **overrides):
        self.client = client
        self.vehicle = client.post("/api/vehicles", json=(body := CAR | {"vin": vin()} | overrides)).json()
        self.body = {k: v for k, v in body.items() if k != "odometer_km"}  # for changing one thing
        self.id = approve(client, "vehicle", self.vehicle["id"])
        d = client.get(f"/api/vehicles/{self.id}/device").json()
        self.headers = {"X-Device-Id": d["device_id"], "X-Device-Key": d["device_key"]}

    def send(self, ts=None, **fields):
        body = {"lat": 12.95, "lng": 77.6, "speed_kmh": 0, "ignition": True} | fields
        if ts:
            body["ts"] = ts.isoformat()
        return self.client.post("/api/device/telemetry", json=body, headers=self.headers)

    def accept_notice(self):
        """What the driver does before the first trip by phone."""
        version = self.client.get("/api/device", headers=self.headers).json()["notice"]["version"]
        return self.client.post("/api/device/notice", json={"version": version}, headers=self.headers)

    def finish(self, command_id, ok=True):
        return self.client.post(f"/api/device/commands/{command_id}/result", json={"ok": ok, "detail": "done"}, headers=self.headers)


@pytest.fixture
def tracker(client):
    return Tracker(client)
