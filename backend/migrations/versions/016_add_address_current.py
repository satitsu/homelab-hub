"""add device_addresses.current (false = an address the device no longer uses)

Revision ID: 016_add_address_current
Revises: 015_add_access_points
Create Date: 2026-12-24

"""
from alembic import op
import sqlalchemy as sa


revision = "016_add_address_current"
down_revision = "015_add_access_points"
branch_labels = None
depends_on = None


def upgrade():
    # The app may already have created it (create_all on a fresh database).
    # All start as current: the next discovery run sorts them out from their last_seen.
    if "current" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("device_addresses")}:
        op.add_column("device_addresses", sa.Column("current", sa.Boolean, nullable=False, server_default=sa.true()))


def downgrade():
    with op.batch_alter_table("device_addresses") as batch:
        batch.drop_column("current")
