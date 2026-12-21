"""ARP / NDP scan from the host running Homelab Hub (needs host networking).

IPv4: ``arp-scan`` when installed (fast and reliable); otherwise a ping sweep that fills
the kernel neighbour table, then read it. IPv6: ping the all-nodes multicast group so
every host answers, then read the IPv6 neighbour table.
"""
import ipaddress
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

from ..models.device import normalize_mac
from .observation import Observation, SourceResult

MAX_SWEEP_HOSTS = 4096


def _run(cmd: list[str], timeout: float) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""


def local_interfaces() -> list[dict]:
    """IPv4 interfaces with a global address, as [{"ifname", "cidr"}]."""
    out = _run(["ip", "-j", "-4", "addr", "show", "scope", "global"], 5)
    try:
        data = json.loads(out or "[]")
    except json.JSONDecodeError:
        return []
    result = []
    for iface in data:
        name = iface.get("ifname", "")
        if name.startswith(("docker", "br-", "veth", "virbr")):
            continue
        for addr in iface.get("addr_info", []):
            net = ipaddress.ip_interface(f"{addr['local']}/{addr['prefixlen']}").network
            result.append({"ifname": name, "cidr": str(net)})
    return result


def _ping(ip: str) -> None:
    _run(["ping", "-c", "1", "-W", "1", ip], 3)


def _neighbours(family: str) -> list[dict]:
    out = _run(["ip", "-j", family, "neigh", "show"], 5)
    try:
        return json.loads(out or "[]")
    except json.JSONDecodeError:
        return []


def scan(subnets: list[str], interface: str = "", arp: bool = True, ndp: bool = True) -> SourceResult:
    result = SourceResult("arp")
    if not arp and not ndp:
        result.skipped = True
        return result
    if not shutil.which("ip"):
        raise RuntimeError("the 'ip' command (iproute2) is not installed")
    ifaces = local_interfaces()
    if not subnets:
        subnets = [i["cidr"] for i in ifaces]
    if not interface and ifaces:
        interface = ifaces[0]["ifname"]
    by_mac: dict[str, Observation] = {}

    def obs_for(mac: str) -> Observation:
        if mac not in by_mac:
            by_mac[mac] = Observation(mac=mac, source="arp", online=True)
        return by_mac[mac]

    if arp:
        for cidr in subnets:
            net = ipaddress.ip_network(cidr, strict=False)
            if shutil.which("arp-scan"):
                cmd = ["arp-scan", "--quiet", "--plain", "--retry=2", cidr]
                if interface:
                    cmd.insert(1, f"--interface={interface}")
                for line in _run(cmd, 120).splitlines():
                    parts = line.split("\t")
                    mac = normalize_mac(parts[1]) if len(parts) >= 2 else None
                    if mac and parts[0] not in obs_for(mac).ipv4:
                        obs_for(mac).ipv4.append(parts[0])
            elif net.num_addresses <= MAX_SWEEP_HOSTS:
                with ThreadPoolExecutor(max_workers=64) as pool:
                    list(pool.map(_ping, [str(h) for h in net.hosts()]))
        nets = [ipaddress.ip_network(c, strict=False) for c in subnets]
        for n in _neighbours("-4"):
            mac = normalize_mac(n.get("lladdr"))
            state = n.get("state") or []
            if not mac or "FAILED" in state or "INCOMPLETE" in state:
                continue
            ip = ipaddress.ip_address(n["dst"])
            if any(ip in net for net in nets) and n["dst"] not in obs_for(mac).ipv4:
                obs_for(mac).ipv4.append(n["dst"])

    if ndp and interface:
        _run(["ping", "-6", "-c", "2", "-w", "3", f"ff02::1%{interface}"], 6)
        for n in _neighbours("-6"):
            mac = normalize_mac(n.get("lladdr"))
            state = n.get("state") or []
            if not mac or "FAILED" in state or "INCOMPLETE" in state:
                continue
            # Only add IPv6 to MACs we know are on this LAN (avoid creating rows from stale entries).
            if mac in by_mac or not arp:
                if n["dst"] not in obs_for(mac).ipv6:
                    obs_for(mac).ipv6.append(n["dst"])
            else:
                by_mac.setdefault(mac, Observation(mac=mac, source="ndp", online=True)).ipv6.append(n["dst"])

    result.observations = list(by_mac.values())
    return result
