"""OpenWrt access points.

GET    /api/access-points        the list, each with the device seen at its address
POST   /api/access-points        add {"hosts": "10.0.0.5-7, 10.0.0.9", "username", "password"}
PUT    /api/access-points/<id>   edit {"host", "username", "password"}; omit password to keep it, "" to clear it
DELETE /api/access-points/<id>
"""
from flask import Blueprint, jsonify, request

from ..discovery import openwrt
from ..models import db, AccessPoint
from .devices import devices_by_ip

bp = Blueprint("access_points", __name__, url_prefix="/api/access-points")


def _rows(items: list[AccessPoint]) -> list[dict]:
    by_ip = devices_by_ip()
    rows = []
    for ap in sorted(items, key=lambda a: tuple(map(int, a.host.split(".")))):
        device = by_ip.get(ap.host)
        rows.append({**ap.to_dict(), "device": device and {
            "id": device.id, "alias": device.alias, "hostname": device.hostname,
            "display_name": device.display_name, "mac_address": device.mac_address}})
    return rows


def _text(data: dict, key: str) -> str | None:
    return str(data.get(key) or "").strip() or None


@bp.route("", methods=["GET"])
def list_access_points():
    return jsonify(data=_rows(AccessPoint.query.all()))


@bp.route("", methods=["POST"])
def add_access_points():
    data = request.get_json(silent=True) or {}
    try:
        hosts = openwrt.parse_hosts(str(data.get("hosts") or ""))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    if not hosts:
        return jsonify(error="Falta la IP del punto de acceso"), 400
    repeated = [ap.host for ap in AccessPoint.query.filter(AccessPoint.host.in_(hosts)).all()]
    if repeated:
        return jsonify(error=f"Ya está en la lista: {', '.join(repeated)}"), 409
    if AccessPoint.query.count() + len(hosts) > openwrt.MAX_APS:
        return jsonify(error=f"Demasiados puntos de acceso (máximo {openwrt.MAX_APS})"), 400
    items = [AccessPoint(host=h, username=_text(data, "username"), password=data.get("password") or None) for h in hosts]
    db.session.add_all(items)
    db.session.commit()
    return jsonify(data=_rows(items)), 201


@bp.route("/<int:ap_id>", methods=["PUT"])
def update_access_point(ap_id):
    ap = db.get_or_404(AccessPoint, ap_id)
    data = request.get_json(silent=True) or {}
    if "host" in data:
        try:
            hosts = openwrt.parse_hosts(str(data["host"] or ""))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if len(hosts) != 1:
            return jsonify(error="Pon una sola IP"), 400
        if AccessPoint.query.filter(AccessPoint.host == hosts[0], AccessPoint.id != ap.id).first():
            return jsonify(error=f"Ya está en la lista: {hosts[0]}"), 409
        ap.host = hosts[0]
    if "username" in data:
        ap.username = _text(data, "username")
    if data.get("password") is not None:
        ap.password = data["password"] or None
    ap.login_error = None      # saved again: allow another login attempt
    db.session.commit()
    return jsonify(data=_rows([ap])[0])


@bp.route("/<int:ap_id>", methods=["DELETE"])
def delete_access_point(ap_id):
    db.session.delete(db.get_or_404(AccessPoint, ap_id))
    db.session.commit()
    return jsonify(message="Deleted")
