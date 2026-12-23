"""Read every virtualization source and store the result."""
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from ..models import db, VirtNode, VirtSource
from ..routes.devices import add_address
from . import arcane, docker, match, proxmox, synology, unraid
from .http import LoginRejected
from .model import Snapshot

log = logging.getLogger("homelab_hub.virt")

FETCHERS = {
    "proxmox": proxmox.fetch,
    "synology": synology.fetch,
    "unraid": unraid.fetch,
    "docker": docker.fetch_docker,
    "portainer": docker.fetch_portainer,
    "arcane": arcane.fetch,
}
# A container that is recreated keeps its alias and icon if it comes back within this time.
FORGET_AFTER = timedelta(days=30)

_lock = threading.Lock()


def _fetch(source) -> Snapshot | Exception:
    try:
        return FETCHERS[source.kind](source)
    except Exception as exc:  # one broken source must not stop the others
        log.warning("virtualization source %s failed: %s", source.name, exc)
        return exc


def _store(source: VirtSource, snap: Snapshot, now: datetime) -> None:
    existing = {n.key: n for n in source.nodes}
    stale_hosts = {g.key for g in snap.guests if g.details.get("stale")}
    for guest in snap.guests:
        node = existing.get(guest.key)
        if node is None:
            node = VirtNode(key=guest.key, kind=guest.kind or guest.key.split("/")[0].replace("qemu", "vm"), name=guest.name)
            source.nodes.append(node)
            existing[guest.key] = node
        node.name, node.status = guest.name, guest.status
        node.kind = guest.kind or node.kind
        node.os = guest.os or node.os
        node.os_name = guest.os_name or node.os_name
        node.image = guest.image or node.image
        node.vmid = guest.vmid
        node.container_id = guest.container_id
        details = {k: v for k, v in guest.details.items() if k != "stale"}
        fresh = guest.interfaces
        if fresh is None:  # not read this time (node down): keep the last known ones
            fresh = node.interfaces()
        elif guest.kind != "docker":
            # A stopped guest reports no addresses: keep the last ones, by MAC
            old = {i.get("mac"): i for i in node.interfaces() if i.get("mac")}
            for iface in fresh:
                last = old.get(iface.get("mac"))
                if last and not iface["ipv4"] and not iface["ipv6"]:
                    iface["ipv4"], iface["ipv6"] = last["ipv4"], last["ipv6"]
        details["interfaces"] = fresh
        node.details = json.dumps(details)
        node.last_seen, node.missing_since = now, None
    db.session.flush()

    keys = {g.key for g in snap.guests}
    for guest in snap.guests:
        parent = existing.get(guest.parent)
        existing[guest.key].parent_id = parent.id if parent else None
    for key, node in list(existing.items()):
        if key in keys:
            continue
        if key.split("/")[0] in stale_hosts:  # its host did not answer: nothing is known about it
            node.status = "unknown"
            node.parent_id = existing[key.split("/")[0]].id
            continue
        node.missing_since = node.missing_since or now
        if node.missing_since.replace(tzinfo=timezone.utc) < now - FORGET_AFTER:
            source.nodes.remove(node)


def _feed_devices(nodes: list[VirtNode]) -> None:
    """Give the LAN device the name and the IPv6 its hypervisor knows."""
    for node in nodes:
        if node.device is None or node.device_match != "mac" or node.status != "running":
            continue
        node.device.set_field("hostname", node.name, "virt")
        for iface in node.interfaces():
            if iface.get("mac") != node.device.mac_address:
                continue
            for ip in iface["ipv4"] + iface["ipv6"]:
                try:
                    add_address(node.device, ip, "virt")
                except ValueError:
                    pass


def visible_nodes() -> list[VirtNode]:
    """Nodes of the map. Hosts and containers another source already shows are left out."""
    nodes = VirtNode.query.filter(VirtNode.missing_since.is_(None)).all()
    return [n for n in nodes if not n.info.get("hidden")]


def relink() -> None:
    nodes = VirtNode.query.filter(VirtNode.missing_since.is_(None)).order_by(VirtNode.id).all()
    kinds = {s.id: s.kind for s in VirtSource.query.all()}
    by_key = {(n.source_id, n.key): n for n in nodes}
    for node in nodes:  # containers moved to another machine: back to their own host first
        if node.kind == "docker":
            own = by_key.get((node.source_id, node.key.split("/")[0] if node.key.count("/") > 1 else "host"))
            node.parent_id = own.id if own else node.parent_id
    match.link_devices(nodes)
    _feed_devices(nodes)
    hidden = match.link_hosts(nodes, kinds)
    for node in nodes:
        info = node.info
        if bool(info.get("hidden")) != (node.id in hidden):
            info["hidden"] = node.id in hidden
            node.details = json.dumps(info)


def run(source_id: int | None = None) -> bool:
    """Read all enabled sources (or just one). Must run inside an app context.
    False if another run is going on."""
    if not _lock.acquire(blocking=source_id is not None, timeout=60 if source_id is not None else -1):
        return False
    try:
        query = VirtSource.query.filter_by(enabled=True) if source_id is None else VirtSource.query.filter_by(id=source_id)
        # A refused login is only tried again when the user saves it: NAS block the address.
        wanted = [SimpleNamespace(id=s.id, kind=s.kind, name=s.name, url=s.url, username=s.username, secret=s.secret,
                                  verify_tls=s.verify_tls) for s in query.all() if not s.login_rejected]
        db.session.commit()  # nothing is held in the database while the network answers
        if wanted:
            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(_fetch, wanted))
            now = datetime.now(timezone.utc)
            for item, result in zip(wanted, results):
                source = db.session.get(VirtSource, item.id)
                if source is None:
                    continue  # deleted meanwhile
                source.last_run = now
                source.last_ok = isinstance(result, Snapshot)
                if source.last_ok:
                    source.last_message = "; ".join(result.warnings) or None
                    _store(source, result, now)
                else:
                    source.last_message = str(result)[:300]
                    source.login_rejected = isinstance(result, LoginRejected)
        db.session.flush()
        relink()
        db.session.commit()
        return True
    except Exception:
        db.session.rollback()
        raise
    finally:
        _lock.release()


def running() -> bool:
    return _lock.locked()


def run_in_background(app) -> bool:
    if _lock.locked():
        return False

    def job():
        with app.app_context():
            try:
                run()
            except Exception:
                log.exception("virtualization run failed")
            finally:
                db.session.remove()

    threading.Thread(target=job, name="virt-now", daemon=True).start()
    return True
