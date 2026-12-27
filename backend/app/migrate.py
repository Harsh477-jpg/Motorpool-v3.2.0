"""Brings the database up to date. Runs each time the API starts, and by hand with: python -m app.migrate"""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from .db import engine

log = logging.getLogger("motorpool")
FIRST = "0001"


def alembic_config(connection=None) -> Config:
    config = Config(str(Path(__file__).parent.parent / "alembic.ini"))
    config.attributes["connection"] = connection
    return config


def migrate() -> None:
    with engine.connect() as conn:
        # One at a time, in case two copies start together.
        if conn.scalar(text("select get_lock('motorpool_migrate', 60)")) != 1:
            raise RuntimeError("Another process is still updating the database")
        try:
            tables = inspect(conn).get_table_names()
            config = alembic_config(conn)
            if "users" in tables and "alembic_version" not in tables:
                log.info("Found a version 1 database, updating it")
                command.stamp(config, FIRST)
            command.upgrade(config, "head")
            conn.commit()
        finally:
            conn.execute(text("select release_lock('motorpool_migrate')"))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    migrate()
