<script>
  import { onMount, onDestroy } from "svelte";
  import { querystring, replace } from "svelte-spa-router";
  import { get } from "../lib/api.js";
  import { addToast } from "../lib/stores.js";
  import { genericIcon } from "../lib/deviceIcons.js";
  import { KIND_LABELS, resolveDeviceIcon, resolveVirtIcon, virtGenericIcon } from "../lib/virtIcons.js";
  import VirtPanel from "../components/virt/VirtPanel.svelte";
  import DevicePanel from "../components/lan/DevicePanel.svelte";
  import AliasEditor from "../components/lan/AliasEditor.svelte";

  let all = [];          // every device, for the panel's "hangs from" list
  let rows = [];         // devices matching the search, plus the VMs and containers that are not on the LAN by themselves
  let virtNodes = [];    // every VM and container, for the panel
  let search = new URLSearchParams($querystring || "").get("q") || "";
  let onlyOnline = false;
  let role = "";
  let sortKey = "ip";
  let sortDir = 1;
  let selectedId = null;
  let loading = true;
  let icons = {};
  const iconFrom = {};
  let debounce;
  let refreshTimer;

  const ROLE_LABELS = { router: "router", switch: "switch", ap: "punto de acceso", host: "equipo" };

  function ipKey(ip) {
    if (!ip) return [Infinity];
    return ip.split(".").map(Number);
  }

  function cmp(a, b) {
    if (Array.isArray(a)) {
      for (let i = 0; i < Math.max(a.length, b.length); i++) {
        if ((a[i] ?? -1) !== (b[i] ?? -1)) return (a[i] ?? -1) - (b[i] ?? -1);
      }
      return 0;
    }
    return String(a ?? "").localeCompare(String(b ?? ""), "es", { numeric: true });
  }

  const SORTERS = {
    name: (d) => d.display_name.toLowerCase(),
    ip: (d) => ipKey(d.ipv4?.[0]),
    mac: (d) => d.mac_address,
    vendor: (d) => (d.vendor || "~").toLowerCase(),
    parent: (d) => `${d.parent_name || "~"} ${d.parent_port || ""}`,
    seen: (d) => d.last_seen || "",
    state: (d) => (d.online ? 0 : 1),
  };

  $: sorted = [...rows].sort((a, b) => sortDir * cmp(SORTERS[sortKey](a), SORTERS[sortKey](b)));
  $: shown = sorted.filter((d) => (!onlyOnline || d.online) && (!role || d.role === role || d.virt?.kind === role));
  $: onlineCount = rows.filter((d) => d.online).length;
  $: selected = all.find((d) => d.id === selectedId) || null;
  $: selectedVirt = virtNodes.find((n) => `v${n.id}` === selectedId) || null;

  // A VM or container without its own device (stopped, or behind its host's IP), as a row of the table.
  function virtRow(n) {
    return {
      id: `v${n.id}`, node: n, display_name: n.display_name, alias: n.alias, hostname: n.name, mac_address: n.macs[0] || "",
      ipv4: n.ipv4, ipv6: n.ipv6.map((a) => a.address), addresses: n.ipv6.map((a) => ({ ...a, family: 6 })),
      vendor: n.image || n.os_name || "", role: n.kind, parent_name: n.parent_name, online: n.status === "running",
      last_seen: n.status === "running" ? n.last_seen : null, virt: n,
    };
  }

  function setSort(key) {
    if (sortKey === key) sortDir = -sortDir;
    else { sortKey = key; sortDir = key === "seen" ? -1 : 1; }
  }

  async function load() {
    try {
      const [res, everything, virt, allVirt] = await Promise.all([
        get(`/devices${search.trim() ? `?q=${encodeURIComponent(search.trim())}` : ""}`),
        search.trim() ? get("/devices") : null,
        search.trim() ? get(`/virt/nodes?q=${encodeURIComponent(search.trim())}`) : null,
        get("/virt/nodes"),
      ]);
      all = everything ? everything.data : res.data;
      virtNodes = allVirt.data;
      // A machine with a device is already one row: add the device when only its virtual side matched.
      const found = (virt || allVirt).data;
      const matched = new Set(res.data.map((d) => d.id));
      const viaVirt = new Set(found.filter((n) => n.device_id && !matched.has(n.device_id)).map((n) => n.device_id));
      const known = new Set(all.map((d) => d.id));
      rows = [...res.data, ...all.filter((d) => viaVirt.has(d.id)), ...found.filter((n) => !known.has(n.device_id)).map(virtRow)];
      resolveIcons(rows);
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      loading = false;
    }
  }

  function resolveIcons(list) {
    for (const d of list) {
      // What the icon depends on: look for it again only when that changes
      const from = JSON.stringify([d.icon, d.role, d.device_type, d.alias, d.hostname, d.vendor, d.virt && [d.virt.icon, d.virt.os, d.virt.image, d.virt.name]]);
      if (iconFrom[d.id] === from) continue;
      iconFrom[d.id] = from;
      icons[d.id] ||= d.node ? virtGenericIcon(d.node) : genericIcon(d);
      (d.node ? resolveVirtIcon(d.node) : resolveDeviceIcon(d)).then((url) => {
        if (iconFrom[d.id] === from) icons = { ...icons, [d.id]: url };
      });
    }
    icons = icons;
  }

  function onSearch() {
    clearTimeout(debounce);
    debounce = setTimeout(() => {
      replace(search.trim() ? `/devices?q=${encodeURIComponent(search.trim())}` : "/devices");
      load();
    }, 250);
  }

  function fmtAgo(ts) {
    if (!ts) return "—";
    const t = new Date(/Z|\+/.test(ts) ? ts : ts + "Z");
    const mins = Math.round((Date.now() - t) / 60000);
    if (mins < 1) return "ahora";
    if (mins < 60) return `hace ${mins} min`;
    if (mins < 48 * 60) return `hace ${Math.round(mins / 60)} h`;
    return t.toLocaleDateString();
  }

  function bestIpv6(d) {
    const list = d.addresses?.filter((a) => a.family === 6 && a.current !== false) || [];
    const pick = list.find((a) => a.scope === "global") || list.find((a) => a.scope === "ula") || list[0];
    return pick ? { address: pick.address, more: list.length - 1 } : null;
  }

  // The search also finds a device by an address it had before: show which one.
  function oldMatches(d) {
    const q = search.trim().toLowerCase();
    return q ? d.addresses?.filter((a) => a.current === false && a.address.includes(q)) || [] : [];
  }

  function exportCsv() {
    const header = ["Nombre", "Alias", "Hostname", "MAC", "IPv4", "IPv6", "Fabricante", "Rol", "Conectado a", "Puerto", "En línea", "Última vez"];
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = shown.map((d) => [
      d.display_name, d.alias, d.hostname, d.mac_address, (d.ipv4 || []).join(" "), (d.ipv6 || []).join(" "),
      d.vendor, d.role, d.parent_name, d.parent_port, d.online ? "sí" : "no", d.last_seen,
    ].map(esc).join(","));
    const blob = new Blob(["\ufeff" + [header.map(esc).join(","), ...lines].join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `equipos-lan-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function highlight(text) {
    const q = search.trim();
    const s = String(text ?? "");
    const esc = (v) => v.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    if (!q) return esc(s);
    const i = s.toLowerCase().indexOf(q.toLowerCase());
    if (i < 0) return esc(s);
    return esc(s.slice(0, i)) + "<mark>" + esc(s.slice(i, i + q.length)) + "</mark>" + esc(s.slice(i + q.length));
  }

  onMount(() => {
    load();
    refreshTimer = setInterval(() => { if (!document.hidden && selectedId == null) load(); }, 60000);
  });
  onDestroy(() => { clearInterval(refreshTimer); clearTimeout(debounce); });
</script>

<div class="devices-page">
  <div class="toolbar">
    <h2>Equipos</h2>
    <input type="search" placeholder="Buscar por hostname, alias, IP o MAC" bind:value={search} on:input={onSearch} />
    <select bind:value={role}>
      <option value="">Todos los tipos</option>
      <option value="router">Router</option>
      <option value="switch">Switches</option>
      <option value="ap">Puntos de acceso</option>
      <option value="host">Equipos</option>
      <option value="vm">Máquinas virtuales</option>
      <option value="lxc">LXC</option>
      <option value="oci">OCI</option>
      <option value="docker">Docker</option>
    </select>
    <label class="toggle"><input type="checkbox" bind:checked={onlyOnline} /> Solo en línea</label>
    <button class="secondary" on:click={exportCsv} disabled={!shown.length}>Exportar CSV</button>
  </div>
  <p class="count">
    {shown.length} {shown.length === 1 ? "equipo" : "equipos"}{#if search.trim()}{" "}que coinciden con «{search.trim()}»{/if}
    · {onlineCount} en línea
  </p>

  <div class="body">
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th></th>
            <th class="sortable" on:click={() => setSort("name")}>Nombre {sortKey === "name" ? (sortDir > 0 ? "▲" : "▼") : ""}</th>
            <th class="sortable" on:click={() => setSort("ip")}>IPv4 {sortKey === "ip" ? (sortDir > 0 ? "▲" : "▼") : ""}</th>
            <th>IPv6</th>
            <th class="sortable" on:click={() => setSort("mac")}>MAC {sortKey === "mac" ? (sortDir > 0 ? "▲" : "▼") : ""}</th>
            <th class="sortable" on:click={() => setSort("vendor")}>Fabricante {sortKey === "vendor" ? (sortDir > 0 ? "▲" : "▼") : ""}</th>
            <th class="sortable" on:click={() => setSort("parent")}>Conectado a {sortKey === "parent" ? (sortDir > 0 ? "▲" : "▼") : ""}</th>
            <th class="sortable" on:click={() => setSort("seen")}>Visto {sortKey === "seen" ? (sortDir > 0 ? "▲" : "▼") : ""}</th>
          </tr>
        </thead>
        <tbody>
          {#each shown as d (d.id)}
            {@const v6 = bestIpv6(d)}
            {@const old = oldMatches(d)}
            <tr class:selected={d.id === selectedId} class:offline={!d.online} on:click={() => (selectedId = d.id)}>
              <td class="icon-cell">
                <span class="state" class:on={d.online} title={d.online ? "En línea" : "Desconectado"}></span>
                <img src={icons[d.id]} alt="" width="22" height="22" />
              </td>
              <td>
                <div class="name"><AliasEditor device={d.node ? { ...d, id: d.node.id } : d} endpoint={d.node ? "/virt/nodes" : "/devices"} html={highlight(d.display_name)} on:saved={load} /></div>
                {#if d.alias && d.hostname}<small class="muted">{@html highlight(d.hostname)}</small>{/if}
                {#if d.virt && (d.node || d.virt.kind !== "host")}<small class="role">{KIND_LABELS[d.virt.kind]}</small>{:else if d.role !== "host"}<small class="role">{ROLE_LABELS[d.role] || d.role}</small>{/if}
              </td>
              <td>
                {#each d.ipv4 || [] as ip}<div><code>{@html highlight(ip)}</code></div>{:else}<span class="muted">—</span>{/each}
                {#each old.filter((a) => a.family === 4) as a}<div class="muted"><small>antes</small> <code>{@html highlight(a.address)}</code></div>{/each}
              </td>
              <td>
                {#if v6}<code class="v6">{@html highlight(v6.address)}</code>{#if v6.more > 0} <small class="muted">+{v6.more}</small>{/if}
                {:else}<span class="muted">—</span>{/if}
                {#each old.filter((a) => a.family === 6) as a}<div class="muted"><small>antes</small> <code class="v6">{@html highlight(a.address)}</code></div>{/each}
              </td>
              <td>{#if d.mac_address}<code>{@html highlight(d.mac_address)}</code>{:else}<span class="muted">—</span>{/if}</td>
              <td class="vendor">{d.vendor || ""}</td>
              <td>
                {#if d.parent_name}{d.parent_name}{#if d.parent_port} <small class="muted">· {d.parent_port}</small>{/if}
                {:else if d.role === "router" || d.node}<span class="muted">—</span>
                {:else}<span class="warn">sin ubicar</span>{/if}
              </td>
              <td class="nowrap">{fmtAgo(d.last_seen)}</td>
            </tr>
          {:else}
            <tr><td colspan="8" class="empty">
              {#if loading}Cargando…{:else if search.trim()}Nada coincide con «{search.trim()}».{:else}Todavía no hay equipos. Lanza un escaneo en <a href="#/discovery">Descubrimiento</a>.{/if}
            </td></tr>
          {/each}
        </tbody>
      </table>
    </div>
    {#if selected}
      <DevicePanel device={selected} devices={all} on:close={() => (selectedId = null)} on:saved={load} />
    {:else if selectedVirt}
      <VirtPanel node={selectedVirt} nodes={virtNodes} on:close={() => (selectedId = null)} on:select={(e) => {
        const target = virtNodes.find((n) => n.id === e.detail);
        selectedId = target?.device_id && all.some((d) => d.id === target.device_id) ? target.device_id : `v${e.detail}`;
      }} on:saved={load} />
    {/if}
  </div>
</div>

<style>
  .devices-page { display: flex; flex-direction: column; height: calc(100vh - 110px); }
  .toolbar { display: flex; gap: 0.75rem; align-items: center; flex-wrap: wrap; }
  .toolbar h2 { margin: 0 1rem 0 0; font-size: 1.3rem; }
  .toolbar input[type="search"] { flex: 1; min-width: 240px; margin: 0; }
  .toolbar select { width: auto; margin: 0; }
  .toolbar button { width: auto; margin: 0; padding: 0.4rem 0.8rem; }
  .toggle { display: flex; align-items: center; gap: 0.3rem; margin: 0; white-space: nowrap; }
  .toggle input { margin: 0; }
  .count { font-size: 0.85rem; color: var(--pico-muted-color, #64748b); margin: 0.4rem 0; }
  .body { flex: 1; display: flex; gap: 0.75rem; min-height: 0; }
  .table-wrap { flex: 1; overflow: auto; }
  table { font-size: 0.85rem; margin: 0; }
  th { position: sticky; top: 0; background: var(--pico-background-color, #fff); z-index: 1; white-space: nowrap; }
  th.sortable { cursor: pointer; user-select: none; }
  td { vertical-align: top; }
  tbody tr { cursor: pointer; }
  tbody tr:hover td { background: rgba(59, 130, 246, 0.12); }
  tr.selected td { background: rgba(59, 130, 246, 0.25); }
  tr.offline td { opacity: 0.6; }
  .icon-cell { white-space: nowrap; width: 48px; }
  .icon-cell img { vertical-align: middle; object-fit: contain; box-sizing: content-box; padding: 2px; border-radius: 5px; background: var(--app-icon-background); }
  .state { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #cbd5e1; margin-right: 4px; vertical-align: middle; }
  .state.on { background: #16a34a; }
  .name { font-weight: 600; }
  .muted { color: var(--pico-muted-color, #64748b); }
  .warn { color: var(--app-warn-color); }
  .role { display: inline-block; margin-left: 0.3rem; padding: 0 0.3rem; border-radius: 4px; background: var(--app-badge-info-background); color: var(--app-badge-info-color); font-size: 0.7rem; }
  code { font-size: 0.8rem; white-space: nowrap; }
  code.v6 { white-space: normal; word-break: break-all; display: inline-block; min-width: 11rem; }
  .vendor { overflow-wrap: anywhere; min-width: 7rem; }
  .nowrap { white-space: nowrap; }
  .empty { text-align: center; color: var(--pico-muted-color, #64748b); padding: 2rem; }
  :global(.devices-page mark) { background: #fde68a; color: #000; padding: 0; }
</style>
