"""Run every discovery source and merge the results into the devices table."""
import ipaddress
import json
import logging
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

from ..models import db, AccessPoint, Device, DeviceAddress, DiscoveryRun, Setting
from ..routes.devices import add_address, devices_by_ip, remove_device
from ..virt import engine as virt_engine
from . import enrich, local_scan, openwrt, snmp, technitium, topology, unifi, webswitch
from .observation import Observation, SourceResult

log = logging.getLogger("homelab_hub.discovery")

# For the uplink, the most specific source wins: a switch port beats "behind the gateway".
# "wifi" is the access point itself saying who is connected to it right now.
# "web" (MAC table read from the switch's web page) is worth the same as "snmp".
PARENT_PRIORITY = ["manual", "wifi", "lldp", "snmp", "unifi", "fdb"]

# Placement of a device that left the access point: kept until any source knows better.
WIFI_LAST = "wifi-last"
STALE_MS = 60_000

_run_lock = threading.Lock()


def _parent_rank(source: str | None) -> int:
    source = "snmp" if source == "web" else source
    return PARENT_PRIORITY.index(source) if source in PARENT_PRIORITY else len(PARENT_PRIORITY)


def _now():
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _set_parent(device: Device, parent: Device | None, port: str | None, source: str) -> None:
    if parent is None or parent.id == device.id or device.parent_locked:
        return
    if device.parent_id and _parent_rank(source) > _parent_rank(device.parent_source):
        return
    # refuse loops
    node = parent
    while node is not None:
        if node.id == device.id:
            return
        node = node.parent
    device.parent_id, device.parent_port, device.parent_source = parent.id, port, source


def _safe(name: str, fn, *args, **kwargs) -> SourceResult:
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # one broken source must not stop the others
        log.warning("discovery source %s failed: %s", name, exc)
        return SourceResult(name, ok=False, error=str(exc)[:300])


def _default_gateway_ip() -> str | None:
    try:
        out = subprocess.run(["ip", "-j", "route", "show", "default"], capture_output=True, text=True, timeout=5).stdout
        routes = json.loads(out or "[]")
        return routes[0].get("gateway") if routes else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def drop_address_hostnames() -> int:
    """Clear discovered hostnames that are really addresses (left by older versions)."""
    fixed = 0
    for d in Device.query.filter(Device.hostname.isnot(None)).all():
        if d.hostname_source != "manual" and enrich.clean_hostname(d.hostname, short=False) is None:
            d.hostname, d.hostname_source = None, None
            fixed += 1
    return fixed


def _own_credential(sw: Device) -> "snmp.Credential | None":
    """The SNMP login set on this switch itself, if any."""
    if sw.snmp_version == "3" and sw.snmp_v3_user:
        return snmp.Credential(version="3", user=sw.snmp_v3_user, auth_pass=sw.snmp_v3_auth_pass or "",
                               priv_pass=sw.snmp_v3_priv_pass or "", auth_proto=sw.snmp_v3_auth_proto or "",
                               priv_proto=sw.snmp_v3_priv_proto or "")
    if sw.snmp_community and sw.snmp_version != "3":
        return snmp.Credential(version=sw.snmp_version or "2c", community=sw.snmp_community)
    return None


SAME_MACHINE = "misma máquina"


def _lan_score(device: Device) -> tuple[int, int]:
    """Prefer the router entry that carries the LAN gateway address (private IPv4), not the
    WAN one, then the one with more devices hanging from it."""
    private = any(ipaddress.ip_address(ip).is_private for ip in device.ipv4())
    return (0 if private else 1, -len(device.children))


def merge_duplicate_routers() -> int:
    """A gateway can show up with two MACs (e.g. the UCG's LAN and WAN/switch MACs): one
    marked as router from the default route, the other by UniFi. Keep one router, the one
    with the LAN address; the others hang from it as "same device", and their children
    move to it. Also fixes an earlier fold that kept the WAN entry."""
    routers = Device.query.filter_by(role="router").all()
    folded = Device.query.filter_by(parent_port=SAME_MACHINE).all()
    group = routers + [d for d in folded if d not in routers]
    if len(group) < 2:
        return 0
    group.sort(key=lambda r: (*_lan_score(r), r.id))
    keep, merged = group[0], 0
    keep_ips = set(keep.ipv4())
    for other in group[1:]:
        same_name = other.display_name.strip().lower() == keep.display_name.strip().lower()
        if not (same_name or keep_ips & set(other.ipv4()) or other.parent_port == SAME_MACHINE
                or keep.parent_port == SAME_MACHINE):
            continue  # genuinely another router
        for child in list(other.children):
            if not child.parent_locked and child is not keep:
                child.parent_id = keep.id
        other.role = "host"
        other.parent_id, other.parent_port, other.parent_source = keep.id, SAME_MACHINE, "unifi"
        merged += 1
    if keep.role != "router" or keep.parent_port == SAME_MACHINE:
        keep.role = "router"
        keep.parent_id = keep.parent_port = keep.parent_source = None
    return merged


