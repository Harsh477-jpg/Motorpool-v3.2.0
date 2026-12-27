"""Version 3: one session for each person, sign-up, approvals with proof, and doubtful positions"""

import re

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('approved', sa.Boolean(), nullable=False, server_default=sa.text('1')))
    op.add_column('users', sa.Column('email_code_tries', sa.Integer(), nullable=False, server_default=sa.text('0')))
    op.alter_column('users', 'approved', existing_type=sa.Boolean(), existing_nullable=False, server_default=None)
    op.alter_column('users', 'email_code_tries', existing_type=sa.Integer(), existing_nullable=False, server_default=None)
    op.add_column('users', sa.Column('email_verified_at', mysql.DATETIME(fsp=3), nullable=True))
    op.add_column('users', sa.Column('email_code', sa.String(length=64), nullable=True))
    op.add_column('users', sa.Column('email_code_until', mysql.DATETIME(fsp=3), nullable=True))
    op.add_column('users', sa.Column('session_id', sa.String(length=64), nullable=True))

    for table in ('vehicles', 'drivers', 'fuel_bills'):
        op.add_column(table, sa.Column('created_by_id', sa.Integer(), nullable=True))
        op.add_column(table, sa.Column('approved_at', mysql.DATETIME(fsp=3), nullable=True))
        op.add_column(table, sa.Column('approved_by_id', sa.Integer(), nullable=True))
        op.create_foreign_key(None, table, 'users', ['created_by_id'], ['id'], ondelete='SET NULL')
        op.create_foreign_key(None, table, 'users', ['approved_by_id'], ['id'], ondelete='SET NULL')
    op.add_column('vehicles', sa.Column('tank_capacity', sa.Double(), nullable=True))
    # The sample fleet needs nobody's approval. Everything else does, once.
    op.execute("update vehicles set approved_at = utc_timestamp(3) where simulated")
    op.execute("update drivers set approved_at = utc_timestamp(3) where license_no like 'KA-DEMO-%%'")
    op.execute("update fuel_bills f join vehicles v on v.id = f.vehicle_id set f.approved_at = utc_timestamp(3) where v.simulated")

    for column in ('doubt_lat', 'doubt_lng'):
        op.add_column('vehicle_state', sa.Column(column, sa.Double(), nullable=True))
    op.add_column('vehicle_state', sa.Column('doubt_count', sa.Integer(), nullable=False, server_default=sa.text('0')))
    op.alter_column('vehicle_state', 'doubt_count', existing_type=sa.Integer(), existing_nullable=False, server_default=None)

    op.create_table('proofs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('vehicle_id', sa.Integer(), nullable=True),
    sa.Column('driver_id', sa.Integer(), nullable=True),
    sa.Column('fuel_bill_id', sa.Integer(), nullable=True),
    sa.Column('mime', sa.String(length=40), nullable=False),
    sa.Column('size', sa.Integer(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('data', mysql.MEDIUMBLOB(), nullable=False),
    sa.Column('uploaded_at', mysql.DATETIME(fsp=3), nullable=False),
    sa.Column('uploaded_by_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['vehicle_id'], ['vehicles.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['driver_id'], ['drivers.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['fuel_bill_id'], ['fuel_bills.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['uploaded_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('sha256'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )
    _one_way_to_write_a_plate()


def _one_way_to_write_a_plate() -> None:
    """KA01AB1234 and KA 01 AB 1234 are one vehicle. Leaves alone what does not look like an Indian plate, or would clash."""
    db = op.get_bind()
    rows = db.execute(sa.text("select id, plate from vehicles order by id")).all()
    taken = {p for _, p in rows}
    for id_, plate in rows:
        m = re.fullmatch(r"([A-Z]{2})(\d{1,2})([A-Z]{0,3})(\d{1,4})", re.sub(r"[^A-Z0-9]", "", plate.upper()))
        if m is None:
            continue
        new = " ".join(x for x in (m[1], m[2].lstrip("0") if m[1] == "DL" else m[2].zfill(2), m[3], m[4].zfill(4)) if x)
        if new != plate and new not in taken:
            taken.add(new)
            db.execute(sa.text("update vehicles set plate = :p where id = :i"), {"p": new, "i": id_})


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead")
