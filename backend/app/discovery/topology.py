"""Work out who hangs from whom, from switch forwarding tables and LLDP.

Pure functions, no database access, so they can be tested with plain data.
"""
from collections import deque

from .snmp import SwitchTable


def uplink_port(table: SwitchTable, router_macs: set[str]) -> str | None:
    """The port that leads towards the router: where the router's MAC is learned."""
    for port, macs in table.ports.items():
        if macs & router_macs:
            return port
    if table.ports:  # no router seen: assume the busiest port is the uplink
        return max(table.ports.items(), key=lambda kv: len(kv[1]))[0]
    return None


def infer(tables: list[SwitchTable], router_macs: set[str]) -> dict[str, tuple[str, str]]:
    """Return {mac: (parent_mac, parent_port)} for every MAC the switches can place.

    Switches are placed first (LLDP if available, else forwarding tables), then every
    other MAC goes to the switch port where it is learned with the fewest other MACs,
    which is the port closest to it.
    """
    by_mac = {t.mac: t for t in tables if t.ok}
    switch_macs = set(by_mac)
    uplinks = {m: uplink_port(t, router_macs) for m, t in by_mac.items()}
    result: dict[str, tuple[str, str]] = {}

    # --- switches: LLDP graph oriented from the router -------------------------------
    adjacency: dict[str, dict[str, str]] = {}   # node -> {neighbour: local port on node}
    known = switch_macs | router_macs
    for t in by_mac.values():
        for local_port, chassis, remote_port, _ in t.lldp:
            if chassis not in known:
                continue
            adjacency.setdefault(t.mac, {})[chassis] = local_port
            if remote_port:
                adjacency.setdefault(chassis, {}).setdefault(t.mac, remote_port)
    roots = [r for r in router_macs if r in adjacency]
    seen = set(roots)
    queue = deque(roots)
    while queue:
        node = queue.popleft()
        for neighbour, port_on_node in adjacency.get(node, {}).items():
            if neighbour in seen:
                continue
            seen.add(neighbour)
            result[neighbour] = (node, port_on_node)
            queue.append(neighbour)

    # --- switches without LLDP: the closest switch that sees them on a downstream port --
    for sw in switch_macs - set(result):
        best = None
        for other, t in by_mac.items():
            if other == sw:
                continue
            for port, macs in t.ports.items():
                if sw in macs and port != uplinks[other]:
                    if best is None or len(macs) < best[2]:
                        best = (other, port, len(macs))
        if best:
            result[sw] = (best[0], best[1])

    # Ports that lead to another switch: a host seen there is really behind that switch.
    trunk_ports = {(parent, port) for child, (parent, port) in result.items() if child in switch_macs}

    # --- every other MAC --------------------------------------------------------------
    candidates: dict[str, tuple[str, str, int, bool]] = {}
    for sw, t in by_mac.items():
        for port, macs in t.ports.items():
            if port == uplinks[sw]:
                continue
            is_trunk = (sw, port) in trunk_ports
            for mac in macs:
                if mac in switch_macs or mac in router_macs:
                    continue
                score = (is_trunk, len(macs))
                current = candidates.get(mac)
                if current is None or score < (current[3], current[2]):
                    candidates[mac] = (sw, port, len(macs), is_trunk)
    for mac, (sw, port, _, _) in candidates.items():
        result[mac] = (sw, port)
    return result


def above_switches(tables: list[SwitchTable], router_macs: set[str],
                   placed: dict[str, tuple[str, str]]) -> set[str]:
    """MACs that the switches only learn on their uplink port: they are not behind any
    polled switch, so they hang from the router (or something unmanaged next to it)."""
    by_mac = {t.mac: t for t in tables if t.ok}
    seen: set[str] = set()
    for sw, t in by_mac.items():
        up = uplink_port(t, router_macs)
        if up is None or not (t.ports.get(up, set()) & router_macs):
            continue  # unsure which port is the uplink: no conclusion from this switch
        seen |= t.ports[up]
    return seen - set(placed) - set(by_mac) - router_macs
