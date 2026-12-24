"""Wi-Fi clients of OpenWrt and UniFi access points. Run with: cd backend && python -m pytest tests"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.discovery import openwrt  # noqa: E402
from app.discovery.observation import Observation, SourceResult  # noqa: E402
from app.discovery.openwrt import ApResult, Client  # noqa: E402
from app.discovery.snmp import SwitchTable  # noqa: E402

R, SW = "aa:00:00:00:00:01", "aa:00:00:00:00:11"
AP1, AP2, U7 = "aa:00:00:00:00:21", "aa:00:00:00:00:22", "aa:00:00:00:00:23"
PHONE, LAPTOP = "00:11:22:00:00:02", "00:11:22:00:00:03"


@pytest.fixture()
def app(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config.Config, "SQLALCHEMY_DATABASE_URI", f"sqlite:///{tmp_path}/t.db")
    from app import create_app
    app = create_app()
    with app.app_context():
        yield app


class FakeAp:
    """ubus over HTTP, as uhttpd (/ubus) or only through LuCI, as GL.iNet's firmware."""

    def __init__(self, objects, path="/ubus", password="secret"):
        self.objects, self.path, self.password, self.logins = objects, path, password, 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == fake.path:
                    answer = json.dumps({"jsonrpc": "2.0", "id": body["id"], **fake.answer(body)})
                else:
                    answer = "<!DOCTYPE html><html></html>"      # GL.iNet's web answers 200 to anything
                self.send_response(200)
                self.end_headers()
                self.wfile.write(answer.encode())

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, body):
        if body["method"] == "list":
            return {"result": sorted({name for name, _ in self.objects} | {"session", "uci"})}
        sid, obj, method, args = body["params"]
        if (obj, method) == ("session", "login"):
            self.logins += 1
            ok = (args["username"], args["password"]) == ("root", self.password)
            return {"result": [0, {"ubus_rpc_session": "s" * 32}] if ok else [6]}
        if sid != "s" * 32:
            return {"error": {"code": -32002, "message": "Access denied"}}
        data = self.objects.get((obj, method))
        if data is None:
            return {"error": {"code": -32000, "message": "Object not found"}}
        return {"result": [0, data[args["device"]] if "device" in args else data]}


IWINFO = {
    ("iwinfo", "devices"): {"devices": ["phy0-ap0", "phy1-ap0", "phy1-mesh0"]},
    ("iwinfo", "info"): {"phy0-ap0": {"ssid": "Casa", "mode": "Master", "frequency": 2437},
                         "phy1-ap0": {"ssid": "Casa", "mode": "Master", "frequency": 5180},
                         "phy1-mesh0": {"mode": "Mesh Point", "frequency": 5180}},
    ("iwinfo", "assoclist"): {"phy0-ap0": {"results": []},
                              "phy1-ap0": {"results": [{"mac": PHONE.upper(), "signal": -58, "inactive": 40}]},
                              "phy1-mesh0": {"results": [{"mac": AP2.upper(), "signal": -60}]}},
}


def test_iwinfo_clients_of_vanilla_openwrt():
    ap = FakeAp(IWINFO)
    res = openwrt.poll(ap.host, "root", "secret")
    assert res.ok and res.clients == [Client(PHONE, "Casa", "5 GHz", -58, 40)]   # not the mesh link
    assert res.clients[0].port() == "Casa · 5 GHz"


def test_interface_names_when_root_may_not_list_them():
    """As in LuCI's own permissions: "iwinfo devices" is denied. GL.iNet's Flint 4 has no
    getWirelessDevices either, only the hostapd object names."""
    readable = {k: v for k, v in IWINFO.items() if k[1] != "devices"}
    luci = {("luci-rpc", "getWirelessDevices"): {"radio1": {"interfaces": [{"ifname": "phy1-ap0"}, {}]}}}
    hostapd = {("hostapd.phy1-ap0", "del_client"): {}}
    for extra, path in ((luci, "/ubus"), (hostapd, "/cgi-bin/luci/admin/ubus")):
        res = openwrt.poll(FakeAp({**readable, **extra}, path=path).host, "root", "secret")
        assert [c.mac for c in res.clients] == [PHONE], res.error


