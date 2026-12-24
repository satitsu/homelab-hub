"""add access_points, and move there the OpenWrt list of the settings

Revision ID: 015_add_access_points
Revises: 014_add_wifi_signal
Create Date: 2026-12-24

"""
import re

from alembic import op
import sqlalchemy as sa


revision = "015_add_access_points"
down_revision = "014_add_wifi_signal"
branch_labels = None
depends_on = None


def _hosts(text):
    """As version 014 stored it: addresses and ranges "a.b.c.5-9" or "a.b.c.5-a.b.c.9"."""
    for item in re.findall(r"[\d.]+(?:-[\d.]+)?", text or ""):
        first, _, last = item.partition("-")
        prefix, _, start = first.rpartition(".")
        if not last:
            yield first
        elif "." in last and last.rpartition(".")[0] != prefix:
            yield first            # a range across networks: keep both ends
            yield last
        else:
            for n in range(int(start), int(last.rpartition(".")[2]) + 1):
                yield f"{prefix}.{n}"


def upgrade():
    op.create_table(
        "access_points",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("host", sa.Text, nullable=False, unique=True),
        sa.Column("username", sa.Text),
        sa.Column("password", sa.Text),
        sa.Column("login_error", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.current_timestamp()),
        if_not_exists=True,
    )
    db = op.get_bind()
    listed = db.execute(sa.text("SELECT value FROM settings WHERE key = 'openwrt_aps'")).scalar()
    for host in dict.fromkeys(_hosts(listed)):
        own = db.execute(sa.text("SELECT web_user, web_password FROM devices "
                                 "WHERE web_driver = 'openwrt' AND management_ip = :h"), {"h": host}).first()
        # An own user only counted together with an own password.
        user, password = own if own and own[1] else (None, None)
        db.execute(sa.text("INSERT INTO access_points (host, username, password, created_at, updated_at) "
                           "VALUES (:h, :u, :p, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"),
                   {"h": host, "u": user, "p": password})
    db.execute(sa.text("DELETE FROM settings WHERE key = 'openwrt_aps'"))
    db.execute(sa.text("UPDATE devices SET web_driver = NULL, web_user = NULL, web_password = NULL, "
                       "web_login_error = NULL WHERE web_driver = 'openwrt'"))


def downgrade():
    op.drop_table("access_points")
