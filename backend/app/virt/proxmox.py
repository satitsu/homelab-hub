"""Proxmox VE: nodes of the cluster, VMs, LXC and OCI containers, with a read-only API token."""
import re
from concurrent.futures import ThreadPoolExecutor

from ..models.device import normalize_mac
from .http import Client, HttpError
from .model import Guest, Snapshot


def _config_macs(config: dict) -> dict[str, str]:
    """{mac: bridge} of the net0, net1... lines of a VM or container."""
    out = {}
    for key, value in config.items():
        if not re.fullmatch(r"net\d+", key):
            continue
        found = re.search(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", str(value))
        bridge = re.search(r"bridge=([^,]+)", str(value))
        if found:
            out[normalize_mac(found.group())] = bridge.group(1) if bridge else None
    return out


def _addresses(iface: dict) -> tuple[list[str], list[str]]:
    v4, v6 = [], []
    for a in iface.get("ip-addresses") or []:
        ip = str(a.get("ip-address") or "").split("%")[0]
        if ip:
            (v6 if ":" in ip else v4).append(ip)
    # Older versions only give one address per family
    if not v4 and iface.get("inet"):
        v4.append(iface["inet"].split("/")[0])
    if not v6 and iface.get("inet6"):
        v6.append(iface["inet6"].split("/")[0])
    return v4, v6


def _merge_interfaces(macs: dict[str, str], reported) -> list[dict]:
    """The guest's own network cards. What the guest reports includes docker0, veth...:
    only the cards in its configuration are kept."""
    out = {mac: {"name": None, "mac": mac, "bridge": bridge, "ipv4": [], "ipv6": []} for mac, bridge in macs.items()}
    for iface in reported or []:
        mac = normalize_mac(iface.get("hardware-address") or iface.get("hwaddr"))
        if mac not in out:
            continue
        v4, v6 = _addresses(iface)
        # A bridge or VLAN inside the guest shares the MAC of the card: join their addresses
        out[mac]["name"] = out[mac]["name"] or iface.get("name")
        out[mac]["ipv4"] += [ip for ip in v4 if ip not in out[mac]["ipv4"]]
        out[mac]["ipv6"] += [ip for ip in v6 if ip not in out[mac]["ipv6"]]
    return list(out.values())


def _vm_os(ostype: str | None) -> str | None:
    if not ostype:
        return None
    if ostype.startswith("w"):  # win10, win11, w2k8, wxp...
        return "windows"
    return "linux" if ostype in ("l24", "l26") else None


def _is_oci(config: dict) -> bool:
    """Containers made from an OCI image start their own command instead of an init system."""
    return config.get("entrypoint", "/sbin/init") != "/sbin/init"


def _guest(client: Client, item: dict) -> Guest:
    node, vmid, is_vm = item["node"], item["vmid"], item["type"] == "qemu"
    status = item.get("status") or "unknown"
    guest = Guest(
        key=f"{item['type']}/{vmid}", kind="vm" if is_vm else "lxc", name=item.get("name") or str(vmid),
        parent=f"node/{node}", vmid=vmid, status=status if status in ("running", "stopped", "paused") else "unknown",
        details={k: v for k, v in (("cores", item.get("maxcpu")), ("memory", item.get("maxmem")),
                                   ("tags", item.get("tags"))) if v},
    )
    base = f"/api2/json/nodes/{node}/{item['type']}/{vmid}"
    try:
        config = client.get(f"{base}/config")["data"]
    except RuntimeError:
        guest.kind = None  # node down: keep what is already known
        return guest

    reported = None
    if is_vm:
        guest.os = _vm_os(config.get("ostype"))
        agent = str(config.get("agent") or "").split(",")
        if status == "running" and ("1" in agent or "enabled=1" in agent):
            try:
                reported = (client.get(f"{base}/agent/network-get-interfaces")["data"] or {}).get("result")
                osinfo = (client.get(f"{base}/agent/get-osinfo")["data"] or {}).get("result") or {}
                guest.os = "windows" if osinfo.get("id") == "mswindows" else osinfo.get("id") or guest.os
                guest.os_name = osinfo.get("pretty-name")
            except HttpError as exc:
                guest.details["agent"] = "denied" if exc.status == 403 else "no-answer"
            except RuntimeError:
                guest.details["agent"] = "no-answer"
        elif status == "running":
            guest.details["agent"] = "off"
    else:
        if _is_oci(config):
            guest.kind = "oci"
        if config.get("ostype") != "unmanaged":
            guest.os = config.get("ostype")
        if status == "running":
            try:
                reported = client.get(f"{base}/interfaces")["data"]
            except RuntimeError:
                pass
    guest.interfaces = _merge_interfaces(_config_macs(config), reported)
    return guest


def _connect(source) -> tuple[Client, list[dict]]:
    """First address that answers: any node of the cluster knows all the others."""
    token = f"{(source.username or '').strip()}={(source.secret or '').strip()}"
    headers = {"Authorization": f"PVEAPIToken={token}"}
    error = None
    for url in [u for u in source.url.split(",") if u.strip()]:
        try:
            client = Client(url, headers, source.verify_tls)
            return client, client.get("/api2/json/cluster/resources")["data"]
        except HttpError:
            raise  # it answered: the other nodes would say the same
        except RuntimeError as exc:
            error = exc
    raise error or RuntimeError("falta la URL")


def fetch(source) -> Snapshot:
    client, resources = _connect(source)
    snap = Snapshot()
    ips = {}
    try:
        for item in client.get("/api2/json/cluster/status")["data"]:
            if item.get("type") == "node":
                ips[item["name"]] = item.get("ip")
    except RuntimeError as exc:
        snap.warnings.append(f"no se leen las IP de los nodos ({exc})")

    for item in resources:
        if item.get("type") == "node":
            ip = ips.get(item["node"])
            snap.guests.append(Guest(
                key=f"node/{item['node']}", kind="host", name=item["node"], os="proxmox", os_name="Proxmox VE",
                status="running" if item.get("status") == "online" else "stopped",
                interfaces=[{"name": None, "mac": None, "ipv4": [ip], "ipv6": []}] if ip else None,
                details={k: v for k, v in (("platform", "proxmox"), ("cores", item.get("maxcpu")),
                                           ("memory", item.get("maxmem"))) if v},
            ))
    items = [i for i in resources if i.get("type") in ("qemu", "lxc") and not i.get("template")]
    if not items:
        snap.warnings.append("el token no ve ninguna máquina: dale el rol PVEAuditor en la ruta /")
    with ThreadPoolExecutor(max_workers=8) as pool:
        guests = list(pool.map(lambda i: _guest(client, i), items))
    denied = sum(g.details.get("agent") == "denied" for g in guests)
    if denied:
        snap.warnings.append(f"{denied} VM sin leer su agente: el token no tiene permiso, sus IP salen del mapa de la LAN")
    snap.guests += guests
    return snap