def test_hostapd_through_luci_when_iwinfo_lists_nobody():
    ap = FakeAp({
        ("iwinfo", "devices"): {"devices": ["wlan0"]},
        ("iwinfo", "info"): {"wlan0": {"ssid": "Casa", "mode": "Master", "frequency": 5955}},
        ("iwinfo", "assoclist"): {"wlan0": {"results": []}},
        ("hostapd.wlan0", "get_clients"): {"freq": 5955, "clients": {PHONE: {"assoc": True, "signal": -49}}},
        ("hostapd.wlan0", "get_status"): {"ssid": "Casa"},
    }, path="/cgi-bin/luci/admin/ubus")
    res = openwrt.poll(ap.host, "root", "secret")
    assert res.ok, res.error
    assert res.clients == [Client(PHONE, "Casa", "6 GHz", -49)]


def test_bad_login_no_permission_and_no_ubus():
    assert openwrt.poll(FakeAp(IWINFO).host, "root", "bad").rejected
    res = openwrt.poll(FakeAp({}).host, "root", "secret")
    assert not res.ok and not res.rejected and "permiso" in res.error
    res = openwrt.poll(FakeAp(IWINFO, path="/other").host, "root", "secret")
    assert not res.ok and "ubus" in res.error


def test_parse_hosts():
    assert openwrt.parse_hosts("10.0.0.5-7, 10.0.0.9\n10.0.0.5") == ["10.0.0.5", "10.0.0.6", "10.0.0.7", "10.0.0.9"]
    for bad in ("ap1", "10.0.0.9-5", "10.0.0.0-10.0.9.0", "10.0.0.5-300"):
        with pytest.raises(ValueError):
            openwrt.parse_hosts(bad)


@pytest.fixture()
def lan(app, monkeypatch):
    """A router, a switch with SNMP and two OpenWrt APs. ``state`` says what each source sees."""
    from app.discovery import engine, local_scan, snmp as snmp_mod, unifi
    from app.models import AccessPoint, Device, Setting, db
    from app.routes.devices import add_address
    state = {"aps": {}, "unifi": SourceResult("unifi", skipped=True), "polled": [],
             "ports": {"1": {R}, "5": {AP1, PHONE, LAPTOP}, "6": {AP2}}}
    monkeypatch.setattr(local_scan, "scan", lambda *a, **k: SourceResult("arp", skipped=True))
    monkeypatch.setattr(unifi, "fetch", lambda *a, **k: state["unifi"])
    monkeypatch.setattr(snmp_mod, "poll", lambda host, cred, mac: SwitchTable(mac=mac, ports=state["ports"], credential=cred))

    def poll(host, user, password):
        state["polled"].append((host, user, password))
        return state["aps"].get(host) or ApResult(False, "no responde")
    monkeypatch.setattr(openwrt, "poll", poll)
    Setting.set("rdns_enabled", "false")
    Setting.set("snmp_default_community", "public")
    Setting.set("openwrt_password", "shared")
    db.session.add_all([AccessPoint(host="10.0.0.21"), AccessPoint(host="10.0.0.22")])
    db.session.add_all([Device(mac_address=R, role="router"), Device(mac_address=SW, role="switch", management_ip="10.0.0.2")])
    for mac, ip in ((AP1, "10.0.0.21"), (AP2, "10.0.0.22")):
        d = Device(mac_address=mac)
        db.session.add(d)
        db.session.flush()
        add_address(d, ip, "arp")
    db.session.commit()

    def run():
        log = json.loads(engine.run_discovery().log)["wifi"]
        return log, {d.mac_address: d for d in Device.query.all()}
    state["run"] = run
    return state


