"""Version 2.2: destinations"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('vehicles', sa.Column('dest_name', sa.String(length=120), nullable=True))
    op.add_column('vehicles', sa.Column('dest_lat', sa.Double(), nullable=True))
    op.add_column('vehicles', sa.Column('dest_lng', sa.Double(), nullable=True))
    op.add_column('vehicles', sa.Column('dest_set_at', mysql.DATETIME(fsp=3), nullable=True))


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead")
