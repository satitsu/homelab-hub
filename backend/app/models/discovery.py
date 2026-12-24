"""Settings and run history for LAN discovery."""
from datetime import datetime, timezone

from .base import db, BaseMixin

# Settings the UI can edit. Secrets are write-only: the API reports whether they are set.
SETTINGS_SCHEMA = {
    "discovery_enabled": {"default": "true"},
    "interval_minutes": {"default": "10"},
    "scan_subnets": {"default": ""},          # comma-separated CIDRs; empty = subnets of the host's interfaces
    "scan_interface": {"default": ""},        # empty = auto
    "arp_enabled": {"default": "true"},
    "ndp_enabled": {"default": "true"},
    "rdns_enabled": {"default": "true"},
    "technitium_url": {"default": ""},        # e.g. http://10.10.9.1:5380
    "technitium_token": {"default": "", "secret": True},
    "unifi_url": {"default": ""},             # e.g. https://10.10.9.254
    "unifi_api_key": {"default": "", "secret": True},
    "unifi_site": {"default": "default"},
    "unifi_verify_tls": {"default": "false"},
    "snmp_default_community": {"default": ""},  # read-only SNMP communities, shown in the UI
    # SNMPv3 users tried on switches without their own login, one per line: user:authpass[:privpass]
    "snmp_v3_defaults": {"default": "", "secret": True},
    # Login of the OpenWrt access points (AccessPoint) that do not have their own.
    "openwrt_user": {"default": "root"},
    "openwrt_password": {"default": "", "secret": True},
    "offline_after_minutes": {"default": "30"},
    "old_addresses_kept": {"default": "3"},   # old IPv4 (and as many IPv6) remembered per device
    "forget_after_days": {"default": "30"},   # devices not seen for this long are deleted; 0 = never
}


class Setting(db.Model):
    __tablename__ = "settings"

    key = db.Column(db.Text, primary_key=True)
    value = db.Column(db.Text)

    @staticmethod
    def get(key: str) -> str:
        row = db.session.get(Setting, key)
        if row is not None and row.value is not None:
            return row.value
        return SETTINGS_SCHEMA.get(key, {}).get("default", "")

    @staticmethod
    def get_bool(key: str) -> bool:
        return Setting.get(key).strip().lower() in ("1", "true", "yes", "on")

    @staticmethod
    def get_int(key: str, fallback: int) -> int:
        try:
            return int(Setting.get(key))
        except (TypeError, ValueError):
            return fallback

    @staticmethod
    def set(key: str, value) -> None:
        row = db.session.get(Setting, key)
        if row is None:
            row = Setting(key=key)
            db.session.add(row)
        row.value = None if value is None else str(value)

    @staticmethod
    def public_dict() -> dict:
        out = {}
        for key, meta in SETTINGS_SCHEMA.items():
            if meta.get("secret"):
                out[f"{key}_set"] = bool(Setting.get(key))
            else:
                out[key] = Setting.get(key)
        return out


class DiscoveryRun(BaseMixin, db.Model):
    __tablename__ = "discovery_runs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    started_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    finished_at = db.Column(db.DateTime)
    status = db.Column(db.Text, default="running")  # running | ok | partial | error
    devices_seen = db.Column(db.Integer, default=0)
    devices_new = db.Column(db.Integer, default=0)
    log = db.Column(db.Text)  # JSON: per-source status and counts
