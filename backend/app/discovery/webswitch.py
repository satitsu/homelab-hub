"""MAC tables of switches without SNMP, read from their own web interface.

There is no documented API: each driver repeats the requests that the switch's web page
makes. Drivers only log in, read and log out. A firmware update can break them.
"""
import base64
import hashlib
import http.client
import json
import re
import socket
import time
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
        """Send ``body`` as JSON (None = GET) and return the JSON answer."""
        data = None if body is None else b"" if body == "" else json.dumps(body, separators=(",", ":")).encode()
        status, text = self.send(path, data, "application/json; charset=UTF-8", headers)
        try:
            return json.loads(text)
        except ValueError as exc:
            raise WebError(f"respuesta inesperada de {path.split('?')[0]} (HTTP {status}; ¿otro modelo?)") from exc

    def send(self, path: str, data: bytes | None = None, content_type: str | None = None,
             headers: dict | None = None) -> tuple[int, str]:
        """One request (GET without ``data``, else POST). Returns (HTTP status, text)."""
        method = "GET" if data is None else "POST"
        head = {"Host": self.host, "Connection": "keep-alive", "User-Agent": "Mozilla/5.0 homelab-hub",
                "Accept": "application/json, text/plain, */*", "X-Requested-With": "XMLHttpRequest",
                "Origin": f"http://{self.host}", "Referer": f"http://{self.host}/"}
        if content_type:
            head["Content-Type"] = content_type
        if data is not None:
            head["Content-Length"] = str(len(data))
        if self.cookies:
            head["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        head.update(headers or {})
        raw = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in head.items()) + "\r\n"
        where = path.split("?")[0]
        try:
            name, _, port = self.host.partition(":")
            with socket.create_connection((name, int(port or 80)), timeout=TIMEOUT) as sock:
                sock.sendall(raw.encode("latin-1") + (data or b""))
                resp = http.client.HTTPResponse(sock, method=method)
                resp.begin()
                text = resp.read().decode("utf-8", "replace")
        except (OSError, http.client.HTTPException) as exc:
            raise WebError(f"la web no responde en {where} ({exc or type(exc).__name__})") from exc
        for value in resp.headers.get_all("Set-Cookie") or []:
            key, _, val = value.split(";")[0].partition("=")
            self.cookies[key.strip()] = val.strip()
        return resp.status, text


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


# --- Cudy GS1024E, GS108ES2 --------------------------------------------------------------
# They answer SNMP, but do not publish their MAC table there.

_CUDY_GS_END = ("5", "7")      # first field of the answer: last rows of the table
_CUDY_GS_BATCHES = 4           # batches of 16 rows that the web page asks for at a time


def _logon_error(html: str) -> str | None:
    """The error code that the login page carries, or None if it is not the login page."""
    if "logon.cgi" not in html:
        return None
    m = re.search(r"logonInfo\s*=\s*new Array\(\s*(\d+)", html)
    return m.group(1) if m else "0"


def _port_from_bitmap(bitmap: str) -> str:
    """0x1000000 -> "24". A trunk has several bits: use its first port."""
    bits = int(bitmap, 16)
    return str((bits & -bits).bit_length() - 1)


def _cudy_gs(client: _Client, user: str, password: str) -> list[tuple[str, str]]:
    _, page = client.send("/index.html")
    if "sha256" in page:       # newer firmware: the page sends the hash of the password
        password = hashlib.sha256(password.encode()).hexdigest()
    form = urllib.parse.urlencode({"username": user, "password": password, "logon": "Login"}).encode()
    _, answer = client.send("/logon.cgi", form, "application/x-www-form-urlencoded")
    error = _logon_error(answer)
    if error in (None, "0"):   # not clear from the answer: is the home page open to us?
        status, home = client.send("/homepage.html")
        error = _logon_error(home) if status == 200 else "?"
    if error == "2":
        raise WebError("demasiadas sesiones abiertas en el switch")
    if error is not None:
        raise LoginRejected("usuario o contraseña incorrectos" if error == "1" else "acceso rechazado")
    try:
        rows: dict[str, str] = {}
        batches, deadline = 0, time.monotonic() + 60
        # The switch reads its table in the background. An answer is "<state>;<rows>;" and
        # then "vlan,mac,port bitmap,age;" for each row; no rows = not ready yet.
        _, text = client.send(f"/freshdynamicmac.cgi?firstreq=1&times={_CUDY_GS_BATCHES}")
        while time.monotonic() < deadline:
            fields = [f.strip() for f in text.split(";")]
            if len(fields) < 2 or not fields[0].isdigit() or not fields[1].isdigit():
                raise WebError("la tabla MAC no tiene el formato esperado")
            state, count = fields[0], int(fields[1])
            for entry in fields[2:2 + count]:
                parts = entry.split(",")
                if len(parts) >= 3 and int(parts[2], 16):
                    rows[parts[1]] = _port_from_bitmap(parts[2])
            if state in _CUDY_GS_END:
                return [(port, mac) for mac, port in rows.items()]
            batches += count > 0
            if count and batches % _CUDY_GS_BATCHES == 0:
                _, text = client.send(f"/freshdynamicmac.cgi?firstreq=0&times={_CUDY_GS_BATCHES}")
            else:
                time.sleep(0.08)
                _, text = client.send("/dynamicmacentry.xml")
        raise WebError("el switch no terminó de enviar su tabla MAC")
    finally:
        try:
            # The Logout button sends the session in the address too.
            client.send("/logout.cgi?" + "; ".join(f"{k}={v}" for k, v in client.cookies.items()).replace(" ", "%20"))
        except WebError:
            pass


# Chosen for switches that have neither SNMP nor a MAC table (e.g. Netgear GS308EP).
NO_TABLE = "none"

# driver name -> function(client, user, password) returning (port, MAC) rows
DRIVERS = {"tenda": _tenda, "cudy": _cudy, "cudy_gs": _cudy_gs}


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