def router_macs() -> set[str]:
    """Every MAC of the router, including the extra ones folded into it: switches learn
    the router under its LAN MAC, which may be one of those."""
    rows = Device.query.filter((Device.role == "router") | (Device.parent_port == SAME_MACHINE)).all()
    return {d.mac_address for d in rows}


def _poll_web(sw: Device, host: str | None) -> "tuple[snmp.SwitchTable | None, dict]":
    """Read a switch's MAC table from its web page. Returns (table or None, status)."""
    def failed(error):
        return None, {"ok": False, "error": error}

    if sw.web_driver == webswitch.NO_TABLE:
        return None, {"ok": True, "note": "sin tabla MAC: lo que cuelga de él se deduce"}
    if not host:
        return failed("falta la IP de gestión")
    if not sw.web_password:
        return failed("falta la contraseña de la web")
    if sw.web_login_error:
        return failed(f"{sw.web_login_error}. No se reintenta hasta que vuelvas a guardar el acceso")
    try:
        table = webswitch.poll(sw.web_driver, host, sw.web_user or "admin", sw.web_password, sw.mac_address)
    except webswitch.LoginRejected as exc:
        sw.web_login_error = str(exc)
        db.session.commit()
        return failed(str(exc))
    except Exception as exc:  # an odd answer from one switch must not stop the run
        log.warning("web poll of %s failed: %s", host, exc)
        return failed(str(exc)[:300])
    if not table.ok:
        return failed(table.error)
    return table, {"ok": True, "error": None, "ports": len(table.ports), "lldp": 0, "login": "web"}


def hang_from_opaque_switches(readable_macs: set[str]) -> int:
    """Switches whose MAC table cannot be read (e.g. Netgear GS308EP): what shares their
    port on the switch or router above must be behind them, so hang it from them, without
    a port. If two such switches share a port there is no way to tell, and nothing moves.
    Returns the number of devices moved."""
    by_port: dict[tuple[int, str], list[Device]] = {}
    for sw in Device.query.filter_by(role="switch").all():
        if sw.mac_address not in readable_macs and sw.parent_id and sw.parent_port:
            by_port.setdefault((sw.parent_id, sw.parent_port), []).append(sw)
    moved = 0
    for (parent_id, port), opaque in by_port.items():
        if len(opaque) != 1 or port == SAME_MACHINE:
            continue
        sw = opaque[0]
        for d in Device.query.filter_by(parent_id=parent_id, parent_port=port).all():
            if d.id == sw.id or d.parent_locked or d.role == "router":
                continue
            d.parent_id, d.parent_port, d.parent_source = sw.id, None, "fdb"
            moved += 1
    return moved


def read_openwrt_aps() -> tuple[dict[str, openwrt.ApResult], dict]:
    """Ask every access point for its Wi-Fi clients. Returns ({AP MAC: result}, summary)."""
    entries = AccessPoint.query.all()
    by_ip = devices_by_ip() if entries else {}
    default_user, default_password = Setting.get("openwrt_user") or "root", Setting.get("openwrt_password")
    status: dict[str, dict] = {}
    targets: dict[str, tuple[AccessPoint, str]] = {}      # {MAC: (entry, name)}
    logins = []
    for entry in entries:
        device = by_ip.get(entry.host)
        error = None
        if device is None:
            error = "no se ha visto ningún equipo con esta IP"
        elif device.mac_address in targets:
            error = f"es el mismo equipo que {targets[device.mac_address][0].host}"
        elif not (entry.password or default_password):
            error = "falta la contraseña"
        elif entry.login_error:
            error = f"{entry.login_error}. No se reintenta hasta que vuelvas a guardar el acceso"
        if device is not None and device.role == "host":
            device.role = "ap"
        if error:
            status[entry.host] = {"ok": False, "error": error, "name": device.display_name if device else None}
        else:
            targets[device.mac_address] = (entry, device.display_name)
            logins.append((device.mac_address, entry.host, entry.username or default_user,
                           entry.password or default_password))
    hosts = {mac: entry.host for mac, (entry, _) in targets.items()}
    ids = {mac: entry.id for mac, (entry, _) in targets.items()}
    db.session.commit()      # don't hold the database while the access points answer
    results = openwrt.poll_all(logins)
    for mac, res in results.items():
        status[hosts[mac]] = {"ok": res.ok, "error": res.error, "name": targets[mac][1], "mac": mac,
                              "clients": len({c.mac for c in res.clients})}
        if res.rejected:     # by id: the user may have removed it meanwhile
            AccessPoint.query.filter_by(id=ids[mac]).update({"login_error": res.error})
    db.session.commit()
    return results, {"ok": all(s["ok"] for s in status.values()), "skipped": not status, "aps": status}


