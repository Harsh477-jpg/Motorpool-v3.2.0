"""Version 2.3: corrections, alert limits for each vehicle, and working hours

Destinations came with version 2.2, which was set aside. Its step stays in the chain so that a database
which has run it can still be updated, and what it added is removed here.
"""

import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in ('dest_name', 'dest_lat', 'dest_lng', 'dest_set_at'):
        op.drop_column('vehicles', column)

    op.create_table('working_hours',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('days', sa.JSON(), nullable=False),
    sa.Column('start', sa.Time(), nullable=False),
    sa.Column('end', sa.Time(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    mysql_charset='utf8mb4',
    mysql_engine='InnoDB'
    )

    # Existing vehicles get the limits that used to be the same for all.
    for name, type_, value in (
        ('tyre_min_psi', sa.Double(), '26'), ('energy_min_pct', sa.Double(), '15'), ('battery_min_v', sa.Double(), '11.8'), ('coolant_max_c', sa.Double(), '112'),
        ('any_hours', sa.Boolean(), '0'), ('service_base_km', sa.Double(), '0'),
    ):
        op.add_column('vehicles', sa.Column(name, type_, nullable=False, server_default=sa.text(value)))
        op.alter_column('vehicles', name, existing_type=type_, existing_nullable=False, server_default=None)

    op.add_column('vehicle_state', sa.Column('tracker_odometer_km', sa.Double(), nullable=True))
    # Empty means "work it out at the next reading". Until then it is zero, as before.
    op.add_column('vehicle_state', sa.Column('odometer_offset_km', sa.Double(), nullable=True))
    op.execute("update vehicle_state set odometer_offset_km = 0")

    # Where the service counter started was not kept. If no service set it, it still holds its first value. Otherwise
    # the first service is the best guess, but never beyond what the vehicle has driven, so that deleting a
    # mistyped service brings the counter back.
    op.execute("""
        update vehicles v join vehicle_state s on s.vehicle_id = v.id
        left join (select vehicle_id, min(odometer_km) first, max(odometer_km) latest from maintenance where type = 'service' group by vehicle_id) m on m.vehicle_id = v.id
        set v.service_base_km = if(m.latest = v.last_service_km, least(m.first, s.odometer_km), v.last_service_km)
    """)


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead")
