"""REST API for LAN devices.

GET    /api/devices?q=<text>&online=1   list, with search over alias/hostname/MAC/IP/vendor
GET    /api/devices/<id>                detail, with uplink path to the router and children
POST   /api/devices                     create by hand (mac_address required)
PUT    /api/devices/<id>                edit; user edits are stored with source "manual"
DELETE /api/devices/<id>
POST   /api/devices/<id>/addresses      add an IP by hand {"address": "..."}
DELETE /api/devices/<id>/addresses/<address_id>
GET    /api/devices/tree                nested router -> switches -> devices, for the LAN map
"""
import ipaddress
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request
import re

from sqlalchemy import func, or_

from ..discovery.webswitch import DRIVERS, NO_TABLE
from ..models import db, Device, DeviceAddress, VirtNode
from ..models.device import ROLES, clean_icon, normalize_mac
from .virt import virt_by_device

bp = Blueprint("devices", __name__, url_prefix="/api/devices")

# Fields the user may edit directly. Fields with a *_source column are stored as "manual".
_PLAIN_FIELDS = {"alias", "role", "notes", "management_ip", "snmp_community", "snmp_version",
                 "snmp_v3_user", "snmp_v3_auth_pass", "snmp_v3_priv_pass", "snmp_v3_auth_proto", "snmp_v3_priv_proto",
                 "web_driver", "web_user", "web_password",
                 "hardware_id", "vm_id", "parent_port"}
_SOURCED_FIELDS = {"hostname", "device_type"}


def _parse_ip(value: str):
    """Return (family, normalized address, ipv6 scope) or raise ValueError."""
    ip = ipaddress.ip_address(value.strip().split("%")[0])
    if ip.version == 4:
        return 4, str(ip), None
    if ip.is_link_local:
        scope = "link-local"
    elif ip.is_private:
        scope = "ula"
    else:
        scope = "global"
    return 6, str(ip), scope


def devices_by_ip() -> dict[str, Device]:
    """{IPv4: device}. If an address changed hands, the device seen last has it."""
    result: dict[str, Device] = {}
    for d in Device.query.order_by(Device.last_seen).all():
        for ip in d.ipv4():
            result[ip] = d
    return result


def add_address(device: Device, value: str, source: str, live: bool = True) -> DeviceAddress:
    """Attach an address to a device, or refresh it if it is already there. ``live`` = the
    device is using it now; a DHCP lease, for example, can outlive the address."""
    family, addr, scope = _parse_ip(value)
    now = datetime.now(timezone.utc)
    for existing in device.addresses:
        if existing.address == addr:
            if live:
                existing.last_seen, existing.current = now, True
            if source == "manual":
                existing.source = source
            return existing
    # Not live and there is already another one: only believed once the device is seen on it.
    current = live or not any(a.family == family and a.current for a in device.addresses)
    item = DeviceAddress(family=family, address=addr, scope=scope, source=source,
                         last_seen=now if current else None, current=current)
    device.addresses.append(item)
    return item


def set_device_icon(device: Device, icon: str | None) -> None:
    """A machine has one icon in every page. Its virtual side keeps a copy, so a container
    recreated with another MAC (another device) does not lose it."""
    device.icon = icon
    VirtNode.query.filter_by(device_id=device.id).update({"icon": icon})