def release_wifi_clients(results: dict[str, openwrt.ApResult], unifi_ok: bool) -> None:
    """Devices placed by an access point that no longer lists them: keep them there (a phone
    that is away), but let any other source move them (a laptop now on a cable)."""
    listed = {c.mac for res in results.values() for c in res.clients}
    by_ip = devices_by_ip()
    current = {by_ip[ap.host].id for ap in AccessPoint.query.all() if ap.host in by_ip}
    read = {d.id for d in Device.query.filter(Device.mac_address.in_([m for m, r in results.items() if r.ok])).all()}
    for d in Device.query.filter_by(parent_source="wifi").all():
        # The others were placed by UniFi, which places them again right after this.
        # If their access point just failed to answer, wait.
        answered = d.parent_id in read if d.parent_id in current else unifi_ok
        if d.mac_address not in listed and answered:
            d.parent_source = WIFI_LAST


def place_wifi_clients(clients: dict[str, tuple[str, openwrt.Client]], now: datetime) -> dict[str, int]:
    """Hang every Wi-Fi client {MAC: (AP MAC, client)} from its access point. MACs that nothing else has seen are
    left out (e.g. the per-band addresses of a Wi-Fi 7 device, which are not its LAN MAC).
    Returns {AP MAC: how many were left out}."""
    devices = {d.mac_address: d for d in Device.query.all()}
    unknown: dict[str, int] = {}
    for mac, (ap_mac, client) in clients.items():
        device = devices.get(mac)
        if device is None:
            unknown[ap_mac] = unknown.get(ap_mac, 0) + 1
            continue
        _set_parent(device, devices.get(ap_mac), client.port(), "wifi")
        device.last_seen, device.online = now, True
    return unknown


def _is_customised(d: Device) -> bool:
    """The user put something of their own in it."""
    return bool(d.alias or d.icon or d.notes or d.parent_locked or d.hardware_id or d.vm_id
                or "manual" in (d.hostname_source, d.device_type_source, d.parent_source)
                or any(a.source == "manual" for a in d.addresses))


def forget_old_devices(now: datetime, present: set[str]) -> int:
    """Delete plain devices not seen for the days in the settings. Never the network gear,
    anything customised, nor a MAC that some source still knows (``present``): it would
    come back in the next run. Returns how many were deleted."""
    days = Setting.get_int("forget_after_days", 30)
    if days <= 0:
        return 0
    cutoff = now - timedelta(days=days)
    old = []
    for d in Device.query.filter_by(role="host").all():
        seen = _as_utc(d.last_seen or d.first_seen)
        if (seen is not None and seen < cutoff and d.mac_address not in present
                and d.parent_port != SAME_MACHINE and not d.children and not _is_customised(d)):
            old.append(d)
    for d in old:
        remove_device(d)
    return len(old)


def confirm_ipv6(started: datetime) -> None:
    """Ask the IPv6 addresses that no source mentioned in this run whether they still answer:
    UniFi only lists the last few of each client, and a quiet one is not an old one."""
    silent = {}
    for d in Device.query.filter_by(online=True).all():
        for a in d.addresses:
            if (a.family == 6 and a.scope != "link-local" and a.source != "manual"
                    and (a.last_seen is None or _as_utc(a.last_seen) < started)):
                silent[a.id] = (a.address, d.mac_address)
    db.session.commit()  # don't hold the database while they answer
    alive = local_scan.answering_ipv6(silent.values())
    ids = [i for i, target in silent.items() if target in alive]
    for a in DeviceAddress.query.filter(DeviceAddress.id.in_(ids)).all():
        a.last_seen, a.current = _now(), True


