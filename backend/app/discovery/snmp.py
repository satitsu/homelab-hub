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
from dataclasses import dataclass, field, replace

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
    credential: "Credential | None" = None    # the login that worked


@dataclass(frozen=True)
class Credential:
    """How to log in to a switch: an SNMP v1/v2c community, or an SNMPv3 user."""
    version: str = "2c"            # "1", "2c" or "3"
    community: str = ""
    user: str = ""
    auth_pass: str = ""
    priv_pass: str = ""
    auth_proto: str = ""           # MD5, SHA, SHA-256... ; empty = try the usual ones
    priv_proto: str = ""           # DES, AES... ; empty = try the usual ones

    def args(self) -> list[str]:
        if self.version != "3":
            return ["-v", self.version, "-c", self.community]
        args = ["-v", "3", "-u", self.user]
        if self.auth_pass and self.priv_pass:
            args += ["-l", "authPriv", "-a", self.auth_proto or "SHA", "-A", self.auth_pass,
                     "-x", self.priv_proto or "AES", "-X", self.priv_pass]
        elif self.auth_pass:
            args += ["-l", "authNoPriv", "-a", self.auth_proto or "SHA", "-A", self.auth_pass]
        else:
            args += ["-l", "noAuthNoPriv"]
        return args

    def label(self) -> str:
        if self.version != "3":
            return f"comunidad {self.community}"
        protos = "/".join(p for p in (self.auth_proto if self.auth_pass else "",
                                      self.priv_proto if self.priv_pass else "") if p)
        return f"usuario {self.user}" + (f" ({protos})" if protos else "")

    def variants(self) -> list["Credential"]:
        """SNMPv3 users without fixed protocols: the combinations to try, most common first."""
        if self.version != "3" or not self.auth_pass:
            return [self]
        auths = [self.auth_proto] if self.auth_proto else ["SHA", "MD5", "SHA-256"]
        privs = [self.priv_proto] if self.priv_proto else (["AES", "DES"] if self.priv_pass else [""])
        return [replace(self, auth_proto=a, priv_proto=x) for a in auths for x in privs]


def parse_v3_list(text: str) -> list[Credential]:
    """One SNMPv3 user per line (or separated by commas): ``user:authpass[:privpass]``."""
    creds = []
    for item in re.split(r"[\n,]", text or ""):
        item = item.strip()
        if not item:
            continue
        user, _, rest = item.partition(":")
        auth, _, priv = rest.partition(":")
        creds.append(Credential(version="3", user=user.strip(), auth_pass=auth, priv_pass=priv))
    return creds


def available() -> bool:
    return shutil.which("snmpbulkwalk") is not None


def _run(cmd: list[str], timeout: int) -> tuple[str, str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout * 20)
        return res.stdout, res.stderr
    except subprocess.TimeoutExpired:
        return "", "Timeout"


def _walk(host: str, cred: Credential, oid: str, timeout: int = 3) -> list[tuple[str, str, str]]:
    tool = "snmpwalk" if cred.version == "1" else "snmpbulkwalk"
    out, _ = _run([tool, *cred.args(), "-On", "-Oe", "-t", str(timeout), "-r", "1", host, oid], timeout)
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


def login(host: str, cred: Credential, timeout: int = 3) -> tuple[Credential | None, str | None, str | None]:
    """Find which variant of ``cred`` the switch accepts. Returns (credential, sysName, error).

    A wrong SNMPv3 password or protocol is answered at once, so trying the usual
    protocol combinations is cheap; a host that does not answer at all stops the search."""
    error = f"no SNMP answer from {host}"
    for variant in cred.variants():
        out, err = _run(["snmpget", *variant.args(), "-On", "-Oe", "-t", str(timeout), "-r", "1", host, OID_SYSNAME],
                        timeout)
        m = _LINE.match(out.strip()) if out.strip() else None
        if m and "No Such" not in out:
            return variant, m.group(3).strip().strip('"'), None
        if "Timeout" in err or not err.strip():
            return None, None, error
        if "Unknown user" in err:
            return None, None, f"{host}: usuario SNMPv3 «{cred.user}» desconocido"
        last = err.strip().splitlines()[-1]
        if "Authentication failure" in last or "Decryption error" in last:
            last = "contraseña o cifrado SNMPv3 incorrectos" if cred.version == "3" else last
        error = f"{host}: {last}"
    return None, None, error


def poll(host: str, cred: Credential, switch_mac: str) -> SwitchTable:
    table = SwitchTable(mac=switch_mac)
    if not available():
        table.ok, table.error = False, "snmpbulkwalk is not installed"
        return table
    cred, sysname, error = login(host, cred)
    if cred is None:
        table.ok, table.error = False, error
        return table
    table.sysname, table.credential = sysname, cred

    ifnames = {oid.rsplit(".", 1)[1]: val for oid, _, val in _walk(host, cred, OID_IFNAME)}
    base_to_if = {oid.rsplit(".", 1)[1]: val for oid, _, val in _walk(host, cred, OID_BASEPORT_IFINDEX)}

    def port_name(base_port: str) -> str:
        ifindex = base_to_if.get(base_port, base_port)
        return ifnames.get(ifindex, f"port {base_port}")

    fdb = _walk(host, cred, OID_DOT1Q_FDB_PORT) or _walk(host, cred, OID_DOT1D_FDB_PORT)
    for oid, _, val in fdb:
        if val in ("0", ""):
            continue  # learned on the CPU / own MAC
        mac = _mac_from_oid_suffix(oid.split("."))
        if mac and mac != switch_mac:
            table.ports.setdefault(port_name(val), set()).add(mac)

    # LLDP: index is <timemark>.<localPortNum>.<remIndex>
    loc_ports = {oid.rsplit(".", 1)[1]: val for oid, _, val in _walk(host, cred, OID_LLDP_LOC_PORT_ID)}
    rem_port = {".".join(oid.split(".")[-3:]): val for oid, _, val in _walk(host, cred, OID_LLDP_REM_PORT_ID)}
    rem_name = {".".join(oid.split(".")[-3:]): val for oid, _, val in _walk(host, cred, OID_LLDP_REM_SYSNAME)}
    for oid, kind, val in _walk(host, cred, OID_LLDP_REM_CHASSIS):
        idx = ".".join(oid.split(".")[-3:])
        chassis = _hex_to_mac(kind, val)
        if not chassis:
            continue
        local_num = idx.split(".")[1]
        local = loc_ports.get(local_num) or ifnames.get(local_num) or f"port {local_num}"
        table.lldp.append((local, chassis, rem_port.get(idx), rem_name.get(idx)))
    return table
