"""Unraid (7.2 or later, or with the Connect plugin): Docker containers and VMs, by GraphQL."""
from .docker import container
from .http import Client
from .model import Guest, Snapshot

_INFO = "query { info { os { hostname distro release } } }"
_DOCKER = """query { docker { containers {
  id names image state status labels hostConfig { networkMode } networkSettings
  ports { privatePort publicPort type } } } }"""
_VMS = "query { vms { domain { id name state } } }"

_VM_STATES = {"RUNNING": "running", "IDLE": "running", "PAUSED": "paused", "PMSUSPENDED": "paused",
              "SHUTDOWN": "stopped", "SHUTOFF": "stopped", "CRASHED": "stopped"}


def _query(client: Client, query: str) -> dict:
    answer = client.request("/graphql", body={"query": query})
    if answer.get("errors"):
        raise RuntimeError(str(answer["errors"][0].get("message"))[:200])
    return answer.get("data") or {}


def fetch(source) -> Snapshot:
    from .docker import _host_interface
    client = Client(source.url.strip().removesuffix("/graphql"), {"x-api-key": source.secret or ""},
                    source.verify_tls, timeout=20)
    snap = Snapshot()
    os_name = "Unraid"
    try:
        info = (_query(client, _INFO).get("info") or {}).get("os") or {}
        os_name = " ".join(x for x in ("Unraid", info.get("release")) if x)
    except RuntimeError:
        pass  # the key has no access to INFO: only the version is lost
    snap.guests.append(Guest(key="host", kind="host", name=source.name, status="running", os="unraid", os_name=os_name,
                             interfaces=_host_interface(client.host), details={"platform": "unraid"}))
    read = 0
    try:
        items = (_query(client, _DOCKER).get("docker") or {}).get("containers") or []
        snap.guests += [container(c, "host") for c in items]
        read += 1
    except RuntimeError as exc:
        snap.warnings.append(f"Docker: {exc}")
    try:
        for vm in (_query(client, _VMS).get("vms") or {}).get("domain") or []:
            # The API gives neither MAC nor IP: the device on the LAN is matched by name
            snap.guests.append(Guest(key=f"vm/{vm['id']}", kind="vm", name=vm.get("name") or vm["id"], parent="host",
                                     status=_VM_STATES.get(vm.get("state"), "unknown"), interfaces=[]))
        read += 1
    except RuntimeError as exc:
        snap.warnings.append(f"Máquinas virtuales: {exc}")
    if not read:
        raise RuntimeError("; ".join(snap.warnings))
    return snap
