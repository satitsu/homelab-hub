"""Wi-Fi clients of OpenWrt access points, read over ubus (JSON-RPC over HTTP).

Any OpenWrt with LuCI answers at ``/ubus`` or, when another web server is in front
(GL.iNet's own firmware), at ``/cgi-bin/luci/admin/ubus``. Only reads: log in, list the
interfaces in access point mode and who is associated with each one.
"""
import ipaddress
import json
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ..models.device import normalize_mac

DRIVER = "openwrt"             # value of Device.web_driver for these access points
TIMEOUT = 8
MAX_APS = 64
_PATHS = ("/ubus", "/cgi-bin/luci/admin/ubus")
_NO_SESSION = "0" * 32
_DENIED = 6                    # UBUS_STATUS_PERMISSION_DENIED


class ApError(Exception):
    """The access point did not give what was expected."""


class LoginRejected(ApError):
    """Wrong user or password. Not tried again until it is saved again."""


@dataclass
class Client:
    mac: str
    ssid: str | None = None
    band: str | None = None        # "2,4 GHz", "5 GHz", "6 GHz"
    signal: int | None = None      # dBm
    inactive: int = 0              # ms since the AP last heard it

    def port(self) -> str | None:
        return wifi_port(self.ssid, self.band)


@dataclass
class ApResult:
    ok: bool = True
    error: str | None = None
    rejected: bool = False
    clients: list[Client] = field(default_factory=list)


def wifi_port(ssid: str | None, band: str | None) -> str | None:
    """What takes the place of the port number for a Wi-Fi client."""
    return " · ".join(p for p in (ssid, band) if p) or None


def band_of(mhz) -> str | None:
    if not isinstance(mhz, (int, float)):
        return None
    if 2400 <= mhz < 2500:
        return "2,4 GHz"
    if 4900 <= mhz < 5925:
        return "5 GHz"
    if 5925 <= mhz < 7200:
        return "6 GHz"
    return None


def parse_hosts(text: str) -> list[str]:
    """Addresses separated by commas, spaces or lines; ``10.0.0.5-9`` is a range.
    Raises ValueError with the piece that is not an address."""
    hosts: list[str] = []
    for item in re.split(r"[\s,;]+", text.strip()):
        if not item:
            continue
        first, _, last = item.partition("-")
        try:
            start = ipaddress.IPv4Address(first)
            if not last:
                end = start
            elif "." in last:
                end = ipaddress.IPv4Address(last)
            else:
                end = ipaddress.IPv4Address(f"{first.rpartition('.')[0]}.{last}")
        except ValueError:
            raise ValueError(f"«{item}» no es una IP ni un rango de IPs") from None
        if not 0 <= int(end) - int(start) < MAX_APS:
            raise ValueError(f"«{item}» no es un rango válido")
        hosts += [str(start + i) for i in range(int(end) - int(start) + 1)]
    hosts = list(dict.fromkeys(hosts))
    if len(hosts) > MAX_APS:
        raise ValueError(f"demasiados puntos de acceso (máximo {MAX_APS})")
    return hosts


