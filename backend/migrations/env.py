from alembic import context

from app import models  # noqa: F401  registers the tables
from app.db import Base, engine

config = context.config


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


given = config.attributes.get("connection")
if given is not None:
    run(given)
else:
    with engine.connect() as conn:
        run(conn)
        conn.commit()
