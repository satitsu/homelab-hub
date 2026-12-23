"""add virt_sources and virt_nodes (VMs and containers)

Revision ID: 013_add_virt
Revises: 012_add_web_login
Create Date: 2026-12-23

"""
from alembic import op
import sqlalchemy as sa


revision = "013_add_virt"
down_revision = "012_add_web_login"
branch_labels = None
depends_on = None


def _timestamps():
    return [
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.current_timestamp()),
    ]


def upgrade():
    op.create_table(
        "virt_sources",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("username", sa.Text),
        sa.Column("secret", sa.Text),
        sa.Column("verify_tls", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("last_run", sa.DateTime),
        sa.Column("last_ok", sa.Boolean),
        sa.Column("last_message", sa.Text),
        sa.Column("login_rejected", sa.Boolean, nullable=False, server_default=sa.false()),
        *_timestamps(),
        if_not_exists=True,
    )
    op.create_table(
        "virt_nodes",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("virt_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("virt_nodes.id", ondelete="SET NULL")),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("alias", sa.Text),
        sa.Column("icon", sa.Text),
        sa.Column("status", sa.Text),
        sa.Column("os", sa.Text),
        sa.Column("os_name", sa.Text),
        sa.Column("image", sa.Text),
        sa.Column("vmid", sa.Integer),
        sa.Column("container_id", sa.Text),
        sa.Column("details", sa.Text),
        sa.Column("device_id", sa.Integer, sa.ForeignKey("devices.id", ondelete="SET NULL")),
        sa.Column("device_match", sa.Text),
        sa.Column("last_seen", sa.DateTime),
        sa.Column("missing_since", sa.DateTime),
        *_timestamps(),
        sa.UniqueConstraint("source_id", "key", name="uq_virt_node_key"),
        if_not_exists=True,
    )


def downgrade():
    op.drop_table("virt_nodes")
    op.drop_table("virt_sources")