def retire_addresses() -> None:
    """Mark as old the addresses a device no longer uses, and forget the oldest of them.

    An address is old when it has not been seen for a while and, meanwhile, the device has been
    seen on another one of the same kind, or another device has taken it. A device that is
    just switched off keeps its last one. Addresses typed by the user are never touched."""
    grace = timedelta(minutes=max(1, Setting.get_int("offline_after_minutes", 30)))
    keep = max(0, Setting.get_int("old_addresses_kept", 3))
    never = datetime.min.replace(tzinfo=timezone.utc)

    def seen(a: DeviceAddress) -> datetime:
        return _as_utc(a.last_seen) or never

    devices = Device.query.all()
    last_use: dict[str, datetime] = {}
    for d in devices:
        for a in d.addresses:
            if a.scope != "link-local":     # those can repeat, e.g. fe80::1
                last_use[a.address] = max(last_use.get(a.address, never), seen(a))
    for d in devices:
        newest: dict[tuple, datetime] = {}
        for a in d.addresses:
            newest[a.family, a.scope] = max(newest.get((a.family, a.scope), never), seen(a))
        for a in d.addresses:
            latest = max(newest[a.family, a.scope], last_use.get(a.address, never))
            a.current = a.source == "manual" or latest - seen(a) <= grace
        for family in (4, 6):
            old = sorted((a for a in d.addresses if a.family == family and not a.current), key=seen, reverse=True)
            for a in old[keep:]:
                d.addresses.remove(a)       # delete-orphan


def merge(observations: list[Observation], now: datetime) -> tuple[set[int], int]:
    """Apply observations to Device rows. Returns (ids seen online, number of new devices)."""
    devices = {d.mac_address: d for d in Device.query.all()}
    online_ids: set[int] = set()
    new = 0
    pending_parents: list[tuple[Device, Observation]] = []
    for obs in observations:
        device = devices.get(obs.mac)
        if device is None:
            device = Device(mac_address=obs.mac, role="host", first_seen=now)
            db.session.add(device)
            devices[obs.mac] = device
            new += 1
        for ip in obs.ipv4:
            add_address(device, ip, obs.source, obs.online)
        for ip in obs.ipv6:
            try:
                add_address(device, ip, obs.source, obs.online)
            except ValueError:
                pass
        device.set_field("hostname", enrich.clean_hostname(obs.hostname) or enrich.clean_hostname(obs.name, short=False), obs.source)
        if obs.device_type and obs.source != "unifi":
            device.set_field("device_type", obs.device_type, obs.source)
        if obs.vendor and not device.vendor:
            device.vendor = obs.vendor
        if obs.role and device.role == "host" and device.parent_port != SAME_MACHINE:
            device.role = obs.role
        if obs.online:
            device.last_seen = now
            device.online = True
        if obs.parent_mac:
            pending_parents.append((device, obs))
    db.session.flush()
    for device, obs in pending_parents:
        _set_parent(device, devices.get(obs.parent_mac), obs.parent_port, "wifi" if obs.wifi else obs.source)
    online_ids = {d.id for d in devices.values() if d.online and _as_utc(d.last_seen) == now}
    return online_ids, new


def run_discovery() -> DiscoveryRun | None:
    """One full pass. Must run inside an app context. Returns None if a run is already going."""
    if not _run_lock.acquire(blocking=False):
        return None
    try:
        return _run()
    finally:
        _run_lock.release()


