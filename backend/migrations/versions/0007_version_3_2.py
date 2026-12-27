"""Version 3.2: the launch version, a session on a phone beside the one on a computer, and the notice for drivers"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('session_until', mysql.DATETIME(fsp=3), nullable=True))
    op.add_column('users', sa.Column('phone_session_id', sa.String(length=64), nullable=True))
    op.add_column('users', sa.Column('phone_session_until', mysql.DATETIME(fsp=3), nullable=True))
    # No row yet: a real fleet starts with the launch version, and the demo shows everything.
    op.create_table('fleet_settings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('all_features', sa.Boolean(), nullable=False),
    sa.Column('notice', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )
    op.create_table('notices_accepted',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('vehicle_id', sa.Integer(), nullable=True),
    sa.Column('driver_id', sa.Integer(), nullable=True),
    sa.Column('vehicle_name', sa.String(length=80), nullable=False),
    sa.Column('driver_name', sa.String(length=100), nullable=True),
    sa.Column('version', sa.String(length=16), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('accepted_at', mysql.DATETIME(fsp=3), nullable=False),
    sa.ForeignKeyConstraint(['vehicle_id'], ['vehicles.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['driver_id'], ['drivers.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )
    op.create_index('ix_notices_driver', 'notices_accepted', ['driver_id', 'version'])
    op.create_index('ix_notices_vehicle', 'notices_accepted', ['vehicle_id', 'version'])


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead")
