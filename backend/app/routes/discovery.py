"""Discovery settings, manual runs and run history.

GET  /api/discovery/settings     current settings (secrets only as *_set booleans)
PUT  /api/discovery/settings     update; send "" to clear a secret, omit it to keep it
POST /api/discovery/run          start a run in the background
GET  /api/discovery/runs         last 20 runs
GET  /api/discovery/status       running flag, last run, tool availability
"""
import json
import shutil

from flask import Blueprint, current_app, jsonify, request

from ..discovery import engine, openwrt
from ..models import db, Device, DiscoveryRun, Setting
from ..models.discovery import SETTINGS_SCHEMA

bp = Blueprint("discovery", __name__, url_prefix="/api/discovery")


def _run_dict(run: DiscoveryRun) -> dict:
    data = run.to_dict()
    data["log"] = json.loads(run.log) if run.log else {}
    return data


@bp.route("/settings", methods=["GET"])
def get_settings():
    return jsonify(data=Setting.public_dict())


@bp.route("/settings", methods=["PUT"])
def put_settings():
    data = request.get_json(silent=True) or {}
    unknown = [k for k in data if k not in SETTINGS_SCHEMA]
    if unknown:
        return jsonify(error=f"Unknown settings: {', '.join(unknown)}"), 400
    try:
        openwrt.parse_hosts(str(data.get("openwrt_aps") or ""))
    except ValueError as exc:
        return jsonify(error=f"Puntos de acceso: {exc}"), 400
    if {"openwrt_user", "openwrt_password"} & data.keys():
        # saved again: allow another login attempt
        for ap in Device.query.filter_by(web_driver=openwrt.DRIVER).all():
            ap.web_login_error = None
    for key, value in data.items():
        if isinstance(value, bool):
            value = "true" if value else "false"
        Setting.set(key, "" if value is None else str(value).strip())
    db.session.commit()
    return jsonify(data=Setting.public_dict())


@bp.route("/run", methods=["POST"])
def run_now():
    started = engine.run_now_in_background(current_app._get_current_object())
    if not started:
        return jsonify(error="A discovery run is already in progress"), 409
    return jsonify(message="Discovery started"), 202


@bp.route("/runs", methods=["GET"])
def list_runs():
    runs = DiscoveryRun.query.order_by(DiscoveryRun.id.desc()).limit(20).all()
    return jsonify(data=[_run_dict(r) for r in runs])


@bp.route("/status", methods=["GET"])
def status():
    last = DiscoveryRun.query.order_by(DiscoveryRun.id.desc()).first()
    return jsonify(data={
        "running": engine._run_lock.locked(),
        "last_run": _run_dict(last) if last else None,
        "tools": {name: shutil.which(name) is not None for name in ("arp-scan", "snmpbulkwalk", "ip", "ping")},
    })
