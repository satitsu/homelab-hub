<script>
  import { onMount, onDestroy } from "svelte";
  import { get, put, post } from "../lib/api.js";
  import { addToast } from "../lib/stores.js";
  import VirtSources from "../components/virt/VirtSources.svelte";
  import AliasEditor from "../components/lan/AliasEditor.svelte";
  import WifiAps from "../components/lan/WifiAps.svelte";

  let settings = null;
  let secrets = { technitium_token: "", unifi_api_key: "", snmp_v3_defaults: "" };
  let status = null;
  let switches = [];
  let newSwitchQuery = "";
  let saving = false;
  let timer;
  let wifiResults = {};

  // Switches without SNMP whose MAC table is read from their web interface.
  const WEB_METHODS = { tenda: "Web Tenda", cudy: "Web Cudy HS108ES1", cudy_gs: "Web Cudy GS1024E/GS108ES2", none: "Sin tabla MAC" };

  const sourceLabels = {
    technitium: "Technitium (DHCP)",
    unifi: "UniFi",
    arp: "Escaneo ARP / NDP",
    snmp: "Switches (SNMP o web)",
    wifi: "Wi-Fi (APs OpenWRT)",
    dns: "DNS inverso",
    forgotten: "Borrados por llevar demasiado sin verse",
  };

  async function load() {
    settings = (await get("/discovery/settings")).data;
    await Promise.all([loadStatus(), loadSwitches()]);
  }

  async function loadStatus() {
    const previous = status?.last_run?.id, wasRunning = status?.last_run?.status === "running";
    status = (await get("/discovery/status")).data;
    // Only when a run ends: this is polled every few seconds.
    const run = status.last_run;
    if (run && run.status !== "running" && (run.id !== previous || wasRunning)) wifiResults = run.log.wifi?.aps || {};
  }

  async function loadSwitches() {
    const res = await get("/devices");
    switches = sortSwitches(res.data
      .filter((d) => d.role === "switch" || d.role === "router")
      .map(editable));
  }

  // Order of the switch table, remembered in this browser.
  const SORTS = { name: "Nombre", ip: "IP", mac: "MAC" };
  let sortKey = localStorage.getItem("discoverySwitchSort") || "ip";
  if (!(sortKey in SORTS)) sortKey = "ip";
  let sortDir = localStorage.getItem("discoverySwitchSortDir") === "-1" ? -1 : 1;

  function sortSwitches(list) {
    const value = {
      name: (d) => d.display_name,
      ip: (d) => d._sortIp,
      mac: (d) => d.mac_address,
    }[sortKey];
    return [...list].sort((a, b) => {
      const x = value(a), y = value(b);
      if (!x || !y) return (x ? 0 : 1) - (y ? 0 : 1);  // without IP: always last
      return sortDir * x.localeCompare(y, "es", { numeric: true, sensitivity: "base" });
    });
  }

  function applySort() {
    localStorage.setItem("discoverySwitchSort", sortKey);
    localStorage.setItem("discoverySwitchSortDir", String(sortDir));
    switches = sortSwitches(switches);
  }

  function aliasSaved(e) {
    // Only the name changes: keep what is typed and not saved yet in the row.
    const { id, alias, display_name } = e.detail;
    switches = sortSwitches(switches.map((s) => (s.id === id ? { ...s, alias, display_name } : s)));
  }

  function editable(d) {
    // _sortIp: the saved IP, so that a row does not move while its IP is being typed.
    return { ...d, _sortIp: d.management_ip || d.ipv4?.[0] || "", snmp_version: d.snmp_version || "2c", _community: d.snmp_community || "",
      _method: d.web_driver || d.snmp_version || "2c", _webuser: d.web_user || "", _webpass: "",
      _v3user: d.snmp_v3_user || "", _v3auth: "", _v3priv: "" };
  }

  function asBool(v) {
    return String(v).toLowerCase() === "true";
  }

  async function save() {
    saving = true;
    try {
      const body = {
        discovery_enabled: settings.discovery_enabled,
        interval_minutes: settings.interval_minutes,
        scan_subnets: settings.scan_subnets,
        scan_interface: settings.scan_interface,
        arp_enabled: settings.arp_enabled,
        ndp_enabled: settings.ndp_enabled,
        rdns_enabled: settings.rdns_enabled,
        offline_after_minutes: settings.offline_after_minutes,
        old_addresses_kept: settings.old_addresses_kept,
        forget_after_days: settings.forget_after_days,
        technitium_url: settings.technitium_url,
        unifi_url: settings.unifi_url,
        unifi_site: settings.unifi_site,
        unifi_verify_tls: settings.unifi_verify_tls,
        snmp_default_community: settings.snmp_default_community,
      };
      // Secrets are only sent when typed, so saving does not wipe them.
      for (const [k, v] of Object.entries(secrets)) if (v) body[k] = v;
      settings = (await put("/discovery/settings", body)).data;
      secrets = { technitium_token: "", unifi_api_key: "", snmp_v3_defaults: "" };
      addToast("Ajustes guardados", "success");
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      saving = false;
    }
  }

  async function clearSecret(key) {
    settings = (await put("/discovery/settings", { [key]: "" })).data;
    addToast("Clave borrada", "success");
  }

  async function runNow() {
    try {
      await post("/discovery/run", {});
      addToast("Descubrimiento en marcha", "info");
      setTimeout(loadStatus, 1000);
    } catch (e) {
      addToast(e.message, "error");
    }
  }

  async function saveSwitch(sw) {
    const web = sw._method in WEB_METHODS;
    const body = { management_ip: sw.management_ip || null, role: sw.role, web_driver: web ? sw._method : null };
    if (web) {
      if (sw._method === "none") return putSwitch(sw, body);
      body.web_user = sw._webuser.trim() || null;
      if (sw._webpass) body.web_password = sw._webpass;
      return putSwitch(sw, body);
    }
    body.snmp_version = sw._method;
    body.snmp_community = sw._community.trim() || null;
    if (sw._method === "3") {
      body.snmp_v3_user = sw._v3user.trim() || null;
      // Passwords are only sent when typed, so saving does not wipe them.
      if (sw._v3auth) body.snmp_v3_auth_pass = sw._v3auth;
      if (sw._v3priv) body.snmp_v3_priv_pass = sw._v3priv;
      // A new user or password: detect the protocols again.
      if (sw._v3auth || sw._v3priv || body.snmp_v3_user !== (sw.snmp_v3_user || null)) {
        body.snmp_v3_auth_proto = null;
        body.snmp_v3_priv_proto = null;
      }
    }
    return putSwitch(sw, body);
  }

  async function putSwitch(sw, body) {
    try {
      const saved = (await put(`/devices/${sw.id}`, body)).data;
      addToast(`${sw.display_name} guardado`, "success");
      // Refresh only this row: the others may have changes not saved yet.
      switches = sortSwitches(switches.map((s) => (s.id === sw.id ? editable(saved) : s))
        .filter((s) => s.role === "switch" || s.role === "router"));
    } catch (e) {
      addToast(e.message, "error");
    }
  }

  async function addSwitch() {
    const q = newSwitchQuery.trim();
    if (!q) return;
    const res = await get(`/devices?q=${encodeURIComponent(q)}`);
    if (res.count !== 1) {
      addToast(res.count ? "Hay varios equipos que coinciden, afina la búsqueda" : "No encuentro ese equipo", "error");
      return;
    }
    await put(`/devices/${res.data[0].id}`, { role: "switch" });
    newSwitchQuery = "";
    await loadSwitches();
  }

  function fmt(ts) {
    return ts ? new Date(ts.endsWith("Z") || ts.includes("+") ? ts : ts + "Z").toLocaleString() : "—";
  }

  onMount(() => {
    load().catch((e) => addToast(e.message, "error"));
    timer = setInterval(() => { if (!document.hidden) loadStatus().catch(() => {}); }, 5000);
  });
  onDestroy(() => clearInterval(timer));
