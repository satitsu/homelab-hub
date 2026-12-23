"""Virtual machines and containers read from the hypervisors.

A VirtSource is one place to read from (a Proxmox cluster, a Synology, an Unraid, a
Docker host or a Portainer). A VirtNode is one machine of the virtualization map: a
physical host, or a VM, LXC, OCI container or Docker container that hangs from another
node through ``parent_id``.
"""
import json

from .base import db, BaseMixin

SOURCE_KINDS = ["proxmox", "synology", "unraid", "docker", "portainer", "arcane"]
NODE_KINDS = ["host", "vm", "lxc", "oci", "docker"]


class VirtSource(BaseMixin, db.Model):
    __tablename__ = "virt_sources"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    kind = db.Column(db.Text, nullable=False)
    name = db.Column(db.Text, nullable=False)
    url = db.Column(db.Text, nullable=False)   # Proxmox: several, comma-separated, tried in order
    username = db.Column(db.Text)              # Synology account or Proxmox token ID
    secret = db.Column(db.Text)                # write-only: token, key or password
    verify_tls = db.Column(db.Boolean, nullable=False, default=False)
    enabled = db.Column(db.Boolean, nullable=False, default=True)

    last_run = db.Column(db.DateTime)
    last_ok = db.Column(db.Boolean)
    last_message = db.Column(db.Text)          # error, or warnings of a run that worked
    login_rejected = db.Column(db.Boolean, nullable=False, default=False)  # not tried again until saved

    nodes = db.relationship("VirtNode", backref="source", lazy="select", cascade="all, delete-orphan")

    def to_dict(self) -> dict:
        result = super().to_dict()
        result["has_secret"] = bool(result.pop("secret", None))
        return result


class VirtNode(BaseMixin, db.Model):
    __tablename__ = "virt_nodes"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    source_id = db.Column(db.Integer, db.ForeignKey("virt_sources.id", ondelete="CASCADE"), nullable=False)
    key = db.Column(db.Text, nullable=False)   # stable within the source: node/pve1, lxc/101, docker/plex
    kind = db.Column(db.Text, nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey("virt_nodes.id", ondelete="SET NULL"))

    name = db.Column(db.Text, nullable=False)
    alias = db.Column(db.Text)                 # only while there is no linked device: then the device holds it
    icon = db.Column(db.Text)                  # set by the user; empty = automatic
    status = db.Column(db.Text)                # running | paused | stopped | unknown
    os = db.Column(db.Text)                    # os-release id (debian), Proxmox ostype, "windows"...
    os_name = db.Column(db.Text)               # for display: "Debian GNU/Linux 12 (bookworm)"
    image = db.Column(db.Text)                 # container image
    vmid = db.Column(db.Integer)
    container_id = db.Column(db.Text)
    details = db.Column(db.Text)               # JSON: interfaces, ports, stack, net_mode, cores, memory...

    device_id = db.Column(db.Integer, db.ForeignKey("devices.id", ondelete="SET NULL"))
    device_match = db.Column(db.Text)          # mac | ip | name
    last_seen = db.Column(db.DateTime)
    missing_since = db.Column(db.DateTime)     # the source no longer lists it: hidden, then deleted

    device = db.relationship("Device", lazy="select")

    __table_args__ = (db.UniqueConstraint("source_id", "key", name="uq_virt_node_key"),)

    @property
    def info(self) -> dict:
        return json.loads(self.details) if self.details else {}

    def interfaces(self) -> list[dict]:
        """[{name, mac, ipv4: [...], ipv6: [...]}] as the source reported them."""
        return self.info.get("interfaces") or []

    @property
    def effective_alias(self) -> str | None:
        return (self.device.alias if self.device else None) or self.alias

    @property
    def display_name(self) -> str:
        return self.effective_alias or self.name