def _apply_user_edit(device: Device, data: dict) -> None:
    for key in _PLAIN_FIELDS & data.keys():
        value = data[key]
        if key == "role" and value not in ROLES:
            raise ValueError(f"role must be one of {', '.join(ROLES)}")
        if key in ("snmp_community", "snmp_v3_user", "snmp_v3_auth_proto", "snmp_v3_priv_proto", "web_driver", "web_user") and value == "":
            value = None
        if key == "web_driver" and value and value not in (*DRIVERS, NO_TABLE):
            raise ValueError(f"web_driver must be one of {', '.join((*DRIVERS, NO_TABLE))}")
        if key in ("snmp_v3_auth_pass", "snmp_v3_priv_pass", "web_password"):
            if value is None:
                continue  # not sent = keep the stored password
            value = value or None  # "" clears it
        setattr(device, key, value)
    if "icon" in data:
        set_device_icon(device, clean_icon(data["icon"]))
    if {"web_driver", "web_user", "web_password"} & data.keys():
        device.web_login_error = None  # saved again: allow another login attempt
    for key in _SOURCED_FIELDS & data.keys():
        setattr(device, key, data[key] or None)
        setattr(device, f"{key}_source", "manual" if data[key] else None)
    if "parent_id" in data:
        parent_id = data["parent_id"]
        if parent_id is not None:
            if parent_id == device.id:
                raise ValueError("a device cannot hang from itself")
            ancestor = db.session.get(Device, parent_id)
            if ancestor is None:
                raise ValueError("parent device not found")
            while ancestor is not None:  # refuse loops
                if ancestor.id == device.id:
                    raise ValueError("that parent would create a loop")
                ancestor = ancestor.parent
        device.parent_id = parent_id
        device.parent_source = "manual" if parent_id else None
        device.parent_locked = parent_id is not None
    if "parent_locked" in data and not data["parent_locked"]:
        device.parent_locked = False  # hand placement released: discovery may move it again


@bp.route("", methods=["GET"])
def list_devices():
    query = Device.query
    q = (request.args.get("q") or "").strip()
    if q:
        like = f"%{q}%"
        mac_q = normalize_mac(q)
        hex_q = re.sub(r"[^0-9a-fA-F]", "", q).lower()
        conditions = [
            Device.alias.ilike(like),
            Device.hostname.ilike(like),
            Device.vendor.ilike(like),
            Device.mac_address.ilike(like),
            Device.addresses.any(DeviceAddress.address.ilike(like)),
        ]
        if mac_q:
            conditions.append(Device.mac_address == mac_q)
        looks_like_ipv4 = re.fullmatch(r"[0-9.]+", q) and "." in q and not re.fullmatch(r"[0-9]{4}\.[0-9]{2,4}.*", q)
        if len(hex_q) >= 4 and re.fullmatch(r"[0-9a-fA-F:.\-]+", q) and not looks_like_ipv4:
            # Partial MAC typed with any separator (or none): 0011.32, 00-11-32, 001132
            conditions.append(func.replace(Device.mac_address, ":", "").like(f"%{hex_q}%"))
        query = query.filter(or_(*conditions))
    if request.args.get("online") in ("1", "true"):
        query = query.filter(Device.online.is_(True))
    if request.args.get("role"):
        query = query.filter(Device.role == request.args["role"])
    items = query.all()
    items.sort(key=lambda d: d.display_name.lower())
    names = {}
    if items:
        rows = Device.query.with_entities(Device.id, Device.alias, Device.hostname, Device.mac_address).all()
        names = {r.id: r.alias or r.hostname or r.mac_address for r in rows}
    virt = virt_by_device()
    data = []
    for d in items:
        row = d.to_dict()
        row["virt"] = virt.get(d.id)
        row["parent_name"] = names.get(d.parent_id)
        data.append(row)
    return jsonify(data=data, count=len(items))


@bp.route("/tree", methods=["GET"])
def device_tree():
    devices = Device.query.all()
    virt = virt_by_device()
    by_parent: dict[int | None, list[Device]] = {}
    for d in devices:
        by_parent.setdefault(d.parent_id, []).append(d)

    def build(d: Device, seen: set[int]) -> dict:
        seen.add(d.id)
        node = d.to_dict()
        node["virt"] = virt.get(d.id)
        kids = sorted(by_parent.get(d.id, []), key=lambda c: (c.role == "host", c.display_name.lower()))
        node["children"] = [build(c, seen) for c in kids if c.id not in seen]
        return node

    seen: set[int] = set()
    routers = [d for d in by_parent.get(None, []) if d.role == "router"]
    roots = [build(r, seen) for r in routers]
    # Anything without a known uplink is returned apart so the map can show it as "unplaced".
    unplaced = [build(d, seen) for d in by_parent.get(None, []) if d.id not in seen]
    return jsonify(data={"roots": roots, "unplaced": unplaced})


