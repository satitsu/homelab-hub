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
    from app.models import Device, Setting, db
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
    Setting.set("openwrt_aps", "10.0.0.21-22")
    Setting.set("openwrt_password", "shared")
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


def test_logins_and_list_changes(app, lan):
    from app.models import Device, db
    client = app.test_client()
    ap2 = Device.query.filter_by(mac_address=AP2).one().id
    assert client.put(f"/api/devices/{ap2}", json={"web_password": "own"}).status_code == 200
    lan["aps"] = {"10.0.0.21": ApResult(False, "usuario o contraseña incorrectos", rejected=True), "10.0.0.22": ApResult()}
    lan["run"]()
    assert sorted(lan["polled"]) == [("10.0.0.21", "root", "shared"), ("10.0.0.22", "root", "own")]
    lan["polled"].clear()
    log, _ = lan["run"]()                                      # a refused login is not repeated
    assert [p[0] for p in lan["polled"]] == ["10.0.0.22"] and not log["ok"]
    assert client.put("/api/discovery/settings", json={"openwrt_password": "new"}).status_code == 200
    lan["polled"].clear()
    lan["run"]()
    assert ("10.0.0.21", "root", "new") in lan["polled"]

    assert client.put("/api/discovery/settings", json={"openwrt_aps": "ap1"}).status_code == 400
    assert client.put("/api/discovery/settings", json={"openwrt_aps": "10.0.0.22 10.0.0.77"}).status_code == 200
    log, d = lan["run"]()
    assert d[AP1].web_driver is None and "no se ha visto" in log["aps"]["10.0.0.77"]["error"]
    assert "openwrt_password" not in client.get("/api/discovery/settings").json["data"]
