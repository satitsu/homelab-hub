"""Run with: cd backend && python -m pytest tests"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.discovery import topology  # noqa: E402
from app.discovery.observation import SourceResult  # noqa: E402
from app.discovery.snmp import SwitchTable  # noqa: E402

R = "aa:00:00:00:00:01"      # router
S1 = "aa:00:00:00:00:11"     # core switch (Mikrotik), uplink ether1 to router
S2 = "aa:00:00:00:00:12"     # access switch on S1 ether8, no LLDP
NAS = "00:11:32:00:00:01"
PC = "00:11:22:00:00:02"
TV = "00:11:22:00:00:03"


def test_topology_from_forwarding_tables():
    s1 = SwitchTable(mac=S1, ports={"ether1": {R}, "ether5": {NAS}, "ether8": {S2, PC, TV}})
    s2 = SwitchTable(mac=S2, ports={"g1": {R, S1, NAS}, "g3": {PC}, "g4": {TV}})
    result = topology.infer([s1, s2], {R})
    assert result[S2] == (S1, "ether8")
    assert result[NAS] == (S1, "ether5")
    assert result[PC] == (S2, "g3")
    assert result[TV] == (S2, "g4")
    assert R not in result


def test_topology_prefers_lldp_for_switches():
    s1 = SwitchTable(mac=S1, ports={"ether1": {R}, "ether8": {S2}},
                     lldp=[("ether1", R, "port4", "ucg"), ("ether8", S2, "g1", "sw2")])
    s2 = SwitchTable(mac=S2, ports={"g1": {R, S1}})
    result = topology.infer([s1, s2], {R})
    assert result[S1] == (R, "port4")
    assert result[S2] == (S1, "ether8")


class _Fake(BaseHTTPRequestHandler):
    routes: dict = {}

    def do_GET(self):  # noqa: N802
        for prefix, body in self.routes.items():
            if self.path.startswith(prefix):
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)
                return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture()
def fake_server():
    server = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    from app import config
    monkeypatch.setattr(config.Config, "SQLALCHEMY_DATABASE_URI", f"sqlite:///{tmp_path}/t.db")
    from app import create_app
    return create_app()


def test_engine_merges_sources_with_priority(app, fake_server, monkeypatch):
    _Fake.routes = {
        "/api/dhcp/leases/list": {"status": "ok", "response": {"leases": [
            {"hardwareAddress": "00-11-32-00-00-01", "address": "10.10.9.20", "hostName": "ds920.lan"},
        ]}},
        "/proxy/network/api/s/default/stat/device": {"data": [
            {"mac": R, "ip": "10.10.9.254", "type": "udm", "name": "UCG Fiber", "state": 1},
        ]},
        "/proxy/network/api/s/default/stat/sta": {"data": [
            {"mac": NAS, "ip": "10.10.9.20", "hostname": "Synology-NAS", "is_wired": True,
             "sw_mac": R, "sw_port": 3, "ipv6_addresses": ["2001:db8::20"]},
        ]},
    }
    from app.discovery import engine, local_scan
    from app.models import Device, Setting, db
    monkeypatch.setattr(local_scan, "scan", lambda *a, **k: SourceResult("arp", skipped=True))
    with app.app_context():
        for k, v in {"technitium_url": fake_server, "technitium_token": "t", "unifi_url": fake_server,
                     "unifi_api_key": "k", "rdns_enabled": "false"}.items():
            Setting.set(k, v)
        db.session.commit()
        run = engine.run_discovery()
        assert run.status == "ok", run.log
        nas = Device.query.filter_by(mac_address=NAS).one()
        router = Device.query.filter_by(mac_address=R).one()
        assert nas.hostname == "ds920"              # Technitium beats UniFi
        assert nas.hostname_source == "technitium"
        assert nas.ipv6() == ["2001:db8::20"]
        assert router.role == "router"
        assert nas.parent_id == router.id and nas.parent_port == "3"
        assert nas.online
        # Second run must not duplicate anything.
        engine.run_discovery()
        assert Device.query.count() == 2
        assert len(nas.addresses) == 2


def test_clean_hostname_drops_addresses():
    from app.discovery.enrich import clean_hostname
    assert clean_hostname("10.10.9.45") is None
    assert clean_hostname("10-10-9-45.lan") is None
    assert clean_hostname("45.9.10.10.in-addr.arpa") is None
    assert clean_hostname("10") is None
    assert clean_hostname("ds920.lan") == "ds920"
    assert clean_hostname("Mr. Robot", short=False) == "Mr. Robot"


def test_snmp_tries_default_communities_in_order(app, monkeypatch):
    from app.discovery import engine, local_scan, snmp as snmp_mod
    from app.models import Device, Setting, db
    tried = []

    def fake_poll(host, cred, mac):
        tried.append(cred.community or cred.user)
        if cred.user == "admin":
            return SwitchTable(mac=mac, sysname="sw1", ports={"1": {NAS}}, credential=cred)
        return SwitchTable(mac=mac, ok=False, error="timeout")

    monkeypatch.setattr(local_scan, "scan", lambda *a, **k: SourceResult("arp", skipped=True))
    monkeypatch.setattr(snmp_mod, "poll", fake_poll)
    with app.app_context():
        Setting.set("snmp_default_community", "mine, public")
        Setting.set("snmp_v3_defaults", "monitor:pass1\nadmin:secret12:privkey12")
        Setting.set("rdns_enabled", "false")
        db.session.add(Device(mac_address=S1, role="switch", management_ip="10.0.0.2"))
        db.session.commit()
        run = engine.run_discovery()
        assert tried == ["mine", "public", "monitor", "admin"]
        status = json.loads(run.log)["snmp"]["switches"]
        assert list(status.values())[0]["login"] == "usuario admin, 4 de 4"


def test_snmpv3_login_detects_protocols(monkeypatch):
    from app.discovery import snmp as snmp_mod
    cred = snmp_mod.parse_v3_list("admin:authpass1:privpass1")[0]
    assert cred.args()[:6] == ["-v", "3", "-u", "admin", "-l", "authPriv"]
    calls = []

    def fake_run(cmd, timeout):
        a, x = cmd[cmd.index("-a") + 1], cmd[cmd.index("-x") + 1]
        calls.append((a, x))
        if (a, x) == ("MD5", "DES"):
            return '.1.3.6.1.2.1.1.5.0 = STRING: "netgear-gs308"', ""
        return "", "snmpget: Authentication failure (incorrect password, community or key)"

    monkeypatch.setattr(snmp_mod, "_run", fake_run)
    found, sysname, error = snmp_mod.login("10.0.0.2", cred)
    assert sysname == "netgear-gs308" and error is None
    assert (found.auth_proto, found.priv_proto) == ("MD5", "DES")
    assert calls == [("SHA", "AES"), ("SHA", "DES"), ("MD5", "AES"), ("MD5", "DES")]

    # A host that does not answer is not retried with every combination.
    calls.clear()
    monkeypatch.setattr(snmp_mod, "_run", lambda cmd, t: (calls.append(1), ("", "Timeout: No Response from 10.0.0.2"))[1])
    assert snmp_mod.login("10.0.0.2", cred)[0] is None and len(calls) == 1


def test_duplicate_router_is_folded(app):
    from app.discovery.engine import merge_duplicate_routers
    from app.models import Device, db
    from app.routes.devices import add_address
    with app.app_context():
        a = Device(mac_address=R, role="router", hostname="ucg"); b = Device(mac_address="aa:00:00:00:00:02", role="router", hostname="ucg")
        db.session.add_all([a, b]); db.session.flush()
        child = Device(mac_address=NAS, role="host", parent_id=b.id); db.session.add(child)
        x = Device(mac_address=PC, role="host", parent_id=b.id); db.session.add(x)
        y = Device(mac_address=TV, role="host", parent_id=a.id); db.session.add(y)
        db.session.flush()
        # b has more children, so b is kept and a folds into it
        assert merge_duplicate_routers() == 1
        assert a.role == "host" and a.parent_id == b.id and y.parent_id == b.id


def test_device_on_router_port_hangs_from_router():
    from app.discovery.topology import above_switches, infer
    WAN, LAN = "aa:00:00:00:00:60", "aa:00:00:00:00:65"   # router seen by switches under its LAN MAC
    s1 = SwitchTable(mac=S1, ports={"ether1": {LAN, NAS, PC}, "ether2": {TV}})
    s2 = SwitchTable(mac=S2, ports={"0/5": {LAN, NAS, S1, TV}, "0/1": {PC}})
    routers = {WAN, LAN}
    placed = infer([s1, s2], routers)
    assert NAS not in placed                      # only ever seen on uplinks
    assert placed[PC] == (S2, "0/1") and placed[TV] == (S1, "ether2")
    assert above_switches([s1, s2], routers, placed) == {NAS}


def test_router_fold_keeps_lan_entry_and_fixes_old_fold(app):
    from app.discovery.engine import merge_duplicate_routers, router_macs
    from app.models import Device, db
    from app.routes.devices import add_address
    with app.app_context():
        lan = Device(mac_address="aa:00:00:00:00:65", role="router", hostname="ucg")
        wan = Device(mac_address="aa:00:00:00:00:60", role="router", hostname="ucg")
        db.session.add_all([lan, wan]); db.session.flush()
        add_address(lan, "10.10.8.1", "arp"); add_address(wan, "79.116.1.1", "unifi")
        for mac in (NAS, PC):
            db.session.add(Device(mac_address=mac, role="host", parent_id=wan.id))
        # an earlier version kept the WAN entry (more children) and folded the LAN one
        lan.role, lan.parent_id, lan.parent_port = "host", wan.id, "misma máquina"
        db.session.flush()
        merge_duplicate_routers()
        assert lan.role == "router" and lan.parent_id is None
        assert wan.role == "host" and wan.parent_id == lan.id
        assert all(d.parent_id == lan.id for d in Device.query.filter(Device.mac_address.in_([NAS, PC])))
        assert router_macs() == {lan.mac_address, wan.mac_address}


def test_run_moves_router_port_device_off_switch(app, monkeypatch):
    from app.discovery import engine, local_scan, snmp as snmp_mod
    from app.models import Device, Setting, db
    monkeypatch.setattr(local_scan, "scan", lambda *a, **k: SourceResult("arp", skipped=True))
    monkeypatch.setattr(snmp_mod, "poll", lambda host, cred, mac: SwitchTable(
        mac=mac, sysname="sw1", ports={"ether1": {R, NAS}, "ether2": {PC}}, credential=cred))
    with app.app_context():
        Setting.set("snmp_default_community", "public")
        Setting.set("rdns_enabled", "false")
        router = Device(mac_address=R, role="router")
        sw = Device(mac_address=S1, role="switch", management_ip="10.0.0.2")
        db.session.add_all([router, sw]); db.session.flush()
        nas = Device(mac_address=NAS, role="host", parent_id=sw.id, parent_port="ether1", parent_source="snmp")
        db.session.add(nas); db.session.commit()
        engine.run_discovery()
        assert (nas.parent_id, nas.parent_source) == (router.id, "fdb")
        assert Device.query.filter_by(mac_address=PC).one().parent_id == sw.id


def test_devices_behind_switch_without_mac_table(app, monkeypatch):
    """S2 has no readable table: what shares its port on S1 hangs from it, without a port."""
    from app.discovery import engine, local_scan, snmp as snmp_mod
    from app.models import Device, Setting, db
    monkeypatch.setattr(local_scan, "scan", lambda *a, **k: SourceResult("arp", skipped=True))
    monkeypatch.setattr(snmp_mod, "poll", lambda host, cred, mac: SwitchTable(
        mac=mac, ok=host == "10.0.0.2", ports={"ether1": {R}, "ether5": {NAS}, "ether8": {S2, PC, TV}},
        credential=cred))
    with app.app_context():
        Setting.set("snmp_default_community", "public")
        Setting.set("rdns_enabled", "false")
        s1 = Device(mac_address=S1, role="switch", management_ip="10.0.0.2")
        s2 = Device(mac_address=S2, role="switch", management_ip="10.0.0.3", web_driver="none")
        db.session.add_all([Device(mac_address=R, role="router"), s1, s2]); db.session.flush()
        tv = Device(mac_address=TV, role="host", parent_id=s1.id, parent_port="x", parent_source="manual",
                    parent_locked=True)
        db.session.add(tv); db.session.commit()
        for _ in range(2):  # stable from one run to the next
            engine.run_discovery()
            pc = Device.query.filter_by(mac_address=PC).one()
            assert (pc.parent_id, pc.parent_port, pc.parent_source) == (s2.id, None, "fdb")
            assert (s2.parent_id, s2.parent_port) == (s1.id, "ether8")
            assert Device.query.filter_by(mac_address=NAS).one().parent_id == s1.id
            assert tv.parent_id == s1.id      # placed by hand: not touched
        # Two unreadable switches on the same port: no way to tell, so nothing moves.
        db.session.add(Device(mac_address="aa:00:00:00:00:13", role="switch", parent_id=s1.id,
                              parent_port="ether8", parent_source="snmp"))
        db.session.commit()
        engine.run_discovery()
        assert pc.parent_id == s1.id


class _FakeTenda(BaseHTTPRequestHandler):
    """The requests a TEG2208D answers, two MACs per page."""
    calls: list = []
    macs = [("1", R), ("1", NAS), ("3", PC), ("4", TV)]

    def _send(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        if self.path == "/goform/userLogin" and body["errCode"] == "0":
            self.send_header("Set-Cookie", "session=abc; path=/")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):  # noqa: N802
        self.calls.append(self.path)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self._send({"errCode": "0" if body == {"username": "admin", "password": "YVJi"} else "101"})

    def do_GET(self):  # noqa: N802
        self.calls.append(self.path)
        if "session=abc" not in (self.headers.get("Cookie") or ""):
            return self._send({"errCode": "timeout"})
        if self.path == "/goform/loginout":
            return self._send({"errCode": "0"})
        start = int(self.path.split("index=")[1]) * 2
        self._send({"list": [{"mac": m.upper().replace(":", "-"), "vlan": "1", "port": p, "type": "dynamic"}
                             for p, m in self.macs[start:start + 2]]})

    def log_message(self, *args):
        pass


@pytest.fixture()
def fake_tenda():
    _FakeTenda.calls = []
    server = HTTPServer(("127.0.0.1", 0), _FakeTenda)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"127.0.0.1:{server.server_port}"
    server.shutdown()


def test_tenda_mac_table_is_read_from_its_web(app, fake_tenda, monkeypatch):
    from app.discovery import engine, local_scan
    from app.models import Device, Setting, db
    monkeypatch.setattr(local_scan, "scan", lambda *a, **k: SourceResult("arp", skipped=True))
    with app.app_context():
        Setting.set("rdns_enabled", "false")
        sw = Device(mac_address=S1, role="switch", management_ip=fake_tenda, web_driver="tenda", web_password="abc")
        db.session.add_all([Device(mac_address=R, role="router"), sw]); db.session.commit()
        run = engine.run_discovery()
        assert list(json.loads(run.log)["snmp"]["switches"].values())[0]["ok"], run.log
        pc = Device.query.filter_by(mac_address=PC).one()
        assert (pc.parent_id, pc.parent_port, pc.parent_source) == (sw.id, "3", "web")
        assert _FakeTenda.calls[0] == "/goform/userLogin" and _FakeTenda.calls[-1] == "/goform/loginout"
        assert sw.to_dict()["has_web_password"] and "web_password" not in sw.to_dict()


def test_tenda_rejected_login_is_not_retried(app, fake_tenda, monkeypatch):
    from app.discovery import engine, local_scan
    from app.models import Device, Setting, db
    monkeypatch.setattr(local_scan, "scan", lambda *a, **k: SourceResult("arp", skipped=True))
    with app.app_context():
        Setting.set("rdns_enabled", "false")
        sw = Device(mac_address=S1, role="switch", management_ip=fake_tenda, web_driver="tenda", web_password="bad")
        db.session.add(sw); db.session.commit()
        engine.run_discovery(); engine.run_discovery()
        assert _FakeTenda.calls == ["/goform/userLogin"]
        assert "incorrectos" in sw.web_login_error
        client = app.test_client()
        assert client.put(f"/api/devices/{sw.id}", json={"web_password": "abc"}).status_code == 200
        engine.run_discovery()
        assert sw.web_login_error is None and _FakeTenda.calls[-1] == "/goform/loginout"


def test_cudy_mac_table_is_read_page_by_page(monkeypatch):
    from app.discovery import webswitch
    macs = [f"00:11:22:00:01:{i:02X}" for i in range(12)]
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "null")
            calls.append((self.path, body))
            logged_in = ("X-CSRF-Token", "tok") in self.headers.items() and self.headers.get("Cookie") == "token=tok"
            if self.path == "/login.cgi":
                answer = [0, "tok"] if body == ["admin", "p%40ss"] else [85]
            elif not logged_in:
                answer = -1
            elif self.path == "/mac_get.cgi":
                page, size = body
                answer = [len(macs)] + [[m, 1, 9 if i else 3, 1]
                                        for i, m in enumerate(macs)][(page - 1) * size:page * size]
            else:
                answer = 0
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host = f"127.0.0.1:{server.server_port}"
    try:
        table = webswitch.poll("cudy", host, "admin", "p@ss", S1)
        assert table.ok, table.error
        assert table.ports["3"] == {macs[0].lower()} and len(table.ports["9"]) == 11
        assert [b for p, b in calls if p == "/mac_get.cgi"] == [[1, 5], [2, 5], [3, 5]]
        assert calls[-1] == ("/logout.cgi", None)
        with pytest.raises(webswitch.LoginRejected):
            webswitch.poll("cudy", host, "admin", "bad", S1)
    finally:
        server.shutdown()


def test_lldp_to_router_wan_mac_hangs_from_lan_router(app, monkeypatch):
    from app.discovery import engine, local_scan, snmp as snmp_mod
    from app.models import Device, Setting, db
    from app.routes.devices import add_address
    WAN, LAN = "aa:00:00:00:00:60", "aa:00:00:00:00:65"
    monkeypatch.setattr(local_scan, "scan", lambda *a, **k: SourceResult("arp", skipped=True))
    # The switch's LLDP neighbour is the router's chassis (WAN) MAC; its FDB sees the LAN MAC.
    monkeypatch.setattr(snmp_mod, "poll", lambda host, cred, mac: SwitchTable(
        mac=mac, sysname="mikrotik", ports={"sfp1": {LAN}, "ether2": {PC}},
        lldp=[("sfp1", WAN, "port 3", "UCG Fiber")], credential=cred))
    with app.app_context():
        Setting.set("snmp_default_community", "public")
        Setting.set("rdns_enabled", "false")
        lan = Device(mac_address=LAN, role="router", hostname="ucg")
        wan = Device(mac_address=WAN, role="router", hostname="ucg")
        sw = Device(mac_address=S1, role="switch", management_ip="10.0.0.2")
        db.session.add_all([lan, wan, sw]); db.session.flush()
        add_address(lan, "10.10.8.1", "arp"); add_address(wan, "79.116.1.1", "unifi")
        db.session.commit()
        engine.run_discovery()
        assert sw.parent_id == lan.id
        assert wan.role == "host" and wan.parent_id == lan.id


@pytest.mark.parametrize("hashed", [False, True])
def test_cudy_gs_mac_table(hashed):
    import hashlib
    from urllib.parse import parse_qs
    from app.discovery import webswitch
    macs = [f"0011220002{i:02x}" for i in range(70)]     # 5 batches: more than one page of 4
    batches = [macs[i:i + 16] for i in range(0, 70, 16)]
    good = hashlib.sha256(b"secret").hexdigest() if hashed else "secret"
    login_page = 'var logonInfo = new Array(%d, 0, 0); action="logon.cgi" ' + ("sha256.min.js" if hashed else "")
    calls, state = [], {"pending": 0, "next": 0}

    class Handler(BaseHTTPRequestHandler):
        def out(self, text, cookie=False):
            self.send_response(200)
            if cookie:
                self.send_header("Set-Cookie", "Cookies=abc; path=/")
            self.end_headers()
            self.wfile.write(text.encode())

        def do_POST(self):  # noqa: N802
            calls.append(self.path)
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            ok = form["username"] == ["admin"] and form["password"] == [good]
            self.out("<script>location='homepage.html'</script>" if ok else login_page % 1, cookie=ok)

        def do_GET(self):  # noqa: N802
            calls.append(self.path)
            if self.path == "/index.html" or "Cookies=abc" not in (self.headers.get("Cookie") or ""):
                return self.out(login_page % 0)
            if self.path == "/homepage.html":
                return self.out("<frameset>")
            if self.path.startswith("/freshdynamicmac.cgi"):
                state["pending"] = 1
                if "firstreq=1" in self.path:
                    state["next"] = 0
                return self.out("1;0;\n;")
            if self.path.startswith("/logout.cgi"):
                return self.out("")
            if state["pending"]:                    # each batch takes a couple of polls
                state["pending"] = 0
                return self.out("2;0;\n;")
            n = state["next"]
            state["next"], state["pending"] = n + 1, 1
            code = (5 if n == 0 else 7) if n == len(batches) - 1 else (4 if n == 0 else 6)
            port = "0x1000000" if n else "0x2"
            self.out(f"{code};{len(batches[n])};\n" + "".join(f"1,{m},{port},300;\n" for m in batches[n]))

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host = f"127.0.0.1:{server.server_port}"
    try:
        table = webswitch.poll("cudy_gs", host, "admin", "secret", S1)
        assert table.ok, table.error
        assert {p: len(m) for p, m in table.ports.items()} == {"1": 16, "24": 54}
        assert calls.count("/freshdynamicmac.cgi?firstreq=1&times=4") == 1
        assert calls.count("/freshdynamicmac.cgi?firstreq=0&times=4") == 1
        assert calls[-1] == "/logout.cgi?Cookies=abc"
        with pytest.raises(webswitch.LoginRejected):
            webswitch.poll("cudy_gs", host, "admin", "bad", S1)
    finally:
        server.shutdown()