class _Ubus:
    def __init__(self, host: str):
        self.host = host
        self.path: str | None = None
        self.session = _NO_SESSION

    def _post(self, path: str, method: str, params: list | None) -> dict | None:
        """The JSON answer, or None if this path is not ubus."""
        body = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            body["params"] = params
        req = urllib.request.Request(f"http://{self.host}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                answer = json.loads(resp.read())
        except (urllib.error.HTTPError, ValueError):
            return None
        except OSError as exc:
            raise ApError(f"no responde en http://{self.host} ({getattr(exc, 'reason', None) or exc})") from exc
        return answer if isinstance(answer, dict) and ("result" in answer or "error" in answer) else None

    def _rpc(self, method: str, params: list | None) -> dict:
        for path in [self.path] if self.path else _PATHS:
            answer = self._post(path, method, params)
            if answer is not None:
                self.path = path
                return answer
        raise ApError("no ofrece ubus por HTTP (¿tiene LuCI o el paquete uhttpd-mod-ubus?)")

    def call(self, obj: str, method: str, args: dict | None = None) -> tuple[int, dict]:
        """(ubus status, data). 0 is success."""
        answer = self._rpc("call", [self.session, obj, method, args or {}])
        if "error" in answer:      # -32002: access denied; others: no such object
            code = (answer["error"] or {}).get("code")
            return (_DENIED if code == -32002 else 4), {}
        result = answer["result"]
        if not isinstance(result, list) or not result or not isinstance(result[0], int):
            raise ApError("respuesta de ubus inesperada")
        return result[0], result[1] if len(result) > 1 and isinstance(result[1], dict) else {}

    def objects(self, prefix: str) -> list[str]:
        # Without params both servers answer with every name; with params they differ.
        result = self._rpc("list", None).get("result")
        return sorted(n for n in result or [] if isinstance(n, str) and n.startswith(prefix))

    def login(self, user: str, password: str) -> None:
        # The session is short and expires by itself: there is nothing to close.
        status, data = self.call("session", "login", {"username": user, "password": password, "timeout": 60})
        if status == _DENIED:
            raise LoginRejected("usuario o contraseña incorrectos")
        if status or not data.get("ubus_rpc_session"):
            raise ApError(f"no se pudo iniciar sesión (código {status})")
        self.session = data["ubus_rpc_session"]


def _dbm(value) -> int | None:
    return value if isinstance(value, int) and -120 < value < 0 else None


def _interfaces(ubus: _Ubus) -> list[str]:
    """Wi-Fi interfaces. Even root may not call ``iwinfo devices`` over HTTP (LuCI's
    permissions leave it out), so take the names from everywhere that has them."""
    names = [obj.partition(".")[2] for obj in ubus.objects("hostapd.")]
    _, data = ubus.call("iwinfo", "devices")
    names += data.get("devices") or []
    _, data = ubus.call("luci-rpc", "getWirelessDevices")
    for radio in data.values():
        if isinstance(radio, dict):
            names += [i.get("ifname") for i in radio.get("interfaces") or []]
    return list(dict.fromkeys(n for n in names if n))


def _from_iwinfo(ubus: _Ubus) -> tuple[bool, list[Client]]:
    """(were there access point interfaces?, clients), from the ``iwinfo`` object."""
    found, clients = False, []
    for dev in _interfaces(ubus):
        status, info = ubus.call("iwinfo", "info", {"device": dev})
        # Skip radios without a network, and links to another AP ("Client", "Mesh Point").
        if status or not str(info.get("mode", "")).startswith("Master"):
            continue
        status, assoc = ubus.call("iwinfo", "assoclist", {"device": dev})
        if status:
            continue
        found = True
        for sta in assoc.get("results") or []:
            mac = normalize_mac(sta.get("mac"))
            if mac:
                clients.append(Client(mac, info.get("ssid") or None, band_of(info.get("frequency")),
                                      _dbm(sta.get("signal")), int(sta.get("inactive") or 0)))
    return found, clients


def _from_hostapd(ubus: _Ubus) -> tuple[bool, list[Client]]:
    """The same from ``hostapd.<interface>``, for systems without iwinfo in ubus."""
    found, clients = False, []
    for obj in ubus.objects("hostapd."):
        status, data = ubus.call(obj, "get_clients")
        if status or "clients" not in data:
            continue
        found = True
        status, info = ubus.call(obj, "get_status")
        ssid = None if status else info.get("ssid")
        for raw, sta in (data["clients"] or {}).items():
            mac = normalize_mac(raw)
            if mac and sta.get("assoc", True):
                clients.append(Client(mac, ssid or None, band_of(data.get("freq")), _dbm(sta.get("signal"))))
    return found, clients


def poll(host: str, user: str, password: str) -> ApResult:
    """Who is connected to this access point right now."""
    try:
        ubus = _Ubus(host)
        ubus.login(user, password)
        found, clients = _from_iwinfo(ubus)
        if not found or not clients:
            # Some vendor drivers list no stations in iwinfo: hostapd knows better.
            found_too, more = _from_hostapd(ubus)
            found, clients = found or found_too, clients or more
        if not found:
            return ApResult(False, "entra, pero no puede leer ninguna red Wi-Fi (¿le falta permiso al usuario, "
                                   "o tiene la Wi-Fi apagada?)")
        return ApResult(clients=clients)
    except LoginRejected as exc:
        return ApResult(False, str(exc), rejected=True)
    except ApError as exc:
        return ApResult(False, str(exc))
    except Exception as exc:  # an odd answer from one AP must not stop the run
        return ApResult(False, f"respuesta inesperada: {exc}"[:300])


def poll_all(targets: list[tuple[str, str, str, str]]) -> dict[str, ApResult]:
    """Poll [(key, host, user, password)] at the same time. Returns {key: result}."""
    if not targets:
        return {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = pool.map(lambda t: poll(*t[1:]), targets)
        return {t[0]: r for t, r in zip(targets, results)}


def nearest(results: dict[str, ApResult]) -> dict[str, tuple[str, Client]]:
    """{client MAC: (AP, client)}. A device that roamed can stay listed for some minutes
    in the AP it left: the AP that heard it last wins."""
    best: dict[str, tuple[str, Client]] = {}
    for ap, result in results.items():
        for c in result.clients:
            if c.mac not in best or c.inactive < best[c.mac][1].inactive:
                best[c.mac] = (ap, c)
    return best