def _run() -> DiscoveryRun:
    now = _now()
    run = DiscoveryRun(started_at=now, status="running")
    db.session.add(run)
    db.session.commit()
    sources: dict[str, dict] = {}
    drop_address_hostnames()

    results = [
        _safe("technitium", technitium.fetch, Setting.get("technitium_url"), Setting.get("technitium_token")),
        _safe("unifi", unifi.fetch, Setting.get("unifi_url"), Setting.get("unifi_api_key"),
              Setting.get("unifi_site"), Setting.get_bool("unifi_verify_tls")),
        _safe("arp", local_scan.scan,
              [s.strip() for s in Setting.get("scan_subnets").split(",") if s.strip()],
              Setting.get("scan_interface"), Setting.get_bool("arp_enabled"), Setting.get_bool("ndp_enabled")),
    ]
    # Before anything is placed: whoever left its access point can then be moved by the rest.
    wifi, sources["wifi"] = read_openwrt_aps()
    unifi_result = next(r for r in results if r.name == "unifi")
    release_wifi_clients(wifi, unifi_result.ok)
    # A device that went to a UniFi AP can stay listed for a while in the one it left.
    on_unifi = {obs.mac for obs in unifi_result.observations if obs.wifi}
    wifi_clients = {mac: (ap, c) for mac, (ap, c) in openwrt.nearest(wifi).items()
                    if not (mac in on_unifi and c.inactive > STALE_MS)}
    observations: list[Observation] = []
    for res in results:
        sources[res.name] = res.summary()
        observations.extend(res.observations)
    # Order does not matter: Device.set_field keeps the value from the best source.
    online_ids, new = merge(observations, now)

    # Router: if nobody is marked as router yet, the default gateway is.
    if not Device.query.filter_by(role="router").first():
        gw = _default_gateway_ip()
        if gw:
            match = next((d for d in Device.query.all() if gw in d.ipv4()), None)
            if match:
                match.role = "router"

    merge_duplicate_routers()

    # Save now: SNMP polling below can take a while (timeouts), and with SQLite an open
    # write transaction would block every save from the UI until the run ends.
    db.session.commit()

    # SNMP topology
    switches = Device.query.filter(Device.role.in_(["switch", "router", "ap"])).all()
    # Logins tried, in order, on switches without their own: the default communities
    # ("mine,public"), then the default SNMPv3 users.
    defaults = [snmp.Credential(community=c.strip()) for c in Setting.get("snmp_default_community").split(",")
                if c.strip()] + snmp.parse_v3_list(Setting.get("snmp_v3_defaults"))
    tables, snmp_status, web_macs = [], {}, set()
    for sw in switches:
        host = sw.management_ip or (sw.ipv4()[0] if sw.ipv4() else None)
        if sw.web_driver:
            table, snmp_status[sw.display_name] = _poll_web(sw, host)
            if table:
                tables.append(table)
                web_macs.add(sw.mac_address)
            continue
        own = _own_credential(sw)
        candidates = [own] if own else defaults
        if not candidates or not host or sw.role == "ap" and not own:
            continue
        table, used = None, None
        for i, cred in enumerate(candidates):
            table = snmp.poll(host, cred, sw.mac_address)
            if table.ok:
                used = i
                break
        status = {"ok": table.ok, "error": table.error, "ports": len(table.ports), "lldp": len(table.lldp)}
        if table.ok and not table.ports and sw.role == "switch":
            status["note"] = "responde por SNMP, pero no publica su tabla MAC"
        if table.ok:
            status["login"] = table.credential.label() + (f", {used + 1} de {len(candidates)}" if not own else "")
            if own and own.version == "3":
                # Remember the detected protocols so the next run logs in at the first try.
                sw.snmp_v3_auth_proto = sw.snmp_v3_auth_proto or (table.credential.auth_proto or None)
                sw.snmp_v3_priv_proto = sw.snmp_v3_priv_proto or (table.credential.priv_proto or None)
        elif len(candidates) > 1:
            status["error"] = f"ninguno de los {len(candidates)} accesos SNMP responde en {host}"
        snmp_status[sw.display_name] = status
        if table.ok:
            tables.append(table)
            if table.sysname:
                sw.set_field("hostname", enrich.clean_hostname(table.sysname, short=False), "snmp")
    sources["snmp"] = {"ok": all(s["ok"] for s in snmp_status.values()), "skipped": not snmp_status,
                       "switches": snmp_status}
    if tables:
        routers = router_macs()
        root = Device.query.filter_by(role="router").order_by(Device.id).first()
        by_mac = {d.mac_address: d for d in Device.query.all()}
        lldp_children = set()
        for t in tables:
            for _, chassis, _, _ in t.lldp:
                lldp_children.add(chassis)
        placed = topology.infer(tables, routers)
        for mac, (parent_mac, port) in placed.items():
            device = by_mac.get(mac)
            if device is None:
                device = Device(mac_address=mac, role="host", first_seen=now)
                db.session.add(device)
                db.session.flush()
                by_mac[mac] = device
                new += 1
            source = "lldp" if mac in lldp_children and device.role in ("switch", "router", "ap") else (
                "web" if parent_mac in web_macs else "snmp")
            # LLDP names the router by its chassis MAC, which may be one of the extra
            # entries folded into it (e.g. the UCG's WAN MAC): hang from the router itself.
            parent = root if parent_mac in routers and root is not None else by_mac.get(parent_mac)
            _set_parent(device, parent, port, source)
        # MACs that every switch sees only on its uplink are above all of them: plugged into
        # the router (or an unmanaged switch on it). Hang them from the router, as a weak
        # guess that UniFi or a manual placement can still improve, and drop the switch
        # placement an earlier run may have left on them.
        if root is not None:
            for mac in topology.above_switches(tables, routers, placed):
                device = by_mac.get(mac)
                if device is None or device.parent_locked or device.role not in ("host", "ap") or device.id == root.id:
                    continue
                if device.parent_id is None or device.parent_source in ("snmp", "web", "fdb"):
                    if device.parent_id != root.id:
                        device.parent_id, device.parent_port, device.parent_source = root.id, None, "fdb"

    db.session.flush()
    for ap_mac, count in place_wifi_clients(wifi_clients, now).items():
        next(s for s in sources["wifi"]["aps"].values() if s.get("mac") == ap_mac)["unknown"] = count
    signals = {obs.mac: obs.wifi_signal for obs in observations if obs.wifi_signal is not None}
    signals.update({mac: c.signal for mac, (_, c) in wifi_clients.items()})
    for d in Device.query.all():
        d.wifi_signal = signals.get(d.mac_address)

    db.session.flush()
    hang_from_opaque_switches({t.mac for t in tables if t.ports})

    # Anything that still hangs from an extra router entry moves to the router itself.
    merge_duplicate_routers()

    # Vendor and reverse DNS
    devices = Device.query.all()
    for d in devices:
        if not d.vendor:
            vendor = enrich.vendor_for(d.mac_address)
            if vendor:
                d.vendor = vendor
            elif enrich.is_random_mac(d.mac_address):
                d.vendor = "MAC privada (aleatoria)"
    if Setting.get_bool("rdns_enabled"):
        need = {d.ipv4()[0]: d for d in devices if d.ipv4() and d.hostname_source in (None, "arp", "ndp", "dns")}
        db.session.commit()  # same reason: don't hold the database while DNS answers
        try:
            for ip, name in enrich.reverse_dns(list(need)).items():
                need[ip].set_field("hostname", name, "dns")
            sources["dns"] = {"ok": True, "count": len(need)}
        except Exception as exc:
            sources["dns"] = {"ok": False, "error": str(exc)[:300]}

    # Offline marking
    cutoff = now - timedelta(minutes=Setting.get_int("offline_after_minutes", 30))
    for d in devices:
        last = _as_utc(d.last_seen)
        if d.online and (last is None or last < cutoff):
            d.online = False

    if Setting.get_bool("ndp_enabled"):
        confirm_ipv6(now)
    retire_addresses()

    # Not when nothing answered: then it is the scan that fails, not the devices that left.
    if online_ids:
        present = {obs.mac for obs in observations} | set(wifi_clients)
        for t in tables:
            present.update(*t.ports.values())
        forgotten = forget_old_devices(now, present)
        if forgotten:
            sources["forgotten"] = {"ok": True, "count": forgotten}

    run.finished_at = _now()
    run.devices_seen = len(online_ids)
    run.devices_new = new
    failed = [n for n, s in sources.items() if not s.get("ok") and not s.get("skipped")]
    run.status = "ok" if not failed else ("error" if len(failed) == len(sources) else "partial")
    run.log = json.dumps(sources)
    db.session.commit()
    return run