</script>

<div class="discovery-page">
  <header class="page-header">
    <h2>Descubrimiento</h2>
    <button on:click={runNow} disabled={status?.running} aria-busy={status?.running}>
      {status?.running ? "Escaneando…" : "Ejecutar ahora"}
    </button>
  </header>

  {#if status}
    <article>
      <header><strong>Última ejecución en la LAN</strong></header>
      {#if status.last_run}
        <p>
          {fmt(status.last_run.started_at)} · estado <code>{status.last_run.status}</code> ·
          {status.last_run.devices_seen} equipos en línea · {status.last_run.devices_new} nuevos
        </p>
        <table>
          <tbody>
            {#each Object.entries(status.last_run.log) as [name, s]}
              <tr>
                <td>{sourceLabels[name] || name}</td>
                <td>
                  {#if s.skipped}<span class="muted">sin configurar</span>
                  {:else if s.ok}<span class="ok">OK</span>{#if s.count !== undefined} · {s.count}{/if}
                  {:else}<span class="err">Error</span> {s.error || ""}{/if}
                  {#if s.aps}
                    <ul>
                      {#each Object.entries(s.aps) as [ip, r]}
                        <li>{r.name || ip}: {r.ok ? `${r.clients} clientes` : r.error}</li>
                      {/each}
                    </ul>
                  {/if}
                  {#if s.switches}
                    <ul>
                      {#each Object.entries(s.switches) as [sw, r]}
                        <li>{sw}: {r.ok && r.note ? r.note : r.ok ? `${r.ports} puertos, ${r.lldp} vecinos LLDP${r.login ? ` · ${r.login}` : ""}` : r.error}</li>
                      {/each}
                    </ul>
                  {/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      {:else}
        <p class="muted">Todavía no se ha ejecutado.</p>
      {/if}
      {#each Object.entries(status.tools) as [tool, present]}
        {#if !present}<p class="err">Falta la herramienta <code>{tool}</code> en el contenedor.</p>{/if}
      {/each}
    </article>
  {/if}

  <VirtSources />

  {#if settings}
    <form on:submit|preventDefault={save}>
      <article>
        <header><strong>General</strong></header>
        <label>
          <input type="checkbox" checked={asBool(settings.discovery_enabled)}
            on:change={(e) => (settings.discovery_enabled = e.target.checked ? "true" : "false")} />
          Descubrimiento automático activado
        </label>
        <div class="grid">
          <label>Cada cuántos minutos
            <input type="number" min="1" bind:value={settings.interval_minutes} /></label>
          <label>Marcar como desconectado tras (min)
            <input type="number" min="1" bind:value={settings.offline_after_minutes} /></label>
          <label>IPs antiguas que se guardan por equipo
            <input type="number" min="0" required bind:value={settings.old_addresses_kept} /></label>
          <label>Borrar los no vistos en (días, 0 = nunca)
            <input type="number" min="0" required bind:value={settings.forget_after_days} /></label>
        </div>
        <small class="muted">Nunca se borran solos el router, los switches, los APs ni los equipos que hayas personalizado (alias, icono, notas o colocados a mano).</small>
      </article>

      <article>
        <header><strong>Technitium (DHCP)</strong> <small>fuente preferida para nombres</small></header>
        <div class="grid">
          <label>URL<input placeholder="http://10.10.9.1:5380" bind:value={settings.technitium_url} /></label>
          <label>Token
            <input type="password" autocomplete="off" bind:value={secrets.technitium_token}
              placeholder={settings.technitium_token_set ? "•••••• (guardado)" : "Pega el token"} />
          </label>
        </div>
        {#if settings.technitium_token_set}
          <button type="button" class="secondary outline small" on:click={() => clearSecret("technitium_token")}>Borrar token</button>
        {/if}
      </article>

      <article>
        <header><strong>UniFi</strong> <small>clientes y puerto por el que se conectan</small></header>
        <div class="grid">
          <label>URL del gateway<input placeholder="https://10.10.9.254" bind:value={settings.unifi_url} /></label>
          <label>Sitio<input bind:value={settings.unifi_site} /></label>
        </div>
        <label>Clave API
          <input type="password" autocomplete="off" bind:value={secrets.unifi_api_key}
            placeholder={settings.unifi_api_key_set ? "•••••• (guardada)" : "Pega la clave API"} />
        </label>
        <label>
          <input type="checkbox" checked={asBool(settings.unifi_verify_tls)}
            on:change={(e) => (settings.unifi_verify_tls = e.target.checked ? "true" : "false")} />
          Verificar el certificado TLS (déjalo desmarcado con el certificado autofirmado de fábrica)
        </label>
        {#if settings.unifi_api_key_set}
          <button type="button" class="secondary outline small" on:click={() => clearSecret("unifi_api_key")}>Borrar clave</button>
        {/if}
      </article>

      <article>
        <header><strong>Escaneo local</strong></header>
        <div class="grid">
          <label>Subredes (vacío = las del host)<input placeholder="10.10.0.0/16" bind:value={settings.scan_subnets} /></label>
          <label>Interfaz (vacío = automática)<input placeholder="eth0" bind:value={settings.scan_interface} /></label>
        </div>
        {#each [["arp_enabled", "ARP (IPv4)"], ["ndp_enabled", "NDP (IPv6)"], ["rdns_enabled", "DNS inverso para nombres"]] as [key, label]}
          <label>
            <input type="checkbox" checked={asBool(settings[key])}
              on:change={(e) => (settings[key] = e.target.checked ? "true" : "false")} />
            {label}
          </label>
        {/each}
      </article>

      <article>
        <header><strong>SNMP</strong></header>
        <label>Comunidades por defecto, separadas por comas (se prueban en orden en los switches sin una propia)
          <input autocomplete="off" bind:value={settings.snmp_default_community} placeholder="p. ej. public,casa" />
        </label>
        <label>Usuarios SNMPv3 por defecto, uno por línea: <code>usuario:contraseña</code> o
          <code>usuario:contraseña:clave de cifrado</code>. Se prueban después de las comunidades.
          Los protocolos (SHA/MD5, AES/DES) se detectan solos.
          <textarea rows="3" autocomplete="off" spellcheck="false" bind:value={secrets.snmp_v3_defaults}
            placeholder={settings.snmp_v3_defaults_set ? "Guardados. Escribe aquí para sustituirlos todos" : "admin:contraseña1:clave1\nmonitor:contraseña2"}></textarea>
        </label>
        {#if settings.snmp_v3_defaults_set}
          <button type="button" class="secondary small" on:click={() => clearSecret("snmp_v3_defaults")}>Borrar usuarios SNMPv3</button>
        {/if}
      </article>

      <button type="submit" aria-busy={saving} disabled={saving}>Guardar ajustes</button>
    </form>

    <WifiAps {settings} results={wifiResults} />

    <article>
      <header><strong>Switches y router</strong> <small>los que tengan SNMP o acceso web darán la topología</small></header>
      {#if switches.length}
        <div class="sort-bar">
          <label for="switch-sort">Ordenar por</label>
          <select id="switch-sort" bind:value={sortKey} on:change={applySort}>
            {#each Object.entries(SORTS) as [value, label]}<option {value}>{label}</option>{/each}
          </select>
          <button type="button" class="secondary outline small" title="Invertir el orden"
            aria-label={sortDir > 0 ? "Orden ascendente, invertir" : "Orden descendente, invertir"}
            on:click={() => { sortDir = -sortDir; applySort(); }}>{sortDir > 0 ? "▲" : "▼"}</button>
        </div>
        <div class="table-scroll">
        <table class="switches">
          <thead><tr><th>Equipo</th><th>Rol</th><th>IP de gestión</th><th>Método</th><th>Acceso</th><th></th></tr></thead>
          <tbody>
            {#each switches as sw (sw.id)}
              <tr>
                <td><AliasEditor device={sw} on:saved={aliasSaved} /><br /><small class="muted">{sw.mac_address} · {sw.vendor || ""}</small></td>
                <td><select bind:value={sw.role}><option value="router">router</option><option value="switch">switch</option><option value="host">no es switch</option></select></td>
                <td><input bind:value={sw.management_ip} placeholder={sw.ipv4?.[0] || ""} /></td>
                <td><select bind:value={sw._method}><option value="2c">SNMP 2c</option><option value="1">SNMP 1</option><option value="3">SNMP 3</option>{#each Object.entries(WEB_METHODS) as [value, label]}<option {value}>{label}</option>{/each}</select></td>
                <td>
                  {#if sw._method === "none"}
                    <small class="muted">Lo que cuelga de él se deduce por el switch de arriba</small>
                  {:else if sw._method in WEB_METHODS}
                    <input autocomplete="off" bind:value={sw._webuser} placeholder="usuario: admin" />
                    <input type="password" autocomplete="new-password" bind:value={sw._webpass}
                      placeholder={sw.has_web_password ? "contraseña guardada" : "contraseña de la web"} />
                    {#if sw.web_login_error}<small class="err">{sw.web_login_error}</small>{/if}
                  {:else if sw._method === "3"}
                    <input autocomplete="off" bind:value={sw._v3user} placeholder="usuario por defecto" />
                    <input type="password" autocomplete="new-password" bind:value={sw._v3auth}
                      placeholder={sw.has_snmp_v3_auth_pass ? "contraseña guardada" : "contraseña (mín. 8)"} />
                    <input type="password" autocomplete="new-password" bind:value={sw._v3priv}
                      placeholder={sw.has_snmp_v3_priv_pass ? "clave de cifrado guardada" : "clave cifrado (opcional)"} />
                    {#if sw.snmp_v3_auth_proto}<small class="muted">{sw.snmp_v3_auth_proto}{sw.snmp_v3_priv_proto ? `/${sw.snmp_v3_priv_proto}` : ""}</small>{/if}
                  {:else}
                    <input autocomplete="off" bind:value={sw._community} placeholder="comunidad por defecto" />
                  {/if}
                </td>
                <td><button class="small" on:click={() => saveSwitch(sw)}>Guardar</button></td>
              </tr>
            {/each}
          </tbody>
        </table>
        </div>
      {:else}
        <p class="muted">Aún no hay switches. Lanza un descubrimiento y marca aquí los tuyos.</p>
      {/if}
      <form class="add-switch" on:submit|preventDefault={addSwitch}>
        <input placeholder="IP, MAC o nombre de un switch" bind:value={newSwitchQuery} />
        <button type="submit" class="secondary">Marcar como switch</button>
      </form>
    </article>
  {/if}
</div>

<style>
  .discovery-page { max-width: 1400px; }
  .page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem; }
  .page-header h2 { margin: 0; }
  .muted { color: var(--pico-muted-color); }
  .ok { color: var(--pico-ins-color); font-weight: 600; }
  .err { color: var(--pico-del-color); }
  .small { padding: 0.25rem 0.6rem; font-size: 0.85rem; width: auto; }
  td input, td select { margin: 0; padding: 0.3rem 0.5rem; height: auto; }
  .table-scroll { overflow-x: auto; }
  .switches th, .switches td { padding: 0.5rem 0.35rem; }
  .switches th { white-space: nowrap; }
  .switches td input, .switches td select { font-size: 0.8rem; }
  .switches td select { padding-right: 1.8rem; background-position: center right 0.4rem; }
  .switches td:nth-child(1) { min-width: 10rem; }
  .switches td:nth-child(2) { min-width: 8.2rem; }
  .switches td:nth-child(3) { min-width: 8rem; }
  .switches td:nth-child(4) { min-width: 15.5rem; }
  .switches td:nth-child(5) { min-width: 12.5rem; }
  .switches td input + input { margin-top: 0.3rem; }
  td ul { margin: 0.3rem 0 0; }
  .sort-bar { display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.5rem; }
  .sort-bar label, .sort-bar select, .sort-bar button { margin: 0; width: auto; }
  .sort-bar select { padding: 0.3rem 2rem 0.3rem 0.5rem; height: auto; }
  .add-switch { display: flex; gap: 0.5rem; margin-top: 1rem; }
  .add-switch input { margin: 0; }
  .add-switch button { width: auto; margin: 0; white-space: nowrap; }
</style>
