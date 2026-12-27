"""Version 1 tables"""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = (Path(__file__).parent.parent / "version_1.sql").read_text(encoding="utf-8")
    for statement in sql.split(";"):
        body = "\n".join(line for line in statement.splitlines() if not line.startswith("--")).strip()
        if body:
            op.execute(body)


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead")