def test_wifi_client_follows_its_ap_and_then_the_cable(lan):
    lan["aps"] = {"10.0.0.21": ApResult(clients=[Client(PHONE, "Casa", "5 GHz", -58), Client("02:00:00:00:00:99")]),
                  "10.0.0.22": ApResult()}
    log, d = lan["run"]()
    assert d[AP1].role == "ap" and d[AP1].parent.mac_address == SW and d[AP1].parent_port == "5"
    phone = d[PHONE]
    assert (phone.parent.mac_address, phone.parent_port, phone.parent_source) == (AP1, "Casa · 5 GHz", "wifi")
    assert phone.wifi_signal == -58
    assert d[LAPTOP].parent.mac_address == SW                 # not on Wi-Fi: stays on the switch port
    assert "02:00:00:00:00:99" not in d and log["aps"]["10.0.0.21"]["unknown"] == 1

    # It roams. The first AP still lists it, but has not heard it for a while.
    lan["aps"]["10.0.0.21"].clients[0].inactive = 200_000
    lan["aps"]["10.0.0.22"].clients.append(Client(PHONE, "Casa", "2,4 GHz", -70, 10))
    assert lan["run"]()[1][PHONE].parent.mac_address == AP2

    # The AP does not answer: nothing moves.
    lan["aps"] = {}
    _, d = lan["run"]()
    assert d[PHONE].parent.mac_address == AP2 and d[PHONE].parent_source == "wifi"

    # It leaves the house: it stays under its last AP.
    lan["aps"] = {"10.0.0.21": ApResult(), "10.0.0.22": ApResult()}
    lan["ports"] = {"1": {R}, "5": {AP1}, "6": {AP2}}
    _, d = lan["run"]()
    assert d[PHONE].parent.mac_address == AP2 and d[PHONE].parent_source == "wifi-last" and d[PHONE].wifi_signal is None

    # It comes back on a cable.
    lan["ports"] = {"1": {R}, "5": {AP1}, "6": {AP2}, "7": {PHONE}}
    _, d = lan["run"]()
    assert (d[PHONE].parent.mac_address, d[PHONE].parent_port, d[PHONE].parent_source) == (SW, "7", "snmp")


def test_unifi_wifi_client_hangs_from_its_ap_not_from_the_switch(lan):
    lan["ports"] = {"1": {R}, "8": {U7, PHONE}}
    lan["aps"] = {"10.0.0.21": ApResult(clients=[Client(PHONE, "Casa", "5 GHz", -80, 200_000)]), "10.0.0.22": ApResult()}
    lan["unifi"] = SourceResult("unifi", observations=[
        Observation(mac=U7, source="unifi", role="ap", online=True),
        Observation(mac=PHONE, source="unifi", online=True, parent_mac=U7, parent_port="Casa · 6 GHz", wifi=True, wifi_signal=-51)])
    for _ in range(2):
        _, d = lan["run"]()
        assert (d[PHONE].parent.mac_address, d[PHONE].parent_source, d[PHONE].wifi_signal) == (U7, "wifi", -51)
        assert d[U7].parent.mac_address == SW


def test_each_access_point_has_its_own_login_and_can_be_changed(app, lan):
    client = app.test_client()
    rows = client.get("/api/access-points").json["data"]
    assert [(r["host"], r["device"]["mac_address"]) for r in rows] == [("10.0.0.21", AP1), ("10.0.0.22", AP2)]
    ap1, ap2 = (f"/api/access-points/{r['id']}" for r in rows)
    saved = client.put(ap2, json={"username": "hub", "password": "own"}).json["data"]
    assert saved["has_password"] and "password" not in saved
    lan["aps"] = {"10.0.0.21": ApResult(False, "usuario o contraseña incorrectos", rejected=True), "10.0.0.22": ApResult()}
    lan["run"]()
    assert sorted(lan["polled"]) == [("10.0.0.21", "root", "shared"), ("10.0.0.22", "hub", "own")]
    lan["polled"].clear()
    log, _ = lan["run"]()                                      # a refused login is not repeated
    assert [p[0] for p in lan["polled"]] == ["10.0.0.22"] and not log["ok"]
    for url, body in ((ap1, {"password": "new"}), ("/api/discovery/settings", {"openwrt_password": "other"})):
        assert client.put(url, json=body).status_code == 200   # saved again: tried again
        lan["polled"].clear()
        lan["run"]()
        assert ("10.0.0.21", "root", "new") in lan["polled"]
    assert not client.put(ap2, json={"username": "", "password": ""}).json["data"]["has_password"]

    # add, change the address, remove
    assert client.post("/api/access-points", json={"hosts": "ap1"}).status_code == 400
    assert client.post("/api/access-points", json={"hosts": "10.0.0.22-23"}).status_code == 409
    new = client.post("/api/access-points", json={"hosts": "10.0.0.77", "password": "x"}).json["data"][0]
    assert new["device"] is None                               # its login is kept until it shows up
    assert client.put(ap1, json={"host": "10.0.0.22"}).status_code == 409
    assert client.put(ap1, json={"host": "10.0.0.78"}).json["data"]["host"] == "10.0.0.78"
    assert client.delete(ap2).status_code == 200
    log, _ = lan["run"]()
    assert set(log["aps"]) == {"10.0.0.77", "10.0.0.78"} and "no se ha visto" in log["aps"]["10.0.0.77"]["error"]
    assert "openwrt_password" not in client.get("/api/discovery/settings").json["data"]


