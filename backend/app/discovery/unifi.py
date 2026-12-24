"""UniFi Network (UCG Fiber, UDM, Cloud Key): clients, UniFi devices and their uplinks.

Uses the local controller with an API key (X-API-KEY). The legacy ``stat`` endpoints
accept the same key and expose the switch port each client is on.
"""
import json
import ssl
import urllib.request

from ..models.device import normalize_mac
from .observation import Observation, SourceResult
from .openwrt import wifi_port

_ROLE_BY_TYPE = {"ugw": "router", "udm": "router", "uxg": "router", "usw": "switch", "uap": "ap"}
_BAND_BY_RADIO = {"ng": "2,4 GHz", "na": "5 GHz", "6e": "6 GHz"}


def _get(base: str, path: str, api_key: str, verify_tls: bool, timeout: float):
    ctx = None
    if base.startswith("https") and not verify_tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(base.rstrip("/") + path,
                                 headers={"X-API-KEY": api_key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.load(resp)


def _ipv6_list(item: dict) -> list[str]:
    values = item.get("ipv6_addresses") or item.get("ipv6_address") or []
    if isinstance(values, str):
        values = [values]
    return [v for v in values if isinstance(v, str)]


def fetch(base_url: str, api_key: str, site: str = "default", verify_tls: bool = False,
          timeout: float = 15.0) -> SourceResult:
    result = SourceResult("unifi")
    if not base_url or not api_key:
        result.skipped = True
        return result
    prefix = f"/proxy/network/api/s/{site or 'default'}"

    devices = _get(base_url, prefix + "/stat/device", api_key, verify_tls, timeout).get("data", [])
    for dev in devices:
        mac = normalize_mac(dev.get("mac"))
        if not mac:
            continue
        role = _ROLE_BY_TYPE.get(dev.get("type"), "switch" if dev.get("port_table") else None)
        uplink = dev.get("uplink") or {}
        obs = Observation(
            mac=mac, source="unifi", role=role, online=dev.get("state") == 1,
            name=dev.get("name"), vendor="Ubiquiti", device_type=dev.get("model"),
            parent_mac=normalize_mac(uplink.get("uplink_mac")),
            parent_port=str(uplink["uplink_remote_port"]) if uplink.get("uplink_remote_port") else None,
        )
        if dev.get("ip"):
            obs.ipv4.append(dev["ip"])
        obs.ipv6.extend(_ipv6_list(dev))
        result.observations.append(obs)

    clients = _get(base_url, prefix + "/stat/sta", api_key, verify_tls, timeout).get("data", [])
    for sta in clients:
        mac = normalize_mac(sta.get("mac"))
        if not mac:
            continue
        signal = None
        if sta.get("is_wired"):
            parent, port = normalize_mac(sta.get("sw_mac")), sta.get("sw_port")
        else:
            parent = normalize_mac(sta.get("ap_mac"))
            port = wifi_port(sta.get("essid"), _BAND_BY_RADIO.get(sta.get("radio")))
            if isinstance(sta.get("signal"), int):
                signal = sta["signal"]
        obs = Observation(
            mac=mac, source="unifi", online=True,
            hostname=sta.get("hostname"), name=sta.get("name"),
            vendor=sta.get("oui") or None,
            parent_mac=parent, parent_port=str(port) if port not in (None, "") else None,
            wifi=not sta.get("is_wired"), wifi_signal=signal,
        )
        # UniFi's device type guesses are unreliable, so they are not used (Technitium wins anyway).
        if sta.get("ip"):
            obs.ipv4.append(sta["ip"])
        obs.ipv6.extend(_ipv6_list(sta))
        result.observations.append(obs)
    return result
