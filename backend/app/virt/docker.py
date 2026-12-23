"""Docker Engine API (through a read-only socket proxy) and Portainer.

Both return the same container JSON; Unraid and Synology return something close to it.
"""
import urllib.parse

from ..models.device import normalize_mac
from .http import Client, HttpError
from .model import Guest, Snapshot


def _status(state) -> str:
    state = str(state or "").lower()
    if state in ("running", "paused"):
        return state
    return "running" if state == "restarting" else "stopped"


def _lower_keys(value) -> dict:
    """Docker says IPAddress, others ipAddress: compare in lower case."""
    return {str(k).lower(): v for k, v in value.items()} if isinstance(value, dict) else {}


def interfaces(network_settings) -> list[dict]:
    out = []
    for name, net in (_lower_keys(network_settings).get("networks") or {}).items():
        net = _lower_keys(net)
        v4, v6, mac = net.get("ipaddress"), net.get("globalipv6address"), normalize_mac(net.get("macaddress"))
        if v4 or v6 or mac:
            out.append({"name": name, "mac": mac, "ipv4": [v4] if v4 else [], "ipv6": [v6] if v6 else []})
    return out


def ports(items) -> list[dict]:
    """Published ports, without the IPv6 duplicate Docker lists for each one."""
    seen = {}
    for item in items or []:
        p = _lower_keys(item)
        public, private, proto = p.get("publicport"), p.get("privateport"), str(p.get("type") or "tcp").lower()
        if public:
            seen[(public, private, proto)] = {"public": public, "private": private, "proto": proto}
    return [seen[k] for k in sorted(seen, key=lambda k: (k[0], k[2]))]


def container(raw: dict, parent: str, prefix: str = "docker") -> Guest:
    c = _lower_keys(raw)
    names = c.get("names") or [c.get("name")]
    cid = str(c.get("id") or "").split(":")[-1]
    name = str(names[0] or cid[:12]).lstrip("/")
    labels = c.get("labels") if isinstance(c.get("labels"), dict) else {}
    details = {
        "ports": ports(c.get("ports")),
        "stack": labels.get("com.docker.compose.project"),
        "net_mode": _lower_keys(c.get("hostconfig")).get("networkmode"),
        "icon_url": labels.get("net.unraid.docker.icon"),
        "status_text": c.get("status"),
    }
    return Guest(key=f"{prefix}/{name}", kind="docker", name=name, parent=parent, status=_status(c.get("state")),
                 image=c.get("image"), container_id=cid or None, interfaces=interfaces(c.get("networksettings")),
                 details={k: v for k, v in details.items() if v})


def fetch_docker(source) -> Snapshot:
    # tcp://host:2375 is how Docker itself writes it
    client = Client(source.url.strip().replace("tcp://", "http://", 1), verify_tls=source.verify_tls)
    snap = Snapshot()
    info = {}
    try:
        info = client.get("/info")
    except HttpError:
        pass  # the proxy does not allow it: only the system name is lost
    snap.guests.append(Guest(key="host", kind="host", name=source.name, status="running", os="docker",
                             os_name=info.get("OperatingSystem"), interfaces=_host_interface(client.host),
                             details={"platform": "docker"}))
    snap.guests += [container(c, "host") for c in client.get("/containers/json?all=1")]
    return snap


def _host_interface(host: str | None) -> list[dict]:
    from .match import resolve_ipv4  # late import: match uses the models
    ip = resolve_ipv4(host)
    return [{"name": None, "mac": None, "ipv4": [ip], "ipv6": []}] if ip else []


def _environment_host(env: dict, portainer_host: str | None) -> str | None:
    """Where an environment's Docker runs: its own address, or Portainer's for the local socket."""
    url = env.get("URL") or ""
    if url.startswith("unix:") or url.startswith("npipe:"):
        return portainer_host
    for value in (url, env.get("PublicURL") or ""):
        host = urllib.parse.urlsplit(value if "://" in value else f"//{value}").hostname
        if host:
            return host
    return None


def fetch_portainer(source) -> Snapshot:
    client = Client(source.url, {"X-API-Key": source.secret or ""}, source.verify_tls)
    snap = Snapshot()
    for env in client.get("/api/endpoints"):
        if env.get("Type") not in (1, 2, 4):  # Docker, agent and edge agent; the rest is Kubernetes, Azure...
            continue
        key = f"env{env['Id']}"
        try:
            items = client.get(f"/api/endpoints/{env['Id']}/docker/containers/json?all=1")
        except (HttpError, RuntimeError) as exc:
            snap.warnings.append(f"{env.get('Name')}: {exc}")
            snap.guests.append(Guest(key=key, kind="host", name=env.get("Name") or key, status="unknown", os="docker",
                                     details={"platform": "docker", "stale": True}))
            continue
        # The agent's address can be internal to Docker ("tasks.agent"): then there is no IP to match.
        snap.guests.append(Guest(key=key, kind="host", name=env.get("Name") or key, status="running", os="docker",
                                 interfaces=_host_interface(_environment_host(env, client.host)),
                                 details={"platform": "docker"}))
        snap.guests += [container(c, key, f"{key}/docker") for c in items]
    return snap
