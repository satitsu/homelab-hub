"""Link virtual machines and containers with the devices seen on the LAN, and with each other."""
import socket

from ..discovery.enrich import is_random_mac
from ..models import Device, VirtNode

HOST_ORDER = {"proxmox": 0, "unraid": 1, "synology": 2, "docker": 3, "arcane": 4, "portainer": 5}
# Sources that read a Docker, which usually runs inside a machine of another source
DOCKER_KINDS = ("docker", "arcane", "portainer")


def resolve_ipv4(host: str | None) -> str | None:
    if not host:
        return None
    try:
        return socket.gethostbyname(host)
    except (OSError, UnicodeError):
        return None


def _is_ancestor(node: VirtNode, of: VirtNode, by_id: dict) -> bool:
    seen = set()
    while of is not None and of.id not in seen:
        if of.id == node.id:
            return True
        seen.add(of.id)
        of = by_id.get(of.parent_id)
    return False


def _by_mac(node: VirtNode, by_mac: dict[str, Device]) -> Device | None:
    """A container in several networks has several MACs: the one seen with that same IP is
    the good one, then any that is online."""
    found = [(by_mac[i["mac"]], i) for i in node.interfaces() if i.get("mac") in by_mac]
    if not found:
        return None
    return max(found, key=lambda f: (bool(set(f[1]["ipv4"]) & set(f[0].ipv4())), f[0].online))[0]


def _hints(nodes: list[VirtNode]) -> dict[int, str]:
    """{host id: address its agent connects from}, without the ones that are a reverse
    proxy's: a container's address, or the same for several agents."""
    seen = {n.id: n.info["seen_from"] for n in nodes if n.kind == "host" and n.info.get("seen_from")}
    containers = {ip for n in nodes if n.kind == "docker" for i in n.interfaces() for ip in i["ipv4"]}
    counts = list(seen.values())
    return {k: ip for k, ip in seen.items() if ip not in containers and counts.count(ip) == 1}


def link_devices(nodes: list[VirtNode]) -> None:
    devices = Device.query.all()
    by_mac = {d.mac_address: d for d in devices}
    by_ip, by_name = {}, {}
    # An address can be left on an old device: the one seen last wins. Unraid also answers for
    # its address with a second, made-up MAC (the bridge to its containers): the real one wins.
    for d in sorted(devices, key=lambda d: (d.online, str(d.last_seen or ""), not is_random_mac(d.mac_address))):
        for ip in d.ipv4():
            by_ip[ip] = d
    for d in devices:
        for name in {(d.hostname or "").lower(), (d.alias or "").lower()} - {""}:
            by_name.setdefault(name, []).append(d)

    taken = set()
    for node in nodes:
        found = _by_mac(node, by_mac)
        how = "mac" if found else None
        if found is None and node.kind == "host":
            found = next((by_ip[ip] for i in node.interfaces() for ip in i["ipv4"] if ip in by_ip), None)
            how = "ip" if found else None
        node.device, node.device_match = found, how
        if found:
            taken.add(found.id)
    for node in nodes:  # VMs whose source gives no MAC (Unraid) and agents, whose address is not known
        if node.device is None and node.kind in ("vm", "host") and not any(i.get("mac") for i in node.interfaces()):
            same = [d for d in by_name.get(node.name.lower(), []) if d.id not in taken]
            if len(same) == 1:
                node.device, node.device_match = same[0], "name"
                taken.add(same[0].id)
    hints = _hints(nodes)
    for node in nodes:
        found = by_ip.get(hints.get(node.id))
        if node.device is None and found and found.id not in taken:
            node.device, node.device_match = found, "ip"
            taken.add(found.id)
    for node in nodes:  # containers with their own LAN address, from a source that gives no MAC (Arcane)
        if node.device is None and node.kind == "docker" and not any(i.get("mac") for i in node.interfaces()):
            found = next((by_ip[ip] for i in node.interfaces() for ip in i["ipv4"] if ip in by_ip), None)
            # A device with more addresses is the host sharing its MAC (ipvlan), not the container
            if found and found.id not in taken and len(found.ipv4()) == 1:
                node.device, node.device_match = found, "ip"
                taken.add(found.id)
    for node in nodes:
        # One alias for the LAN map and for this one: it lives in the device when there is one.
        if node.device and node.alias:
            node.device.alias = node.device.alias or node.alias
            node.alias = None


def _own_ips(node: VirtNode) -> set[str]:
    """What the source reports; only without that, the LAN device's, which may keep old ones."""
    ips = {ip for i in node.interfaces() for ip in i["ipv4"]}
    return ips or set(node.device.ipv4() if node.device else [])


def _same_name(host: VirtNode, nodes: list[VirtNode], kinds: dict[int, str]) -> VirtNode | None:
    """The machine called like this Docker host, when its address does not tell which one it
    is (agents that connect outwards). None if there is more than one."""
    names = {host.name.lower(), str(host.info.get("hostname") or "").lower()} - {""}
    same = [n for n in nodes if n.kind != "docker" and kinds[n.source_id] not in DOCKER_KINDS
            and names & {n.name.lower(), (n.effective_alias or "").lower(), ((n.device and n.device.hostname) or "").lower()}]
    return same[0] if len(same) == 1 else None


def link_hosts(nodes: list[VirtNode], kinds: dict[int, str]) -> set[int]:
    """A Docker host is usually a VM or container of another source: hang its containers
    from there. Returns the ids of the hosts that are the same machine as another node, and
    of the containers another source already lists. Both are left out of the map."""
    by_id = {n.id: n for n in nodes}
    hidden: set[int] = set()
    owners: dict[str, VirtNode] = {}
    hosts = sorted((n for n in nodes if n.kind == "host"), key=lambda n: (HOST_ORDER[kinds[n.source_id]], n.id))
    for node in [n for n in nodes if n.kind in ("vm", "lxc", "oci")]:
        for ip in _own_ips(node):
            if ip not in owners or node.status == "running":
                owners[ip] = node
    merged_into: dict[int, VirtNode] = {}
    hints = _hints(nodes)
    for host in hosts:
        host.parent_id = None
        owner = next((owners[ip] for ip in sorted(_own_ips(host)) if ip in owners), None)
        if owner is None and kinds[host.source_id] in DOCKER_KINDS:
            owner = _same_name(host, nodes, kinds) or owners.get(hints.get(host.id))
        if owner is None or _is_ancestor(host, owner, by_id):
            for ip in _own_ips(host):
                owners.setdefault(ip, host)
        elif kinds[host.source_id] in DOCKER_KINDS:
            merged_into[host.id] = owner
            hidden.add(host.id)
        else:
            host.parent_id = owner.id  # e.g. an Unraid that is itself a VM

    seen_containers: dict[str, int] = {}
    for node in sorted((n for n in nodes if n.kind == "docker"), key=lambda n: (HOST_ORDER[kinds[n.source_id]], n.id)):
        node.parent_id = merged_into[node.parent_id].id if node.parent_id in merged_into else node.parent_id
        if node.container_id:
            if node.container_id in seen_containers:
                hidden.add(node.id)
            else:
                seen_containers[node.container_id] = node.id
    return hidden
