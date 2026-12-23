"""Synology DSM: Container Manager containers and Virtual Machine Manager VMs."""
import urllib.parse

from ..models.device import normalize_mac
from .docker import container
from .http import Client, LoginRejected
from .model import Guest, Snapshot

_AUTH, _DOCKER, _VMM, _INFO = "SYNO.API.Auth", "SYNO.Docker.Container", "SYNO.Virtualization.API.Guest", "SYNO.DSM.Info"

_LOGIN_ERRORS = {
    400: "usuario o contraseña incorrectos",
    401: "la cuenta está desactivada",
    402: "la cuenta no tiene permiso para entrar en DSM",
    403: "la cuenta pide verificación en dos pasos: usa una sin ella",
    404: "la cuenta pide verificación en dos pasos: usa una sin ella",
    406: "DSM obliga a la verificación en dos pasos para esta cuenta",
    407: "DSM ha bloqueado la IP de Homelab Hub (Panel de control > Seguridad > Protección)",
    408: "la contraseña ha caducado",
    409: "la contraseña ha caducado",
    410: "hay que cambiar la contraseña antes de usarla",
}


class _Dsm:
    def __init__(self, source):
        self.client = Client(source.url, verify_tls=source.verify_tls, timeout=20)
        query = urllib.parse.urlencode({"api": "SYNO.API.Info", "version": 1, "method": "query",
                                        "query": ",".join((_AUTH, _DOCKER, _VMM, _INFO))})
        self.apis = self.client.get(f"/webapi/query.cgi?{query}").get("data") or {}
        if _AUTH not in self.apis:
            raise RuntimeError("no parece un Synology: revisa la URL y el puerto (5000 o 5001)")
        self.sid = None

    def call(self, api: str, method: str, max_version: int | None = None, **params) -> dict:
        meta = self.apis[api]
        version = min(meta["maxVersion"], max_version or meta["maxVersion"])
        form = {"api": api, "version": version, "method": method, **params}
        if self.sid:
            form["_sid"] = self.sid
        return self.client.request(f"/webapi/{meta['path']}", form=form)  # POST: no password in the URL

    def login(self, user: str, password: str) -> None:
        answer = self.call(_AUTH, "login", 6, account=user, passwd=password, session="HomelabHub", format="sid")
        if not answer.get("success"):
            code = (answer.get("error") or {}).get("code")
            raise LoginRejected(_LOGIN_ERRORS.get(code, f"DSM rechaza el acceso (código {code})"))
        self.sid = answer["data"]["sid"]

    def logout(self) -> None:
        try:
            self.call(_AUTH, "logout", 6, session="HomelabHub")
        except RuntimeError:
            pass


def _error(answer: dict) -> str:
    code = (answer.get("error") or {}).get("code")
    return "la cuenta no es administradora" if code == 105 else f"código {code}"


def _vm(raw: dict) -> Guest:
    macs = [normalize_mac(n.get("mac")) for n in raw.get("vnics") or []]
    status = str(raw.get("status") or "").lower()
    return Guest(
        key=f"vm/{raw.get('guest_id') or raw.get('guest_name')}", kind="vm", name=raw.get("guest_name") or "VM",
        parent="host", status=status if status in ("running", "paused") else
        "stopped" if status in ("shutdown", "stopped", "shutoff") else "unknown",
        interfaces=[{"name": None, "mac": m, "ipv4": [], "ipv6": []} for m in macs if m],
        details={k: v for k, v in (("cores", raw.get("vcpu_num")),
                                   ("memory", (raw.get("vram_size") or 0) * 1024 * 1024)) if v},
    )


def _container(raw: dict) -> Guest:
    """As Docker lists them, except that the state can come as "status": "running" or as an
    inspect-like {"State": {"Running": true}}."""
    raw = {str(k).lower(): v for k, v in raw.items()}
    state = raw.get("state")
    if isinstance(state, dict):
        raw["state"] = "running" if state.get("Running") else "stopped"
    elif not state:
        raw["state"] = raw.pop("status", None)
    return container(raw, "host")


def fetch(source) -> Snapshot:
    from .docker import _host_interface
    dsm = _Dsm(source)
    dsm.login(source.username or "", source.secret or "")
    snap = Snapshot()
    try:
        model = None
        if _INFO in dsm.apis:
            model = ((dsm.call(_INFO, "getinfo", 2).get("data")) or {})
        os_name = " ".join(x for x in ("Synology", (model or {}).get("model"), (model or {}).get("version_string")) if x)
        snap.guests.append(Guest(key="host", kind="host", name=source.name, status="running", os="synology",
                                 os_name=os_name, interfaces=_host_interface(dsm.client.host),
                                 details={"platform": "synology"}))
        read = 0
        if _DOCKER in dsm.apis:
            answer = dsm.call(_DOCKER, "list", limit=-1, offset=0, type="all")
            if answer.get("success"):
                read += 1
                snap.guests += [_container(c) for c in answer["data"].get("containers") or []]
            else:
                snap.warnings.append(f"Container Manager: {_error(answer)}")
        if _VMM in dsm.apis:
            answer = dsm.call(_VMM, "list", additional="true")
            if answer.get("success"):
                read += 1
                snap.guests += [_vm(g) for g in answer["data"].get("guests") or []]
            else:
                snap.warnings.append(f"Virtual Machine Manager: {_error(answer)}")
        if not read:
            raise RuntimeError("; ".join(snap.warnings) or "no tiene Container Manager ni Virtual Machine Manager")
    finally:
        dsm.logout()
    return snap
