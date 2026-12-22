"""MAC tables of switches without SNMP, read from their own web interface.

There is no documented API: each driver repeats the requests that the switch's web page
makes. Drivers only log in, read and log out. A firmware update can break them.
"""
import base64
import http.client
import json
import socket
import urllib.parse

from ..models.device import normalize_mac
from .snmp import SwitchTable

TIMEOUT = 8
MAX_PAGES = 50


class WebError(Exception):
    """The switch did not give what was expected."""


class LoginRejected(WebError):
    """The switch refused this login. Do not retry it: these switches lock the account."""


class _Client:
    """JSON over HTTP with the session cookies the switch sets.

    Written on a plain socket because the tiny web servers in these switches are picky:
    the Cudy only accepts ``X-CSRF-Token`` spelled exactly like that (urllib changes the
    case), and headers and body go in one packet, as a browser sends them.
    """

    def __init__(self, host: str):
        self.host = host
        self.cookies: dict[str, str] = {}

    def request(self, path: str, body=None, headers: dict | None = None):
        method = "GET" if body is None else "POST"
        data = b"" if body in (None, "") else json.dumps(body, separators=(",", ":")).encode()
        head = {"Host": self.host, "Connection": "keep-alive", "User-Agent": "Mozilla/5.0 homelab-hub",
                "Accept": "application/json, text/plain, */*", "X-Requested-With": "XMLHttpRequest",
                "Origin": f"http://{self.host}", "Referer": f"http://{self.host}/",
                "Content-Type": "application/json; charset=UTF-8"}
        if body is not None:
            head["Content-Length"] = str(len(data))
        if self.cookies:
            head["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        head.update(headers or {})
        raw = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in head.items()) + "\r\n"
        where = path.split("?")[0]
        try:
            name, _, port = self.host.partition(":")
            with socket.create_connection((name, int(port or 80)), timeout=TIMEOUT) as sock:
                sock.sendall(raw.encode("latin-1") + data)
                resp = http.client.HTTPResponse(sock, method=method)
                resp.begin()
                text = resp.read().decode("utf-8", "replace")
        except (OSError, http.client.HTTPException) as exc:
            raise WebError(f"la web no responde en {where} ({exc or type(exc).__name__})") from exc
        for value in resp.headers.get_all("Set-Cookie") or []:
            key, _, val = value.split(";")[0].partition("=")
            self.cookies[key.strip()] = val.strip()
        try:
            return json.loads(text)
        except ValueError as exc:
            raise WebError(f"respuesta inesperada de {where} (HTTP {resp.status}; ¿otro modelo?)") from exc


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


# --- Cudy HS108ES1 ---------------------------------------------------------------------

_CUDY_REJECTED = {85: "usuario o contraseña incorrectos", 86: "usuario o contraseña incorrectos"}
_CUDY_PAGE = 5                 # rows per page that the web page asks for


def _cudy(client: _Client, user: str, password: str) -> list[tuple[str, str]]:
    # Same escaping as JavaScript's encodeURIComponent.
    answer = client.request("/login.cgi", [urllib.parse.quote(v, safe="!~*'()") for v in (user, password)])
    code = answer[0] if isinstance(answer, list) and answer else answer
    code = int(code) if str(code).lstrip("-").isdigit() else code
    if code == 87:
        raise WebError("demasiadas sesiones abiertas en el switch")
    if code != 0 or len(answer) < 2:
        raise LoginRejected(_CUDY_REJECTED.get(code, f"acceso rechazado (código {code})"))
    token = str(answer[1])
    session = {"Cookie": f"token={token}", "X-CSRF-Token": token}
    try:
        rows: dict[str, str] = {}
        total, page = 1, 1
        while len(rows) < total and page <= MAX_PAGES * 10:
            # asks for [page, rows per page]; answers [total, [mac, vlan, port, type], ...]
            answer = client.request("/mac_get.cgi", [page, _CUDY_PAGE], session)
            if answer == -1:
                raise WebError("el switch no reconoce la sesión")
            if not isinstance(answer, list) or not answer or not isinstance(answer[0], int):
                raise WebError("la tabla MAC no tiene el formato esperado")
            total = answer[0]
            new = {str(e[0]): str(e[2]) for e in answer[1:] if str(e[0]) not in rows}
            if not new:
                break
            rows.update(new)
            page += 1
        if len(rows) < total * 0.8:  # some change while reading is normal, this is not
            raise WebError(f"tabla MAC incompleta ({len(rows)} de {total})")
        return [(port, mac) for mac, port in rows.items()]
    finally:
        try:
            client.request("/logout.cgi", "", session)
        except WebError:
            pass


# Chosen for switches that have neither SNMP nor a MAC table (e.g. Netgear GS308EP).
NO_TABLE = "none"

# driver name -> function(client, user, password) returning (port, MAC) rows
DRIVERS = {"tenda": _tenda, "cudy": _cudy}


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
