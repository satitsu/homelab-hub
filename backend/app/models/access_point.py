"""OpenWrt access points whose Wi-Fi clients are read by discovery."""
from .base import db, BaseMixin


class AccessPoint(BaseMixin, db.Model):
    """One entry of the user's list. It names an address, not a device: if the hardware
    behind it is replaced, the entry stays valid."""
    __tablename__ = "access_points"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    host = db.Column(db.Text, nullable=False, unique=True)   # IPv4
    username = db.Column(db.Text)      # empty = the shared one in the settings
    password = db.Column(db.Text)      # write-only; empty = the shared one
    login_error = db.Column(db.Text)   # login refused: not tried again until it is saved again

    def to_dict(self) -> dict:
        result = super().to_dict()
        result["has_password"] = bool(result.pop("password"))
        return result
