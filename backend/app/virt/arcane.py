"""Arcane (getarcane.app): the containers of its own Docker and of every agent, with an API key."""
import ipaddress
import urllib.parse

from .docker import _host_interface, container
from .http import Client, HttpError
from .model import Guest, Snapshot

_LOCAL = "0"  # id of the Docker that Arcane itself runs on
_PAGE = 100


def _pages(client: Client, path: str) -> list[dict]:
    items: list[dict] = []
    while True:
        sep = "&" if "?" in path else "?"
        answer = client.get(f"{path}{sep}start={len(items)}&limit={_PAGE}")
        batch = answer.get("data") or []
        items += batch
        total = (answer.get("pagination") or {}).get("totalItems") or 0
        if not batch or len(items) >= total:
            return items


def _address(env: dict, arcane_host: str | None) -> str | None:
    """Where the environment's Docker is, or None when Arcane does not know."""
    if env.get("id") == _LOCAL:
        return arcane_host
    url = urllib.parse.urlsplit(env.get("apiUrl") or "")
    return url.hostname if url.scheme in ("http", "https") else None  # edge:// and agent:// are only names


def _seen_from(env: dict) -> str | None:
    """The address an agent connects from ("ip" or "ip:port"). Only a hint: behind a reverse
    proxy it is the proxy's."""
    remote = str((env.get("agentHost") or {}).get("publicIp") or "")
    for value in (remote, remote.rsplit(":", 1)[0].strip("[]")):
        try:
            return str(ipaddress.IPv4Address(value))
        except ValueError:
            pass
    return None


def fetch(source) -> Snapshot:
    client = Client(source.url.strip().rstrip("/").removesuffix("/api"), {"X-API-Key": source.secret or ""},
                    source.verify_tls, timeout=20)
    base = "/api/agents"
    try:
        envs = _pages(client, base)
    except HttpError as exc:
        if exc.status != 404:
            raise
        base = "/api/environments"  # its name before Arcane 3
        envs = _pages(client, base)
    snap = Snapshot()
    for env in envs:
        if env.get("enabled") is False or env.get("localDockerEnabled") is False:
            continue
        key, name = f"env{env['id']}", env.get("name") or f"Arcane {env['id']}"
        details = {"platform": "docker", "hostname": (env.get("agentHost") or {}).get("hostname"),
                   "seen_from": _seen_from(env) if env["id"] != _LOCAL else None}
        host = Guest(key=key, kind="host", name=name, status="running", os="docker", details=details)
        snap.guests.append(host)
        try:
            items = _pages(client, f"{base}/{env['id']}/containers?includeHidden=true&includeInternal=true")
        except RuntimeError as exc:
            snap.warnings.append(f"{name}: {exc}")
            host.status, host.details["stale"] = "unknown", True
            continue
        host.interfaces = _host_interface(_address(env, client.host))
        snap.guests += [container(c, key, f"{key}/docker") for c in items]
    if not envs:
        snap.warnings.append("la clave no ve ningún entorno: dale permiso para listar Environments y Containers")
    return snap
