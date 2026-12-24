"""Virtualization sources against fake Proxmox, Synology, Unraid, Docker and Portainer servers."""
import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

LXC_MAC, VM_MAC, OFF_MAC = "bc:24:11:00:00:01", "bc:24:11:00:00:02", "bc:24:11:00:00:03"


@pytest.fixture()
def app(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config.Config, "SQLALCHEMY_DATABASE_URI", f"sqlite:///{tmp_path}/t.db")
    from app import create_app
    app = create_app()
    with app.app_context():
        yield app


@pytest.fixture()
def serve():
    """serve(handler) -> base URL. handler(method, path, headers, body) -> (status, json)."""
    servers = []

    def start(handler):
        class Fake(BaseHTTPRequestHandler):
            def _answer(self):
                size = int(self.headers.get("Content-Length") or 0)
                status, body = handler(self.command, self.path, self.headers, self.rfile.read(size).decode())
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", body)
                    body = {}
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            do_GET = do_POST = _answer  # noqa: N815

            def log_message(self, *args):
                pass

        server = HTTPServer(("0.0.0.0", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for s in servers:
        s.shutdown()


def add(client, **data):
    res = client.post("/api/virt/sources", json=data)
    assert res.status_code == 201, res.json
    sid = res.json["data"]["id"]
    return sid, client.post(f"/api/virt/sources/{sid}/run").json["data"]


def nodes(client, q=""):
    return {r["name"]: r for r in client.get(f"/api/virt/nodes?q={q}").json["data"]}


def container(name, cid, **extra):
    return {"Id": cid, "Names": [f"/{name}"], "Image": f"{name}:latest", "State": "running", "Status": "Up 2 hours",
            "Labels": {}, "HostConfig": {"NetworkMode": "bridge"}, "Ports": [],
            "NetworkSettings": {"Networks": {"bridge": {"IPAddress": "172.17.0.2", "GlobalIPv6Address": "",
                                                        "MacAddress": "02:42:ac:11:00:02"}}}, **extra}


def proxmox_routes():
    n = "/api2/json/nodes/pve1"
    return {
        "/api2/json/cluster/resources": [
            {"type": "node", "node": "pve1", "status": "online", "maxcpu": 8, "maxmem": 1024},
            {"type": "node", "node": "pve2", "status": "offline"},
            {"type": "lxc", "node": "pve1", "vmid": 8800, "name": "homelab", "status": "running"},
            {"type": "lxc", "node": "pve1", "vmid": 101, "name": "nginx-oci", "status": "stopped"},
            {"type": "qemu", "node": "pve1", "vmid": 200, "name": "haos", "status": "running"},
            {"type": "qemu", "node": "pve2", "vmid": 201, "name": "lost", "status": "unknown"},
            {"type": "qemu", "node": "pve1", "vmid": 900, "name": "template", "status": "stopped", "template": 1},
            {"type": "storage", "node": "pve1", "storage": "local"},
        ],
        "/api2/json/cluster/status": [{"type": "cluster", "name": "c"}, {"type": "node", "name": "pve1", "ip": "10.0.0.21"}],
        f"{n}/lxc/8800/config": {"ostype": "debian", "net0": f"name=eth0,bridge=vmbr0,hwaddr={LXC_MAC.upper()},ip=dhcp"},
        f"{n}/lxc/8800/interfaces": [
            {"name": "lo", "hwaddr": "00:00:00:00:00:00", "inet": "127.0.0.1/8"},
            {"name": "eth0", "hardware-address": LXC_MAC, "ip-addresses": [
                {"ip-address": "127.0.0.1", "prefix": 24}, {"ip-address": "2001:db8::5", "prefix": 64},
                {"ip-address": "fe80::1", "prefix": 64}]},
            {"name": "docker0", "hwaddr": "02:42:00:00:00:01", "inet": "172.17.0.1/16"}],
        f"{n}/lxc/101/config": {"ostype": "unmanaged", "entrypoint": "/docker-entrypoint.sh nginx", "net0": f"hwaddr={OFF_MAC}"},
        f"{n}/qemu/200/config": {"ostype": "l26", "agent": "1,fstrim_cloned_disks=1", "net0": f"virtio={VM_MAC},bridge=vmbr0"},
        f"{n}/qemu/200/agent/network-get-interfaces": {"result": [
            {"name": "enp6s18", "hardware-address": VM_MAC, "ip-addresses": [{"ip-address": "10.0.0.50", "ip-address-type": "ipv4"}]}]},
        f"{n}/qemu/200/agent/get-osinfo": {"result": {"id": "haos", "pretty-name": "Home Assistant OS 14"}},
    }


def proxmox_handler(routes, deny=()):
    def handler(method, path, headers, body):
        if headers["Authorization"] != "PVEAPIToken=hub@pve!map=s3cret":
            return 401, {}
        if any(d in path for d in deny):
            return 403, {}
        return (200, {"data": routes[path]}) if path in routes else (500, {})
    return handler


PVE = {"kind": "proxmox", "name": "Casa", "username": "hub@pve!map", "secret": "s3cret"}


def test_proxmox_cluster(app, serve):
    from app.models import db, Device
    from app.models.device import DeviceAddress
    device = Device(mac_address=VM_MAC, role="host", alias="Domótica")
    device.addresses.append(DeviceAddress(family=6, address="fd00::50", scope="ula", source="ndp"))
    db.session.add(device)
    db.session.commit()
    client = app.test_client()
    # the first address is down: the next node of the cluster answers
    sid, result = add(client, url="http://127.0.0.1:1, " + serve(proxmox_handler(proxmox_routes())), **PVE)
    assert result["last_ok"], result
    assert "secret" not in result and result["has_secret"]
    got = nodes(client)
    assert set(got) == {"pve1", "pve2", "homelab", "nginx-oci", "haos", "lost"}
    lxc = got["homelab"]
    assert (lxc["kind"], lxc["os"], lxc["parent_name"], lxc["macs"]) == ("lxc", "debian", "pve1", [LXC_MAC])
    assert lxc["ipv4"] == ["127.0.0.1"]  # neither lo nor docker0
    assert [a["address"] for a in lxc["ipv6"]] == ["2001:db8::5", "fe80::1"]
    assert (got["nginx-oci"]["kind"], got["nginx-oci"]["status"]) == ("oci", "stopped")
    vm = got["haos"]
    assert (vm["os"], vm["display_name"], vm["device_match"]) == ("haos", "Domótica", "mac")
    assert vm["ipv4"] == ["10.0.0.50"] and vm["ipv6"][0]["address"] == "fd00::50"
    assert got["lost"]["kind"] == "vm" and got["lost"]["parent_name"] == "pve2"
    # the LAN pages know it is a VM, and got its address
    lan = client.get("/api/devices").json["data"][0]
    assert lan["virt"]["kind"] == "vm" and lan["virt"]["parent_name"] == "pve1"
    assert (lan["ipv4"], lan["hostname"]) == (["10.0.0.50"], "haos")


def test_proxmox_agent_denied_and_bad_token(app, serve):
    client = app.test_client()
    url = serve(proxmox_handler(proxmox_routes(), deny=["/agent/"]))
    _, result = add(client, url=url, **PVE)
    assert result["last_ok"] and "agente" in result["last_message"]
    assert nodes(client)["haos"]["macs"] == [VM_MAC]
    _, result = add(client, url=url, **{**PVE, "secret": "bad"})
    assert not result["last_ok"] and "401" in result["last_message"]


def test_failed_read_keeps_machines_and_gone_ones_are_hidden(app, serve):
    client = app.test_client()
    routes = proxmox_routes()
    state = {"down": False}
    inner = proxmox_handler(routes)
    sid, _ = add(client, url=serve(lambda *a: (503, {}) if state["down"] else inner(*a)), **PVE)
    before = nodes(client)
    client.put(f"/api/virt/nodes/{before['homelab']['id']}", json={"alias": "Mi hub", "icon": "homarr"})
    state["down"] = True
    assert not client.post(f"/api/virt/sources/{sid}/run").json["data"]["last_ok"]
    assert set(nodes(client)) == set(before)
    state["down"] = False
    resources = routes["/api2/json/cluster/resources"]
    routes["/api2/json/cluster/resources"] = [r for r in resources if r.get("vmid") != 8800]
    client.post(f"/api/virt/sources/{sid}/run")
    assert "homelab" not in nodes(client)
    routes["/api2/json/cluster/resources"] = resources
    client.post(f"/api/virt/sources/{sid}/run")
    back = nodes(client)["homelab"]
    assert (back["display_name"], back["icon"]) == ("Mi hub", "homarr")


def docker_handler(items):
    def handler(method, path, headers, body):
        if path.startswith("/containers/json"):
            return 200, items
        return 403, {}
    return handler


def test_docker_host_hangs_from_its_lxc(app, serve):
    client = app.test_client()
    pve, _ = add(client, url=serve(proxmox_handler(proxmox_routes())), **PVE)
    plex = container("plex", "a" * 64, Ports=[
        {"IP": "0.0.0.0", "PrivatePort": 32400, "PublicPort": 32400, "Type": "tcp"},
        {"IP": "::", "PrivatePort": 32400, "PublicPort": 32400, "Type": "tcp"}],
        Labels={"com.docker.compose.project": "media"})
    url = serve(docker_handler([plex, container("old", "b" * 64, State="exited")]))
    docker, result = add(client, kind="docker", name="Docker 8800", url=url.replace("http", "tcp"))
    assert result["last_ok"], result
    got = nodes(client)
    assert "Docker 8800" not in got
    assert (got["plex"]["parent_name"], got["plex"]["host_name"], got["plex"]["stack"]) == ("homelab", "pve1", "media")
    assert got["plex"]["ports"] == [{"public": 32400, "private": 32400, "proto": "tcp"}]
    assert got["old"]["status"] == "stopped"
    tree = {n["name"]: n for n in client.get("/api/virt/tree").json["data"]}
    homelab = next(c for c in tree["pve1"]["children"] if c["name"] == "homelab")
    assert {c["name"] for c in homelab["children"]} == {"plex", "old"}
    # a second run gives the same, and without Proxmox the containers go back to their own host
    client.post(f"/api/virt/sources/{docker}/run")
    assert nodes(client)["plex"]["parent_name"] == "homelab"
    client.delete(f"/api/virt/sources/{pve}")
    assert nodes(client)["plex"]["parent_name"] == "Docker 8800"


def test_portainer_and_docker_do_not_repeat_containers(app, serve):
    client = app.test_client()
    items = [container("plex", "a" * 64)]
    add(client, kind="docker", name="NAS", url=serve(docker_handler(items)))

    def portainer(method, path, headers, body):
        if headers["X-API-Key"] != "ptr_x":
            return 401, {}
        if path == "/api/endpoints":
            return 200, [{"Id": 1, "Name": "local", "Type": 1, "URL": "unix:///var/run/docker.sock"},
                         {"Id": 2, "Name": "otro", "Type": 2, "URL": "tcp://10.0.0.77:9001"},
                         {"Id": 3, "Name": "caido", "Type": 2, "URL": "tcp://10.0.0.78:9001"},
                         {"Id": 4, "Name": "k8s", "Type": 5, "URL": ""}]
        if "/1/" in path:
            return 200, items
        return (200, [container("grafana", "c" * 64)]) if "/2/" in path else (502, {})

    _, result = add(client, kind="portainer", name="Portainer", url=serve(portainer), secret="ptr_x")
    assert result["last_ok"] and "caido" in result["last_message"]
    rows = client.get("/api/virt/nodes").json["data"]
    assert sorted(r["name"] for r in rows) == ["NAS", "caido", "grafana", "otro", "plex"]
    assert nodes(client)["grafana"]["parent_name"] == "otro"


@pytest.mark.parametrize("route", ["agents", "environments"])  # Arcane 3, and 2 or earlier
def test_arcane(app, serve, route):
    from app.models import db, Device
    from app.routes.devices import add_address
    device = Device(mac_address="02:42:0a:00:00:63", role="host")
    db.session.add(device)
    add_address(device, "10.0.0.99", "arp")
    db.session.commit()
    many = [{"id": f"{i:064x}", "names": [f"/c{i}"], "image": "x", "state": "running", "status": "Up", "labels": {},
             "ports": [{"ip": "0.0.0.0", "privatePort": 80, "publicPort": 8000 + i, "type": "tcp"}],
             "hostConfig": {"networkMode": "br0"},
             "networkSettings": {"networks": {"br0": {"ipAddress": "10.0.0.99" if i == 0 else ""}}}} for i in range(130)]
    lists = {"0": many, "a": [container("grafana", "a" * 64)], "b": [container("loki", "b" * 64)]}

    def arcane(method, path, headers, body):
        if headers["X-API-Key"] != "arc_x":
            return 401, {}
        url = urllib.parse.urlsplit(path)
        query = dict(urllib.parse.parse_qsl(url.query))
        if not url.path.startswith(f"/api/{route}"):
            return 404, {}
        parts = url.path.split("/")[3:]
        if parts and parts[0] not in lists:
            return 503, {}
        items = lists[parts[0]] if parts else [
            {"id": "0", "name": "Local", "apiUrl": "http://localhost:3552", "enabled": True, "status": "online"},
            {"id": "a", "name": "agente", "apiUrl": "agent://agente", "enabled": True, "status": "online",
             "agentHost": {"hostname": "x", "publicIp": "10.0.0.50:41234"}},
            {"id": "b", "name": "nginx-oci", "apiUrl": "edge://b", "enabled": True, "status": "online"},
            {"id": "c", "name": "caido", "apiUrl": "agent://c", "enabled": True, "status": "offline"},
            {"id": "d", "name": "quitado", "apiUrl": "agent://d", "enabled": False, "status": "online"}]
        start, limit = int(query["start"]), int(query["limit"])
        return 200, {"success": True, "data": items[start:start + limit], "pagination": {"totalItems": len(items)}}

    client = app.test_client()
    add(client, url=serve(proxmox_handler(proxmox_routes())), **PVE)
    _, result = add(client, kind="arcane", name="Arcane", url=serve(arcane), secret="arc_x")
    assert result["last_ok"] and "caido" in result["last_message"], result
    got = nodes(client)
    assert sum(n.startswith("c") and n != "caido" for n in got) == 130  # every page
    assert got["c5"]["parent_name"] == "homelab"  # Arcane's own Docker, by the address of Arcane
    assert got["grafana"]["parent_name"] == "haos"  # by the address of the agent
    assert got["loki"]["parent_name"] == "nginx-oci"  # by name
    assert (got["c0"]["device_match"], got["c0"]["macs"]) == ("ip", ["02:42:0a:00:00:63"])
    assert "quitado" not in got and got["caido"]["status"] == "unknown"


def test_arcane_agent_behind_a_reverse_proxy(app, serve):
    """The agent of NAS220 reaches Arcane through a proxy container with its own LAN address:
    that address is the proxy's, not the NAS's."""
    from app.models import db, Device
    from app.routes.devices import add_address
    lan = [("00:e0:4c:00:00:12", "127.0.0.1", "NAS220"), ("36:f9:3a:00:00:99", "10.0.0.99", "caddy"),
           ("7a:70:45:00:00:01", "10.0.0.200", None)]
    for mac, ip, name in lan:
        device = Device(mac_address=mac, role="host", hostname=name, online=True)
        db.session.add(device)
        add_address(device, ip, "arp")
    db.session.commit()

    caddy = container("caddy", "c" * 64)
    caddy["NetworkSettings"]["Networks"] = {
        "proxy": {"IPAddress": "172.26.0.2", "MacAddress": "7a:70:45:00:00:01"},
        "lan": {"IPAddress": "10.0.0.99", "MacAddress": "36:f9:3a:00:00:99"}}
    client = app.test_client()
    add(client, kind="synology", name="DS220", url=serve(synology_handler([])), username="hub", secret="ok")
    add(client, kind="docker", name="Torre", url=serve(docker_handler([caddy])).replace("127.0.0.1", "127.0.0.2"))

    def arcane(method, path, headers, body):
        if "containers" in path:
            return 200, {"data": [container("solo-arcane", "f" * 64)] if "/a/" in path else [], "pagination": {"totalItems": 1}}
        return 200, {"data": [
            {"id": "a", "name": "NAS220", "apiUrl": "agent://nas220", "enabled": True, "agentHost": {"publicIp": "10.0.0.99"}},
            {"id": "b", "name": "suelto", "apiUrl": "agent://suelto", "enabled": True, "agentHost": {"publicIp": "10.0.0.99"}},
        ], "pagination": {"totalItems": 2}}

    add(client, kind="arcane", name="Arcane", url=serve(arcane).replace("127.0.0.1", "127.0.0.3"), secret="k")
    got = nodes(client)
    assert got["caddy"]["macs"][-1] == "36:f9:3a:00:00:99" and got["caddy"]["device_match"] == "mac"
    assert "NAS220" not in got  # the same machine as DS220, by the name it has on the LAN
    assert got["solo-arcane"]["parent_name"] == "DS220"
    assert got["DS220"]["ipv4"] == ["127.0.0.1"]
    assert got["suelto"]["ipv4"] == [] and got["suelto"]["device_id"] is None
    lan = {d["hostname"]: d for d in client.get("/api/devices").json["data"]}
    assert lan["caddy"]["virt"]["name"] == "caddy"


def test_host_with_two_macs_uses_the_real_one(app, serve):
    from datetime import datetime
    from app.models import db, Device
    from app.routes.devices import add_address
    for mac, name in (("6c:1f:f7:00:00:01", "UNRAID"), ("52:b3:fe:00:00:01", None)):
        device = Device(mac_address=mac, role="host", hostname=name, online=True, last_seen=datetime(2026, 12, 23))
        db.session.add(device)
        add_address(device, "127.0.0.1", "arp")
    db.session.commit()
    client = app.test_client()
    add(client, kind="docker", name="Torre", url=serve(docker_handler([])))
    assert nodes(client)["Torre"]["macs"] == ["6c:1f:f7:00:00:01"]


def test_unraid(app, serve):
    from app.models import db, Device
    db.session.add(Device(mac_address="52:54:00:00:00:09", role="host", hostname="Windows11"))
    db.session.commit()

    def handler(method, path, headers, body):
        query = json.loads(body)["query"]
        if path != "/graphql" or headers["x-api-key"] != "k":
            return 401, {}
        if "docker" in query:
            c = container("sonarr", "x")
            return 200, {"data": {"docker": {"containers": [{
                "id": "srv:" + "d" * 64, "names": ["/sonarr"], "image": c["Image"], "state": "RUNNING", "status": "Up",
                "labels": {"net.unraid.docker.icon": "https://example.org/s.png"}, "hostConfig": {"networkMode": "br0"},
                "networkSettings": {"Networks": {"br0": {"IPAddress": "10.0.0.60", "MacAddress": "02:42:0a:00:00:3c"}}},
                "ports": [{"privatePort": 8989, "publicPort": 8989, "type": "TCP"}]}]}}}
        if "vms" in query:
            return 200, {"data": {"vms": {"domain": [{"id": "srv:1", "name": "windows11", "state": "SHUTOFF"}]}}}
        return 200, {"errors": [{"message": "Forbidden"}], "data": None}

    client = app.test_client()
    _, result = add(client, kind="unraid", name="Torre", url=serve(handler), secret="k")
    assert result["last_ok"], result
    got = nodes(client)
    assert got["sonarr"]["ipv4"] == ["10.0.0.60"] and got["sonarr"]["ports"][0]["proto"] == "tcp"
    assert got["windows11"]["device_match"] == "name" and got["windows11"]["macs"] == ["52:54:00:00:00:09"]


def synology_handler(calls, password="ok"):
    paths = {a: {"path": "entry.cgi", "maxVersion": 7, "minVersion": 1} for a in
             ("SYNO.API.Auth", "SYNO.Docker.Container", "SYNO.Virtualization.API.Guest", "SYNO.DSM.Info")}

    def handler(method, path, headers, body):
        if path.startswith("/webapi/query.cgi"):
            return 200, {"success": True, "data": paths}
        form = dict(urllib.parse.parse_qsl(body))
        calls.append((form["api"], form["method"]))
        if form["method"] == "login":
            ok = form["passwd"] == password
            return 200, {"success": True, "data": {"sid": "S"}} if ok else {"success": False, "error": {"code": 400}}
        assert form["_sid"] == "S"
        if form["api"] == "SYNO.Docker.Container":
            return 200, {"success": True, "data": {"containers": [
                {"id": "e" * 64, "name": "gitea", "image": "gitea/gitea", "status": "running",
                 "State": {"Running": True}, "NetworkSettings": {"Networks": {}}}]}}
        if form["api"] == "SYNO.Virtualization.API.Guest":
            return 200, {"success": True, "data": {"guests": [
                {"guest_id": "g1", "guest_name": "ubuntu", "status": "shutdown", "vnics": [{"mac": "02-11-32-00-00-01"}]}]}}
        return 200, {"success": True, "data": {"model": "DS920+", "version_string": "DSM 7.2"}}
    return handler


def test_synology(app, serve):
    calls = []
    client = app.test_client()
    url = serve(synology_handler(calls))
    sid, result = add(client, kind="synology", name="NAS", url=url, username="hub", secret="bad")
    assert not result["last_ok"] and result["login_rejected"]
    client.post(f"/api/virt/sources/{sid}/run")
    assert len(calls) == 1  # a refused password is not tried again...
    client.put(f"/api/virt/sources/{sid}", json={"secret": "ok"})  # ...until it is saved
    result = client.post(f"/api/virt/sources/{sid}/run").json["data"]
    assert result["last_ok"], result
    got = nodes(client)
    assert got["gitea"]["status"] == "running" and got["ubuntu"]["status"] == "stopped"
    assert got["ubuntu"]["macs"] == ["02:11:32:00:00:01"] and got["NAS"]["os_name"] == "Synology DS920+ DSM 7.2"
    assert calls[-1] == ("SYNO.API.Auth", "logout")


def test_redirect_does_not_leak_the_token(app, serve):
    seen = []
    other = serve(lambda m, p, h, b: (seen.append(p), (200, {}))[1])
    _, result = add(app.test_client(), kind="unraid", name="T", url=serve(lambda *a: (302, other + "/graphql")), secret="k")
    assert not result["last_ok"] and other in result["last_message"] and not seen


def test_search_and_validation(app, serve):
    client = app.test_client()
    add(client, url=serve(proxmox_handler(proxmox_routes())), **PVE)
    for q, name in (("8800", "homelab"), ("10.0.0.50", "haos"), ("bc2411000003", "nginx-oci"), ("2001:db8::5", "homelab")):
        assert set(nodes(client, q)) == {name}, q
    assert client.post("/api/virt/sources", json={"kind": "vmware", "name": "x", "url": "y"}).status_code == 400
    assert client.post("/api/virt/sources", json={"kind": "docker", "name": "x"}).status_code == 400


def test_migration_matches_models(tmp_path):
    import subprocess
    from sqlalchemy import create_engine, inspect
    from app.models import VirtNode, VirtSource
    root = os.path.dirname(os.path.dirname(__file__))
    url = f"sqlite:///{tmp_path}/m.db"
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, check=True, capture_output=True,
                   env={**os.environ, "DATABASE_URL": url})
    found = inspect(create_engine(url))
    for model in (VirtSource, VirtNode):
        assert {c["name"] for c in found.get_columns(model.__tablename__)} == {c.name for c in model.__table__.columns}


def test_one_icon_for_the_device_and_its_machine(app, serve):
    from app.models import db, Device
    client = app.test_client()
    db.session.add(Device(mac_address=LXC_MAC, hostname="homelab"))
    db.session.commit()
    add(client, url=serve(proxmox_handler(proxmox_routes())), **PVE)
    node = nodes(client)["homelab"]
    device_url, node_url = f"/api/devices/{node['device_id']}", f"/api/virt/nodes/{node['id']}"
    png = "data:image/png;base64,iVBORw0KGgo="
    for url, icon in ((node_url, "homarr"), (device_url, "generic:laptop"), (node_url, png), (device_url, None), (node_url, "chromecast.png"), (node_url, "")):
        assert client.put(url, json={"icon": icon}).status_code == 200
        device = client.get(device_url).json["data"]
        assert device["icon"] == device["virt"]["icon"] == nodes(client)["homelab"]["icon"] == (icon or None)
    for url in (node_url, device_url):
        for bad in ("javascript:alert(1)", "../x", "data:text/html,x", 5, "data:image/png;base64," + "A" * 300_000):
            assert client.put(url, json={"icon": bad}).status_code == 400
    assert client.get(device_url).json["data"]["icon"] is None