@bp.route("/<int:device_id>", methods=["GET"])
def get_device(device_id):
    device = db.get_or_404(Device, device_id)
    result = device.to_dict()
    result["virt"] = virt_by_device().get(device.id)
    path, node, seen = [], device.parent, set()
    while node is not None and node.id not in seen:
        seen.add(node.id)
        path.append({"id": node.id, "display_name": node.display_name, "role": node.role,
                     "port": None})
        node = node.parent
    # Each hop's port is the port on that hop where the previous device is plugged in.
    child = device
    for hop in path:
        hop["port"] = child.parent_port
        child = db.session.get(Device, hop["id"])
    result["uplink_path"] = path
    result["children"] = [c.to_dict(with_addresses=False) for c in device.children]
    return jsonify(data=result)


@bp.route("", methods=["POST"])
def create_device():
    data = request.get_json(silent=True) or {}
    mac = normalize_mac(data.get("mac_address"))
    if not mac:
        return jsonify(error="A valid mac_address is required"), 400
    if Device.query.filter_by(mac_address=mac).first():
        return jsonify(error="A device with that MAC already exists"), 409
    try:
        device = Device(mac_address=mac, role="host")
        db.session.add(device)
        db.session.flush()
        _apply_user_edit(device, data)
        for addr in data.get("addresses", []) or []:
            add_address(device, addr, "manual")
        db.session.commit()
    except ValueError as e:
        db.session.rollback()
        return jsonify(error=str(e)), 400
    return jsonify(data=device.to_dict()), 201


@bp.route("/<int:device_id>", methods=["PUT"])
def update_device(device_id):
    device = db.get_or_404(Device, device_id)
    data = request.get_json(silent=True) or {}
    try:
        _apply_user_edit(device, data)
        db.session.commit()
    except ValueError as e:
        db.session.rollback()
        return jsonify(error=str(e)), 400
    return jsonify(data=device.to_dict())


@bp.route("/<int:device_id>", methods=["DELETE"])
def delete_device(device_id):
    from ..discovery import engine      # not at the top: the engine imports this module
    device = db.get_or_404(Device, device_id)
    # A run holds every device in memory and would fail when saving one that is gone.
    if not engine._run_lock.acquire(blocking=False):
        return jsonify(error="Hay un escaneo en marcha. Prueba de nuevo cuando termine."), 409
    try:
        remove_device(device)
        db.session.commit()
        return jsonify(message="Deleted")
    finally:
        engine._run_lock.release()


def remove_device(device: Device) -> None:
    """Delete a device and what points at it. The caller commits."""
    # SQLite can give this id to the next new device: leave nothing pointing at it.
    VirtNode.query.filter_by(device_id=device.id).update({"device_id": None, "device_match": None})
    for child in list(device.children):
        child.parent_id = child.parent_port = child.parent_source = None
        child.parent_locked = False
    db.session.delete(device)


@bp.route("/<int:device_id>/addresses", methods=["POST"])
def add_device_address(device_id):
    device = db.get_or_404(Device, device_id)
    data = request.get_json(silent=True) or {}
    try:
        item = add_address(device, data.get("address") or "", "manual")
    except ValueError:
        return jsonify(error="Not a valid IPv4 or IPv6 address"), 400
    db.session.commit()
    return jsonify(data=item.to_dict()), 201


@bp.route("/<int:device_id>/addresses/<int:address_id>", methods=["DELETE"])
def delete_device_address(device_id, address_id):
    item = db.get_or_404(DeviceAddress, address_id)
    if item.device_id != device_id:
        return jsonify(error="Not found"), 404
    db.session.delete(item)
    db.session.commit()
    return jsonify(message="Deleted")
