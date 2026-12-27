"""Version 2: branches, two-step sign-in, messages, documents, fuel bills and Traccar trackers"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('branches',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )
    op.create_table('unlinked_trackers',
    sa.Column('uid', sa.String(length=40), nullable=False),
    sa.Column('protocol', sa.String(length=30), nullable=True),
    sa.Column('last_seen', mysql.DATETIME(fsp=3), nullable=False),
    sa.Column('lat', sa.Double(), nullable=False),
    sa.Column('lng', sa.Double(), nullable=False),
    sa.PrimaryKeyConstraint('uid'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )
    op.create_table('documents',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('vehicle_id', sa.Integer(), nullable=False),
    sa.Column('type', sa.String(length=20), nullable=False),
    sa.Column('number', sa.String(length=60), nullable=True),
    sa.Column('expires_on', sa.Date(), nullable=False),
    sa.Column('notes', sa.String(length=255), nullable=True),
    sa.ForeignKeyConstraint(['vehicle_id'], ['vehicles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_documents_expires_on'), 'documents', ['expires_on'], unique=False)
    op.create_table('fuel_bills',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('vehicle_id', sa.Integer(), nullable=False),
    sa.Column('filled_on', sa.Date(), nullable=False),
    sa.Column('quantity', sa.Double(), nullable=False),
    sa.Column('amount', sa.Double(), nullable=False),
    sa.Column('odometer_km', sa.Double(), nullable=False),
    sa.Column('full_tank', sa.Boolean(), nullable=False),
    sa.Column('station', sa.String(length=100), nullable=True),
    sa.Column('bill_no', sa.String(length=60), nullable=True),
    sa.ForeignKeyConstraint(['vehicle_id'], ['vehicles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )
    op.create_index('ix_fuel_date', 'fuel_bills', ['filled_on'], unique=False)
    op.create_index('ix_fuel_vehicle_odometer', 'fuel_bills', ['vehicle_id', 'odometer_km'], unique=False)
    op.create_table('notifications',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('alert_id', sa.Integer(), nullable=True),
    sa.Column('channel', sa.String(length=10), nullable=False),
    sa.Column('recipient', sa.String(length=190), nullable=False),
    sa.Column('subject', sa.String(length=200), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('secret', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('next_attempt_at', mysql.DATETIME(fsp=3), nullable=False),
    sa.Column('error', sa.String(length=255), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=3), nullable=False),
    sa.Column('sent_at', mysql.DATETIME(fsp=3), nullable=True),
    sa.ForeignKeyConstraint(['alert_id'], ['alerts.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )
    op.create_index('ix_notifications_due', 'notifications', ['status', 'next_attempt_at'], unique=False)
    op.add_column('alerts', sa.Column('driver_id', sa.Integer(), nullable=True))
    op.add_column('alerts', sa.Column('notified', sa.Boolean(), nullable=False))
    op.alter_column('alerts', 'vehicle_id',
               existing_type=mysql.INTEGER(),
               nullable=True)
    op.create_index('ix_alerts_notified', 'alerts', ['notified'], unique=False)
    op.create_foreign_key(None, 'alerts', 'drivers', ['driver_id'], ['id'], ondelete='CASCADE')
    op.add_column('drivers', sa.Column('branch_id', sa.Integer(), nullable=True))
    op.create_foreign_key(None, 'drivers', 'branches', ['branch_id'], ['id'], ondelete='RESTRICT')
    op.add_column('users', sa.Column('branch_id', sa.Integer(), nullable=True))
    op.add_column('users', sa.Column('totp_secret', sa.String(length=255), nullable=True))
    op.add_column('users', sa.Column('totp_enabled', sa.Boolean(), nullable=False))
    op.add_column('users', sa.Column('totp_last_step', sa.BigInteger(), nullable=False))
    op.add_column('users', sa.Column('recovery_codes', sa.JSON(), nullable=False))
    op.add_column('users', sa.Column('phone', sa.String(length=20), nullable=True))
    op.add_column('users', sa.Column('notify_level', sa.String(length=10), nullable=False))
    op.add_column('users', sa.Column('notify_email', sa.Boolean(), nullable=False))
    op.add_column('users', sa.Column('notify_sms', sa.Boolean(), nullable=False))
    op.add_column('users', sa.Column('notify_whatsapp', sa.Boolean(), nullable=False))
    op.create_foreign_key(None, 'users', 'branches', ['branch_id'], ['id'], ondelete='RESTRICT')
    op.add_column('vehicles', sa.Column('branch_id', sa.Integer(), nullable=True))
    op.add_column('vehicles', sa.Column('tracker_uid', sa.String(length=40), nullable=True))
    op.create_unique_constraint(None, 'vehicles', ['tracker_uid'])
    op.create_foreign_key(None, 'vehicles', 'branches', ['branch_id'], ['id'], ondelete='RESTRICT')

    # Existing rows
    op.execute("UPDATE users SET recovery_codes = JSON_ARRAY(), notify_level = 'critical'")
    # Alerts from before the update must not all be sent out as messages.
    op.execute("UPDATE alerts SET notified = 1")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead")
