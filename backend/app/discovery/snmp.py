"""SNMP polling of managed switches (Mikrotik, Netgear, Cudy, Mokerlink...).

Reads, with the net-snmp ``snmpbulkwalk`` tool:
- the forwarding database (which MACs are learned on which port), from Q-BRIDGE-MIB
  or, if the switch does not have it, BRIDGE-MIB;
- port names (IF-MIB ifName);
- LLDP neighbours (LLDP-MIB), to link switches to each other directly.
"""
import re
import shutil
import subprocess
from dataclasses import dataclass, field

from ..models.device import normalize_mac

OID_IFNAME = "1.3.6.1.2.1.31.1.1.1.1"
OID_BASEPORT_IFINDEX = "1.3.6.1.2.1.17.1.4.1.2"
OID_DOT1D_FDB_PORT = "1.3.6.1.2.1.17.4.3.1.2"
OID_DOT1Q_FDB_PORT = "1.3.6.1.2.1.17.7.1.2.2.1.2"
OID_LLDP_LOC_PORT_ID = "1.0.8802.1.1.2.1.3.7.1.3"
OID_LLDP_REM_CHASSIS = "1.0.8802.1.1.2.1.4.1.1.5"
OID_LLDP_REM_PORT_ID = "1.0.8802.1.1.2.1.4.1.1.7"
OID_LLDP_REM_SYSNAME = "1.0.8802.1.1.2.1.4.1.1.9"
OID_SYSNAME = "1.3.6.1.2.1.1.5.0"

_LINE = re.compile(r"^\.?([\d.]+)\s*=\s*(?:([\w-]+):\s*)?(.*)$")


@dataclass
class SwitchTable:
    mac: str                                   # the switch's own MAC (device row)
    ok: bool = True
    error: str | None = None
    sysname: str | None = None
    ports: dict[str, set[str]] = field(default_factory=dict)          # port name -> MACs learned there
    lldp: list[tuple[str, str, str | None, str | None]] = field(default_factory=list)
    # (local port, remote chassis MAC, remote port, remote sysname)


def available() -> bool:
    return shutil.which("snmpbulkwalk") is not None


def _walk(host: str, community: str, oid: str, version: str = "2c", timeout: int = 3) -> list[tuple[str, str, str]]:
    cmd = ["snmpbulkwalk", "-v", version, "-c", community, "-On", "-Oe", "-t", str(timeout), "-r", "1", host, oid]
    if version == "1":
        cmd[0] = "snmpwalk"
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout * 20).stdout
    except subprocess.TimeoutExpired:
        return []
    rows = []
    for line in out.splitlines():
        m = _LINE.match(line.strip())
        if not m or "No Such" in line or "No more variables" in line:
            continue
        rows.append((m.group(1), (m.group(2) or "").upper(), m.group(3).strip().strip('"')))
    return rows


def _hex_to_mac(kind: str, value: str) -> str | None:
    if kind == "HEX-STRING":
        return normalize_mac(value.replace(" ", ""))
    return normalize_mac(value)


def _mac_from_oid_suffix(suffix: list[str]) -> str | None:
    try:
        return normalize_mac("".join(f"{int(x):02x}" for x in suffix[-6:]))
    except ValueError:
        return None


def poll(host: str, community: str, switch_mac: str, version: str = "2c") -> SwitchTable:
    table = SwitchTable(mac=switch_mac)
    if not available():
        table.ok, table.error = False, "snmpbulkwalk is not installed"
        return table
    version = version or "2c"
    sysname = _walk(host, community, OID_SYSNAME, version)
    if not sysname:
        table.ok, table.error = False, f"no SNMP answer from {host}"
        return table
    table.sysname = sysname[0][2]

    ifnames = {oid.rsplit(".", 1)[1]: val for oid, _, val in _walk(host, community, OID_IFNAME, version)}
    base_to_if = {oid.rsplit(".", 1)[1]: val for oid, _, val in _walk(host, community, OID_BASEPORT_IFINDEX, version)}

    def port_name(base_port: str) -> str:
        ifindex = base_to_if.get(base_port, base_port)
        return ifnames.get(ifindex, f"port {base_port}")

    fdb = _walk(host, community, OID_DOT1Q_FDB_PORT, version) or _walk(host, community, OID_DOT1D_FDB_PORT, version)
    for oid, _, val in fdb:
        if val in ("0", ""):
            continue  # learned on the CPU / own MAC
        mac = _mac_from_oid_suffix(oid.split("."))
        if mac and mac != switch_mac:
            table.ports.setdefault(port_name(val), set()).add(mac)

    # LLDP: index is <timemark>.<localPortNum>.<remIndex>
    loc_ports = {oid.rsplit(".", 1)[1]: val for oid, _, val in _walk(host, community, OID_LLDP_LOC_PORT_ID, version)}
    rem_port = {".".join(oid.split(".")[-3:]): val for oid, _, val in _walk(host, community, OID_LLDP_REM_PORT_ID, version)}
    rem_name = {".".join(oid.split(".")[-3:]): val for oid, _, val in _walk(host, community, OID_LLDP_REM_SYSNAME, version)}
    for oid, kind, val in _walk(host, community, OID_LLDP_REM_CHASSIS, version):
        idx = ".".join(oid.split(".")[-3:])
        chassis = _hex_to_mac(kind, val)
        if not chassis:
            continue
        local_num = idx.split(".")[1]
        local = loc_ports.get(local_num) or ifnames.get(local_num) or f"port {local_num}"
        table.lldp.append((local, chassis, rem_port.get(idx), rem_name.get(idx)))
    return table
