"""REST API for virtual machines and containers.

GET    /api/virt/sources            hypervisors and Docker hosts (secrets only as has_secret)
POST   /api/virt/sources            add one
PUT    /api/virt/sources/<id>       edit; omit "secret" to keep it
DELETE /api/virt/sources/<id>       remove it with its machines
POST   /api/virt/sources/<id>/run   read it now and wait for the result
POST   /api/virt/run                read all of them in the background
GET    /api/virt/nodes?q=<text>     flat list, with search over name, alias, IP, MAC, image and ID
PUT    /api/virt/nodes/<id>         edit alias and icon
GET    /api/virt/tree               hosts -> VMs/LXC -> containers, for the map
"""
import re

from flask import Blueprint, current_app, jsonify, request

from ..models import db, VirtNode, VirtSource
from ..models.device import clean_icon, normalize_mac
from ..models.virt import SOURCE_KINDS

bp = Blueprint("virt", __name__, url_prefix="/api/virt")

_SCOPES = ["global", "ula", "link-local"]


def _engine():
    from ..virt import engine  # late import: the engine uses the devices routes
    return engine


def _scope(ip: str) -> str:
    from .devices import _parse_ip
    try:
        return _parse_ip(ip)[2] or ""
    except ValueError:
        return ""


def node_dict(node: VirtNode, by_id: dict[int, VirtNode]) -> dict:
    info = node.info
    device = node.device
    ifaces = node.interfaces()
    macs = list(dict.fromkeys([i["mac"] for i in ifaces if i.get("mac")] + ([device.mac_address] if device else [])))
    v4 = [ip for i in ifaces for ip in i["ipv4"]]
    v6 = [ip for i in ifaces for ip in i["ipv6"]]
    if device:
        v4 += device.ipv4()
        v6 += device.ipv6()
    v6 = sorted(dict.fromkeys(v6), key=lambda ip: _SCOPES.index(_scope(ip)) if _scope(ip) in _SCOPES else 9)
    parent = by_id.get(node.parent_id)
    top, seen = node, set()
    while top.parent_id in by_id and top.id not in seen:
        seen.add(top.id)
        top = by_id[top.parent_id]
    return {
        "id": node.id, "kind": node.kind, "name": node.name, "alias": node.effective_alias, "display_name": node.display_name,
        "icon": node.icon or (device.icon if device else None),
        "status": node.status, "os": node.os, "os_name": node.os_name, "image": node.image, "vmid": node.vmid,
        "macs": macs, "ipv4": list(dict.fromkeys(v4)), "ipv6": [{"address": ip, "scope": _scope(ip)} for ip in v6],
        "ports": info.get("ports") or [], "stack": info.get("stack"), "net_mode": info.get("net_mode"),
        "icon_url": info.get("icon_url"), "agent": info.get("agent"), "platform": info.get("platform"),
        "cores": info.get("cores"), "memory": info.get("memory"), "status_text": info.get("status_text"),
        "networks": [i.get("name") or i.get("bridge") for i in ifaces if i.get("name") or i.get("bridge")],
        "parent_id": parent.id if parent else None, "parent_name": parent.display_name if parent else None,
        "host_id": top.id, "host_name": top.display_name,
        "device_id": node.device_id, "device_match": node.device_match,
        "vendor": device.vendor if device else None,
        "source_id": node.source_id, "source_name": node.source.name,
        "last_seen": node.last_seen.isoformat() if node.last_seen else None,
    }


def _all_nodes() -> list[dict]:
    nodes = _engine().visible_nodes()
    by_id = {n.id: n for n in nodes}
    rows = [node_dict(n, by_id) for n in nodes]
    ipv4 = {r["id"]: r["ipv4"] for r in rows}
    for r in rows:  # published ports are reached at the address of the machine it runs on
        r["host_ipv4"] = ipv4.get(r["parent_id"], [])
    return sorted(rows, key=lambda r: r["display_name"].lower())


def virt_by_device() -> dict[int, dict]:
    """What the LAN pages show about a device that is a virtual machine or a hypervisor."""
    out = {}
    for r in _all_nodes():
        if r["device_id"] and (r["device_id"] not in out or r["kind"] == "host"):
            out[r["device_id"]] = {k: r[k] for k in ("id", "kind", "name", "os", "status", "parent_name", "vmid", "platform", "icon", "icon_url", "image")}
    return out


def _matches(row: dict, q: str) -> bool:
    text = [row["display_name"], row["name"], row["alias"], row["image"], row["os_name"], row["stack"], *row["macs"],
            *row["ipv4"], *(a["address"] for a in row["ipv6"])]
    if any(q in str(t).lower() for t in text if t) or q == str(row["vmid"] or ""):
        return True
    hex_q = re.sub(r"[^0-9a-f]", "", q)
    full = normalize_mac(q)
    if full:
        return full in row["macs"]
    # Partial MAC with any separator, as in the device search
    return bool(re.fullmatch(r"[0-9a-f:\-]+", q) and len(hex_q) >= 4 and any(hex_q in m.replace(":", "") for m in row["macs"]))


