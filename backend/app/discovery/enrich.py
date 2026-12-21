"""Vendor from MAC (OUI database) and hostnames from reverse DNS."""
import ipaddress
import os
import re
import socket
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

OUI_FILE = os.environ.get("OUI_FILE", "/app/oui/manuf")


@lru_cache(maxsize=1)
def _oui_table() -> dict[str, str]:
    """Load Wireshark's ``manuf`` file: prefix -> short vendor name (and long name)."""
    table: dict[str, str] = {}
    try:
        with open(OUI_FILE, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip() or line.startswith("#"):
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 2:
                    continue
                prefix = parts[0].strip().lower()
                bits = 24
                if "/" in prefix:
                    prefix, b = prefix.split("/")
                    bits = int(b)
                hexpart = prefix.replace(":", "").replace("-", "")[: bits // 4]
                table[hexpart] = (parts[2] if len(parts) > 2 and parts[2] else parts[1]).strip()
    except OSError:
        pass
    return table


def is_random_mac(mac: str) -> bool:
    """Locally administered MACs: phones and laptops with MAC privacy, VMs, containers."""
    return bool(int(mac[1], 16) & 0x2)


def vendor_for(mac: str) -> str | None:
    if is_random_mac(mac):
        return None
    raw = mac.replace(":", "")
    table = _oui_table()
    for length in (9, 7, 6):  # /36, /28, /24
        name = table.get(raw[:length])
        if name:
            return name
    return None


_IP_LIKE = re.compile(r"^(ip-|host-|dhcp-)?\d{1,3}([-.]\d{1,3}){3}$|^\d+$", re.I)


def clean_hostname(name: str | None, short: bool = True) -> str | None:
    """Short hostname from a name, or None when the "name" is really an address.

    DNS and DHCP sometimes hand back the IP itself ("10.10.9.45"), a reverse zone
    name or an IP-shaped label ("10-10-9-45"). Cutting those at the first dot gave
    hostnames like "10", so they are discarded.
    """
    if not name:
        return None
    name = str(name).strip().rstrip(".")
    if not name or name.lower().endswith((".in-addr.arpa", ".ip6.arpa")):
        return None
    try:
        ipaddress.ip_address(name.split("%")[0])
        return None
    except ValueError:
        pass
    label = name.split(".")[0] if short else name
    if not label or _IP_LIKE.match(label) or _IP_LIKE.match(name):
        return None
    return label


def _ptr(ip: str) -> tuple[str, str | None]:
    try:
        name = socket.gethostbyaddr(ip)[0]
        return ip, clean_hostname(name)
    except (OSError, UnicodeError):
        return ip, None


def reverse_dns(ips: list[str], timeout: float = 2.0) -> dict[str, str]:
    socket.setdefaulttimeout(timeout)
    with ThreadPoolExecutor(max_workers=32) as pool:
        return {ip: name for ip, name in pool.map(_ptr, ips) if name}
