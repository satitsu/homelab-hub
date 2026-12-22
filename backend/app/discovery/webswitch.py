"""MAC tables of switches without SNMP, read from their own web interface.

There is no documented API: each driver repeats the requests that the switch's web page
makes. Drivers only log in, read and log out. A firmware update can break them.
"""
import base64
import http.cookiejar
import json
import urllib.error
import urllib.parse
import urllib.request

from ..models.device import normalize_mac
from .snmp import SwitchTable

TIMEOUT = 8
MAX_PAGES = 50


class WebError(Exception):
    """The switch did not give what was expected."""


class LoginRejected(WebError):
    """The switch refused this login. Do not retry it: these switches lock the account."""


class _Client:
    """JSON over HTTP with the session cookies the switch sets."""

    def __init__(self, host: str):
        self.base = host if "://" in host else f"http://{host}"
        # No proxy: the switch is on the LAN.
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, path: str, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data,
                                     headers={"Content-Type": "application/json; charset=UTF-8"})
        try:
            with self.opener.open(req, timeout=TIMEOUT) as resp:
                text = resp.read().decode("utf-8", "replace")
        except (urllib.error.URLError, OSError) as exc:
            raise WebError(f"la web no responde ({getattr(exc, 'reason', exc)})") from exc
        try:
            return json.loads(text)
        except ValueError as exc:
            raise WebError("respuesta inesperada de la web (¿sesión caducada u otro modelo?)") from exc


# --- Tenda TEG2208D, TEG2210P ----------------------------------------------------------

_TENDA_BUSY = {"140": "demasiadas sesiones abiertas en el switch",
               "149": "acceso bloqueado temporalmente", "152": "acceso bloqueado temporalmente"}
_TENDA_REJECTED = {"101": "usuario o contraseña incorrectos", "150": "acceso bloqueado hasta restablecer la contraseña",
                   "init": "el switch pide cambiar la contraseña inicial"}


def tenda_password(password: str) -> str:
    """Base64, then every second character shifted back by one, as the login page does."""
    encoded = base64.b64encode(password.encode()).decode()
    return "".join(chr(ord(c) - 1) if i % 2 else c for i, c in enumerate(encoded))


def _tenda(client: _Client, user: str, password: str) -> list[tuple[str, str]]:
    answer = client.request("/goform/userLogin", {"username": user, "password": tenda_password(password)})
    code = str(answer.get("errCode")) if isinstance(answer, dict) else "?"
    if code in _TENDA_BUSY:
        raise WebError(_TENDA_BUSY[code])
    if code != "0":
        raise LoginRejected(_TENDA_REJECTED.get(code, f"acceso rechazado (código {code})"))
    try:
        rows: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for index in range(MAX_PAGES):
            page = client.request("/goform/getMacAddr?" + urllib.parse.urlencode({"index": index}))
            if not isinstance(page, dict) or not isinstance(page.get("list"), list):
                raise WebError("la tabla MAC no tiene el formato esperado")
            new = [r for r in ((str(e.get("port")), str(e.get("mac"))) for e in page["list"]) if r not in seen]
            if not new:
                break
            seen.update(new)
            rows.extend(new)
        return rows
    finally:
        # The switch allows few sessions at a time: always leave.
        try:
            client.request("/goform/loginout")
        except WebError:
            pass


# driver name -> function(client, user, password) returning (port, MAC) rows
DRIVERS = {"tenda": _tenda}


def poll(driver: str, host: str, user: str, password: str, switch_mac: str) -> SwitchTable:
    """Read the MAC table. Raises LoginRejected; any other failure is in the result."""
    table = SwitchTable(mac=switch_mac)
    try:
        rows = DRIVERS[driver](_Client(host), user, password)
    except LoginRejected:
        raise
    except WebError as exc:
        table.ok, table.error = False, f"{host}: {exc}"
        return table
    for port, raw in rows:
        mac = normalize_mac(raw)
        if mac and mac != switch_mac:
            table.ports.setdefault(port, set()).add(mac)
    return table
