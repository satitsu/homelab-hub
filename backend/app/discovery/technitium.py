"""Technitium DNS/DHCP: leases give MAC, IPv4 and the most reliable hostnames."""
import json
import urllib.parse
import urllib.request

from ..models.device import normalize_mac
from .observation import Observation, SourceResult


def _strip_domain(name: str | None) -> str | None:
    if not name:
        return None
    return name.rstrip(".").split(".")[0] or None


def fetch(base_url: str, token: str, timeout: float = 10.0) -> SourceResult:
    result = SourceResult("technitium")
    if not base_url or not token:
        result.skipped = True
        return result
    url = base_url.rstrip("/") + "/api/dhcp/leases/list?" + urllib.parse.urlencode({"token": token})
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.load(resp)
    if payload.get("status") != "ok":
        raise RuntimeError(payload.get("errorMessage") or f"status {payload.get('status')}")
    for lease in payload.get("response", {}).get("leases", []):
        mac = normalize_mac(lease.get("hardwareAddress"))
        if not mac:
            continue
        obs = Observation(mac=mac, source="technitium", hostname=_strip_domain(lease.get("hostName")))
        if lease.get("address"):
            obs.ipv4.append(lease["address"])
        result.observations.append(obs)
    return result
