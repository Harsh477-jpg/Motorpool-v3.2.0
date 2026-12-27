"""Updating a version 1 database, and keeping the migrations in step with the models."""

from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text

from app.db import Base, engine
from app.migrate import migrate
from tests.conftest import drop_everything


@pytest.fixture
def version_1():
    drop_everything()
    with engine.begin() as db:
        for statement in (Path(__file__).parent.parent / "migrations" / "version_1.sql").read_text().split(";"):
            sql = "\n".join(x for x in statement.splitlines() if not x.startswith("--")).strip()
            if sql:
                db.execute(text(sql))
        db.execute(text("insert into users (name, email, password_hash, role, active, created_at) values ('A', 'a@b.c', 'x', 'admin', 1, now())"))
        db.execute(text("""insert into vehicles (name, plate, make, model, year, fuel_type, status, speed_limit_kmh, service_interval_km, last_service_km, device_id, key_version, simulated, created_at)
                           values ('Van', 'P1', 'M', 'M', 2020, 'diesel', 'active', 80, 10000, 0, 'D1', 1, 0, now())"""))
        db.execute(text("insert into alerts (vehicle_id, type, severity, message, created_at) values (1, 'speeding', 'warning', 'x', now())"))


def test_version_1_data_survives(version_1):
    migrate()
    migrate()  # and running it again does nothing
    with engine.connect() as db:
        assert db.execute(text("select name, notify_level, totp_enabled, cast(recovery_codes as char), notify_email from users")).one() == ("A", "critical", 0, "[]", 0)
        assert db.execute(text("select name, branch_id, tracker_uid from vehicles")).one() == ("Van", None, None)
        assert db.scalar(text("select notified from alerts")) == 1  # old alerts are not sent out as messages
        assert compare_metadata(MigrationContext.configure(db, opts={"compare_type": True}), Base.metadata) == []


def test_corrections_find_where_the_service_counter_began(version_1):
    with engine.begin() as db:
        db.execute(text("""insert into vehicles (id, name, plate, make, model, year, fuel_type, status, speed_limit_kmh, service_interval_km, last_service_km, device_id, key_version, simulated, created_at)
                           values (2, 'Typo', 'P2', 'M', 'M', 2020, 'diesel', 'active', 80, 10000, 50000, 'D2', 1, 0, now()), (3, 'Late entry', 'P3', 'M', 'M', 2020, 'diesel', 'active', 80, 10000, 8000, 'D3', 1, 0, now())"""))
        db.execute(text("insert into vehicle_state (vehicle_id, speed_kmh, heading, ignition, odometer_km) values (1, 0, 0, 0, 500), (2, 0, 0, 0, 1000), (3, 0, 0, 0, 9000)"))
        db.execute(text("insert into maintenance (vehicle_id, type, description, service_date, odometer_km) values (2, 'service', 'x', '2026-01-01', 50000), (3, 'service', 'x', '2026-01-01', 5000)"))
    migrate()
    with engine.connect() as db:
        assert db.execute(text("select service_base_km, last_service_km, tyre_min_psi, any_hours from vehicles order by id")).all() == [(0, 0, 26, 0), (1000, 50000, 26, 0), (8000, 8000, 26, 0)]
        assert db.execute(text("select distinct odometer_offset_km, tracker_odometer_km from vehicle_state")).one() == (0, None)


def test_older_records_wait_for_approval_and_plates_get_one_spelling(version_1):
    with engine.begin() as db:
        db.execute(text("""insert into vehicles (id, name, plate, make, model, year, fuel_type, status, speed_limit_kmh, service_interval_km, last_service_km, device_id, key_version, simulated, created_at)
                           values (2, 'A', 'KA01AB1234', 'M', 'M', 2020, 'diesel', 'active', 80, 10000, 0, 'D2', 1, 0, now()), (3, 'B', 'KA-01-AB-1234', 'M', 'M', 2020, 'diesel', 'active', 80, 10000, 0, 'D3', 1, 0, now()),
                                  (4, 'Demo', 'KA 01 DM 1001', 'M', 'M', 2020, 'diesel', 'active', 80, 10000, 0, 'D4', 1, 1, now())"""))
    migrate()
    with engine.connect() as db:
        assert db.execute(text("select plate, approved_at is not null from vehicles order by id")).all() == [("P1", 0), ("KA 01 AB 1234", 0), ("KA-01-AB-1234", 0), ("KA 01 DM 1001", 1)]
        assert db.execute(text("select approved, session_id from users")).one() == (1, None)  # people keep their access