def start_background_thread(app, run_in_thread: bool = True) -> threading.Thread | None:
    """Start the periodic scheduler (call once, from the WSGI entry point)."""
    def loop():
        time.sleep(15)  # let the server finish starting
        while True:
            with app.app_context():
                interval = max(1, Setting.get_int("interval_minutes", 10))
                try:
                    if Setting.get_bool("discovery_enabled"):
                        run_discovery()
                except Exception:
                    log.exception("discovery run failed")
                    db.session.rollback()
                try:
                    # After the LAN: machines are matched with the devices just seen.
                    if Setting.get_bool("discovery_enabled"):
                        virt_engine.run()
                except Exception:
                    log.exception("virtualization run failed")
                    db.session.rollback()
                finally:
                    db.session.remove()
            time.sleep(interval * 60)

    if not run_in_thread:
        return None
    thread = threading.Thread(target=loop, name="discovery", daemon=True)
    thread.start()
    return thread


def run_now_in_background(app) -> bool:
    """Trigger a run without blocking the request. False if one is already running."""
    if _run_lock.locked():
        return False

    def job():
        with app.app_context():
            try:
                run_discovery()
            except Exception:
                log.exception("discovery run failed")
                db.session.rollback()
            finally:
                db.session.remove()

    threading.Thread(target=job, name="discovery-now", daemon=True).start()
    return True
