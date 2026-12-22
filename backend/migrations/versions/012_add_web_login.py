"""add web login columns to devices (switches without SNMP)

Revision ID: 012_add_web_login
Revises: 011_add_snmpv3
Create Date: 2026-12-22

"""
from alembic import op
import sqlalchemy as sa


revision = "012_add_web_login"
down_revision = "011_add_snmpv3"
branch_labels = None
depends_on = None

COLUMNS = ["web_driver", "web_user", "web_password", "web_login_error"]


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
