"""add settings and discovery_runs tables

Revision ID: 010_add_discovery_settings
Revises: 009_add_lan_devices
Create Date: 2026-12-21

"""
from alembic import op
import sqlalchemy as sa


revision = "010_add_discovery_settings"
down_revision = "009_add_lan_devices"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "settings",
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("value", sa.Text),
        if_not_exists=True,
    )
    op.create_table(
        "discovery_runs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("started_at", sa.DateTime),
        sa.Column("finished_at", sa.DateTime),
        sa.Column("status", sa.Text),
        sa.Column("devices_seen", sa.Integer),
        sa.Column("devices_new", sa.Integer),
        sa.Column("log", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.current_timestamp()),
        if_not_exists=True,
    )


def downgrade():
    op.drop_table("discovery_runs")
    op.drop_table("settings")
