"""add SNMPv3 login columns to devices

Revision ID: 011_add_snmpv3
Revises: 010_add_discovery_settings
Create Date: 2026-12-22

"""
from alembic import op
import sqlalchemy as sa


revision = "011_add_snmpv3"
down_revision = "010_add_discovery_settings"
branch_labels = None
depends_on = None

COLUMNS = ["snmp_v3_user", "snmp_v3_auth_pass", "snmp_v3_priv_pass", "snmp_v3_auth_proto", "snmp_v3_priv_proto"]


def upgrade():
    # The app may already have created them (create_all on a fresh database).
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("devices")}
    missing = [name for name in COLUMNS if name not in existing]
    if missing:
        with op.batch_alter_table("devices") as batch:
            for name in missing:
                batch.add_column(sa.Column(name, sa.Text))


def downgrade():
    with op.batch_alter_table("devices") as batch:
        for name in COLUMNS:
            batch.drop_column(name)