@bp.route("/nodes", methods=["GET"])
def list_nodes():
    rows = _all_nodes()
    q = (request.args.get("q") or "").strip().lower()
    if q:
        rows = [r for r in rows if _matches(r, q)]
    return jsonify(data=rows, count=len(rows))


@bp.route("/tree", methods=["GET"])
def tree():
    rows = _all_nodes()
    children: dict[int | None, list[dict]] = {}
    for r in rows:
        children.setdefault(r["parent_id"], []).append(r)

    def build(row: dict, seen: frozenset) -> dict:
        kids = [k for k in children.get(row["id"], []) if k["id"] not in seen]
        return {**row, "children": [build(k, seen | {k["id"]}) for k in kids]}

    return jsonify(data=[build(r, frozenset({r["id"]})) for r in children.get(None, [])],
                   sources=VirtSource.query.count())


@bp.route("/nodes/<int:node_id>", methods=["PUT"])
def update_node(node_id):
    node = db.get_or_404(VirtNode, node_id)
    data = request.get_json(silent=True) or {}
    if "alias" in data:
        alias = (data["alias"] or "").strip() or None
        if node.device:
            node.device.alias, node.alias = alias, None
        else:
            node.alias = alias
    if "icon" in data:
        from .devices import set_device_icon  # late import: devices imports this module
        try:
            node.icon = clean_icon(data["icon"])
        except ValueError as exc:
            db.session.rollback()
            return jsonify(error=str(exc)), 400
        if node.device:
            set_device_icon(node.device, node.icon)
    db.session.commit()
    return jsonify(data=next((r for r in _all_nodes() if r["id"] == node_id), None))


def _apply(source: VirtSource, data: dict) -> None:
    kind = data.get("kind", source.kind)
    if kind not in SOURCE_KINDS:
        raise ValueError(f"kind must be one of {', '.join(SOURCE_KINDS)}")
    source.kind = kind
    for key in ("name", "url"):
        if key in data or not getattr(source, key):
            value = (data.get(key) or "").strip()
            if not value:
                raise ValueError(f"{key} is required")
            setattr(source, key, value)
    if "username" in data:
        source.username = (data["username"] or "").strip() or None
    if data.get("secret") is not None:
        source.secret = data["secret"] or None
    for key in ("verify_tls", "enabled"):
        if key in data:
            setattr(source, key, bool(data[key]))
    source.login_rejected = False  # saved again: allow another attempt


@bp.route("/sources", methods=["GET"])
def list_sources():
    counts: dict[int, int] = {}
    for n in _engine().visible_nodes():
        if n.kind != "host":
            counts[n.source_id] = counts.get(n.source_id, 0) + 1
    items = VirtSource.query.order_by(VirtSource.name).all()
    return jsonify(data=[{**s.to_dict(), "machines": counts.get(s.id, 0)} for s in items], running=_engine().running())


@bp.route("/sources", methods=["POST"])
def create_source():
    source = VirtSource(name="", url="", kind="")
    try:
        _apply(source, request.get_json(silent=True) or {})
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    db.session.add(source)
    db.session.commit()
    return jsonify(data=source.to_dict()), 201


@bp.route("/sources/<int:source_id>", methods=["PUT"])
def update_source(source_id):
    source = db.get_or_404(VirtSource, source_id)
    try:
        _apply(source, request.get_json(silent=True) or {})
    except ValueError as exc:
        db.session.rollback()
        return jsonify(error=str(exc)), 400
    db.session.commit()
    return jsonify(data=source.to_dict())


@bp.route("/sources/<int:source_id>", methods=["DELETE"])
def delete_source(source_id):
    source = db.get_or_404(VirtSource, source_id)
    own = [n.id for n in source.nodes]
    if own:  # SQLite does not enforce the foreign keys: release what hung from these nodes
        VirtNode.query.filter(VirtNode.parent_id.in_(own)).update({"parent_id": None}, synchronize_session="fetch")
    db.session.delete(source)
    db.session.flush()
    _engine().relink()
    db.session.commit()
    return jsonify(message="Deleted")


@bp.route("/sources/<int:source_id>/run", methods=["POST"])
def run_source(source_id):
    db.get_or_404(VirtSource, source_id)
    if not _engine().run(source_id):
        return jsonify(error="Ya hay una lectura en marcha, prueba en un momento"), 409
    return jsonify(data=db.session.get(VirtSource, source_id).to_dict())


@bp.route("/run", methods=["POST"])
def run_all():
    if not _engine().run_in_background(current_app._get_current_object()):
        return jsonify(error="Ya hay una lectura en marcha"), 409
    return jsonify(message="Started"), 202
