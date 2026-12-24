"""Addresses in use and old ones. Run with: cd backend && python -m pytest tests"""
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.discovery import local_scan  # noqa: E402
from app.discovery.observation import Observation, SourceResult  # noqa: E402

PHONE, OTHER = "00:11:22:00:00:02", "00:11:22:00:00:03"


@pytest.fixture()
def app(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config.Config, "SQLALCHEMY_DATABASE_URI", f"sqlite:///{tmp_path}/t.db")
    from app import create_app
    app = create_app()
    with app.app_context():
        yield app


@pytest.fixture()
def run(app, monkeypatch):
    """Run discovery with what the scan and Technitium see: {MAC: [addresses]}."""
    from app.discovery import engine, technitium
    from app.models import Device, Setting
    Setting.set("rdns_enabled", "false")

    def go(live, leases=None, answering=()):
        def result(source, macs, online):
            return SourceResult(source, observations=[
                Observation(mac=m, source=source, online=online, ipv4=[i for i in ips if "." in i],
                            ipv6=[i for i in ips if ":" in i]) for m, ips in macs.items()])
        monkeypatch.setattr(local_scan, "scan", lambda *a, **k: result("arp", live, True))
        monkeypatch.setattr(technitium, "fetch", lambda *a, **k: result("technitium", leases or {}, False))
        monkeypatch.setattr(local_scan, "answering_ipv6", lambda targets: {t for t in targets if t[0] in answering})
        assert engine.run_discovery().status == "ok"
        return {d.mac_address: d for d in Device.query.all()}
    return go


def age(hours, *addresses):
    from app.models import DeviceAddress, db
    for a in DeviceAddress.query.filter(DeviceAddress.address.in_(addresses)).all():
        a.last_seen = datetime.now(timezone.utc) - timedelta(hours=hours)
    db.session.commit()


def old(device):
    return {a.address for a in device.addresses if not a.current}


def test_renewed_address_becomes_old_and_only_three_are_kept(run):
    run({PHONE: ["10.0.0.1", "2001:db8::1", "fe80::1"]})
    for i in range(2, 7):
        d = run({PHONE: [f"10.0.0.{i}", f"2001:db8::{i}", "fe80::1"]})[PHONE]
        assert f"10.0.0.{i - 1}" in d.ipv4()                 # just seen: not old yet
        age(10 - i, f"10.0.0.{i - 1}", f"2001:db8::{i - 1}")
    d = run({PHONE: ["10.0.0.6", "2001:db8::6", "fe80::1"]})[PHONE]
    assert d.ipv4() == ["10.0.0.6"] and set(d.ipv6()) == {"2001:db8::6", "fe80::1"}
    assert old(d) == {f"{p}{i}" for p in ("10.0.0.", "2001:db8::") for i in (3, 4, 5)}

    d = run({PHONE: ["10.0.0.4", "2001:db8::6"]})[PHONE]     # it gets an old one back
    assert "10.0.0.4" in d.ipv4()


def test_several_addresses_in_use_and_devices_that_are_off(run):
    run({PHONE: ["10.0.0.1", "10.0.0.2", "2001:db8::1", "2001:db8::2"], OTHER: ["10.0.0.9"]})
    age(5, "10.0.0.9", "2001:db8::2")
    d = run({PHONE: ["10.0.0.1", "10.0.0.2", "2001:db8::1"]}, answering=["2001:db8::2"])
    assert not old(d[PHONE])                                 # the quiet IPv6 still answers
    assert d[OTHER].ipv4() == ["10.0.0.9"]                   # off: keeps its last address
    d = run({PHONE: ["10.0.0.1", "10.0.0.2", "10.0.0.9"]})
    assert old(d[OTHER]) == {"10.0.0.9"}                     # another device has it now


def test_a_dhcp_lease_does_not_keep_an_address_alive(run):
    run({PHONE: ["10.0.0.1"]})
    age(2, "10.0.0.1")
    d = run({PHONE: ["10.0.0.2"]}, leases={PHONE: ["10.0.0.1", "10.0.0.3"], OTHER: ["10.0.0.4"]})
    assert d[PHONE].ipv4() == ["10.0.0.2"] and old(d[PHONE]) == {"10.0.0.1", "10.0.0.3"}
    assert d[OTHER].ipv4() == ["10.0.0.4"]                   # all that is known of it


def test_manual_addresses_stay_and_old_ones_can_be_found(app, run):
    from app.models import Device, Setting
    from app.routes.devices import add_address
    run({PHONE: ["10.0.0.1", "10.0.0.2"]})
    add_address(Device.query.one(), "10.0.0.2", "manual")
    age(3, "10.0.0.1", "10.0.0.2")
    assert set(run({PHONE: ["10.0.0.3"]})[PHONE].ipv4()) == {"10.0.0.2", "10.0.0.3"}
    row = app.test_client().get("/api/devices?q=10.0.0.1").get_json()["data"][0]
    assert "10.0.0.1" not in row["ipv4"] and [a["address"] for a in row["addresses"] if not a["current"]] == ["10.0.0.1"]
    Setting.set("old_addresses_kept", "0")
    assert not old(run({PHONE: ["10.0.0.3"]})[PHONE])


def test_scan_ignores_the_stale_address_of_who_answered(monkeypatch):
    def entry(ip, mac, state):
        return {"dst": ip, "lladdr": mac, "state": [state]}
    neighbours = [entry("10.0.0.1", PHONE, "STALE"), entry("10.0.0.2", PHONE, "REACHABLE"),
                  entry("10.0.0.7", PHONE, "REACHABLE"), entry("10.0.0.3", OTHER, "STALE")]
    monkeypatch.setattr(local_scan.shutil, "which", lambda name: name == "ip")
    monkeypatch.setattr(local_scan, "local_interfaces", lambda: [])
    monkeypatch.setattr(local_scan, "_ping", lambda ip: None)
    monkeypatch.setattr(local_scan, "_neighbours", lambda family: neighbours)
    res = local_scan.scan(["10.0.0.0/28"], ndp=False)
    assert {o.mac: o.ipv4 for o in res.observations} == {PHONE: ["10.0.0.2", "10.0.0.7"], OTHER: ["10.0.0.3"]}
