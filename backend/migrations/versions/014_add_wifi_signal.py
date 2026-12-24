"""add devices.wifi_signal (dBm of a Wi-Fi client, as its access point hears it)

Revision ID: 014_add_wifi_signal
Revises: 013_add_virt
Create Date: 2026-12-24

"""
from alembic import op
import sqlalchemy as sa


revision = "014_add_wifi_signal"
down_revision = "013_add_virt"
branch_labels = None
depends_on = None


def upgrade():
    # The app may already have created it (create_all on a fresh database).
    if "wifi_signal" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("devices")}:
        with op.batch_alter_table("devices") as batch:
            batch.add_column(sa.Column("wifi_signal", sa.Integer))


def downgrade():
    with op.batch_alter_table("devices") as batch:
        batch.drop_column("wifi_signal")