def test_delete_device(app, lan):
    from app.discovery import engine
    from app.models import Device, VirtNode, VirtSource, db
    lan["aps"] = {"10.0.0.21": ApResult(clients=[Client(PHONE, "Casa", "5 GHz", -58)]), "10.0.0.22": ApResult()}
    _, d = lan["run"]()
    source = VirtSource(kind="docker", name="x", url="http://x")
    db.session.add(source)
    db.session.flush()
    node = VirtNode(source_id=source.id, key="k", kind="lxc", name="n", device_id=d[AP1].id, device_match="mac")
    db.session.add(node)
    db.session.commit()
    client, url = app.test_client(), f"/api/devices/{d[AP1].id}"
    with engine._run_lock:
        assert client.delete(url).status_code == 409           # not in the middle of a run
    assert client.delete(url).status_code == 200
    db.session.expire_all()
    phone = Device.query.filter_by(mac_address=PHONE).one()
    assert (phone.parent_id, phone.parent_port, phone.parent_source, node.device_id) == (None, None, None, None)
    assert client.get(url).status_code == 404
    _, d = lan["run"]()                                        # still in the switch table: found again
    assert d[AP1].parent.mac_address == SW


def test_migration_keeps_the_access_points_already_configured(tmp_path):
    import sqlite3
    import subprocess
    path = tmp_path / "m.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{path}"}

    def alembic(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], cwd=os.path.dirname(os.path.dirname(__file__)),
                       env=env, check=True, capture_output=True)
    alembic("upgrade", "014_add_wifi_signal")
    db = sqlite3.connect(path)
    db.execute("INSERT INTO settings (key, value) VALUES ('openwrt_aps', '10.0.0.5-6, 10.0.0.9'), ('openwrt_password', 'shared')")
    db.execute("INSERT INTO devices (mac_address, role, management_ip, web_driver, web_user, web_password, parent_locked, online, "
               "created_at, updated_at) VALUES (?, 'ap', '10.0.0.6', 'openwrt', 'hub', 'own', 0, 1, '2026-12-24', '2026-12-24')", (AP1,))
    db.commit()
    alembic("upgrade", "head")
    rows = db.execute("SELECT host, username, password FROM access_points ORDER BY id").fetchall()
    assert rows == [("10.0.0.5", None, None), ("10.0.0.6", "hub", "own"), ("10.0.0.9", None, None)]
    assert db.execute("SELECT web_driver, web_password FROM devices").fetchall() == [(None, None)]
    assert db.execute("SELECT key FROM settings").fetchall() == [("openwrt_password",)]
    db.close()


def test_devices_not_seen_for_a_month_are_forgotten(app, lan):
    from datetime import datetime, timedelta, timezone
    from app.models import Device, Setting, db
    lan["aps"] = {"10.0.0.21": ApResult(), "10.0.0.22": ApResult()}
    lan["run"]()
    ago = lambda days: datetime.now(timezone.utc) - timedelta(days=days)
    sw = Device.query.filter_by(mac_address=SW).one()
    mac = "02:00:00:00:00:{:02x}".format
    db.session.add_all([
        Device(mac_address=mac(1), last_seen=ago(31)),                      # the only one to go
        Device(mac_address=mac(2), last_seen=ago(29)),
        Device(mac_address=mac(3), last_seen=ago(90), alias="Portátil viejo"),
        Device(mac_address=mac(4), last_seen=ago(90), parent_id=sw.id, parent_source="manual", parent_locked=True),
        Device(mac_address=mac(5), last_seen=ago(90), role="ap"),
        Device(mac_address=mac(6), last_seen=ago(90), notes="en el trastero"),
        Device(mac_address=mac(7), last_seen=ago(90)),                      # still has a DHCP lease
    ])
    db.session.commit()
    lease = Observation(mac=mac(7), source="technitium")
    known = lambda: {i for i in range(1, 8) if Device.query.filter_by(mac_address=mac(i)).first()}

    lan["unifi"] = SourceResult("unifi", observations=[lease])              # nobody online: the scan is broken
    lan["run"]()
    assert known() == {1, 2, 3, 4, 5, 6, 7}
    lan["unifi"] = SourceResult("unifi", observations=[lease, Observation(mac=R, source="unifi", online=True)])
    Setting.set("forget_after_days", "0")
    lan["run"]()
    assert known() == {1, 2, 3, 4, 5, 6, 7}
    Setting.set("forget_after_days", "30")
    lan["run"]()
    assert known() == {2, 3, 4, 5, 6, 7}
