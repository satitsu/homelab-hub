<script>
  import { createEventDispatcher } from "svelte";
  import { get, put, post, del } from "../../lib/api.js";
  import { addToast } from "../../lib/stores.js";
  import { KIND_LABELS, resolveDeviceIcon } from "../../lib/virtIcons.js";
  import { isWifiPort, signalLabel } from "../../lib/wifi.js";
  import AliasEditor from "./AliasEditor.svelte";
  import IconEditor from "./IconEditor.svelte";

  export let device;
  export let devices = [];

  const dispatch = createEventDispatcher();
  let detail = null;
  let editing = false;
  let form = {};
  let newIp = "";
  let confirmDelete = false;
  let deleting = false;
  let loadedId = null;

  const SOURCE_LABELS = {
    manual: "manual", technitium: "Technitium", unifi: "UniFi", snmp: "SNMP", virt: "el hipervisor", web: "la web del switch", lldp: "LLDP", fdb: "deducido",
    wifi: "el punto de acceso", "wifi-last": "el último punto de acceso en que se vio",
    arp: "ARP", ndp: "NDP", dns: "DNS", mdns: "mDNS",
  };

  async function loadDetail(id) {
    loadedId = id;
    editing = confirmDelete = false;
    try {
      const res = await get(`/devices/${id}`);
      if (loadedId === id) detail = res.data;
    } catch (e) {
      addToast(e.message, "error");
    }
  }

  $: if (device && device.id !== loadedId) loadDetail(device.id);

  $: parents = devices
    .filter((d) => (d.role === "switch" || d.role === "router" || d.role === "ap") && d.id !== device?.id)
    .sort((a, b) => a.display_name.localeCompare(b.display_name));

  function startEdit() {
    form = {
      alias: detail.alias || "",
      role: detail.role,
      device_type: detail.device_type_source === "manual" ? detail.device_type || "" : "",
      parent_id: detail.parent_id ?? "",
      parent_port: detail.parent_port || "",
      notes: detail.notes || "",
    };
    editing = true;
  }

  async function save() {
    const body = {
      alias: form.alias.trim() || null,
      role: form.role,
      notes: form.notes || null,
      parent_port: form.parent_port.trim() || null,
    };
    if (form.device_type.trim()) body.device_type = form.device_type.trim();
    const newParent = form.parent_id === "" ? null : Number(form.parent_id);
    if (newParent !== detail.parent_id || (newParent && !detail.parent_locked)) body.parent_id = newParent;
    try {
      await put(`/devices/${detail.id}`, body);
      addToast("Guardado", "success");
      await loadDetail(detail.id);
      dispatch("saved");
    } catch (e) {
      addToast(e.message, "error");
    }
  }

  async function releasePlacement() {
    await put(`/devices/${detail.id}`, { parent_locked: false });
    addToast("El descubrimiento volverá a colocarlo", "success");
    await loadDetail(detail.id);
    dispatch("saved");
  }

  // The question opens at the end of the panel, often out of sight.
  const reveal = (node) => node.scrollIntoView({ block: "nearest" });

  async function remove() {
    deleting = true;
    try {
      await del(`/devices/${detail.id}`);
      addToast(`${detail.display_name} eliminado`, "success");
      dispatch("saved");
      dispatch("close");
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      deleting = false;
    }
  }

  async function addIp() {
    if (!newIp.trim()) return;
    try {
      await post(`/devices/${detail.id}/addresses`, { address: newIp.trim() });
      newIp = "";
      await loadDetail(detail.id);
      dispatch("saved");
    } catch (e) {
      addToast(e.message, "error");
    }
  }

  async function removeIp(addr) {
    await del(`/devices/${detail.id}/addresses/${addr.id}`);
    await loadDetail(detail.id);
    dispatch("saved");
  }

  function fmt(ts) {
    if (!ts) return "—";
    return new Date(/Z|\+/.test(ts) ? ts : ts + "Z").toLocaleString();
  }

  function scopeLabel(scope) {
    return { "link-local": "enlace local", ula: "ULA", global: "global" }[scope] || "";
  }

  $: v4 = (detail?.addresses || []).filter((a) => a.current && a.family === 4);
  $: old = (detail?.addresses || []).filter((a) => !a.current)
    .sort((a, b) => a.family - b.family || (b.last_seen || "").localeCompare(a.last_seen || ""));
  $: v6 = (detail?.addresses || []).filter((a) => a.current && a.family === 6)
    .sort((a, b) => ["global", "ula", "link-local"].indexOf(a.scope) - ["global", "ula", "link-local"].indexOf(b.scope));
</script>

<aside class="panel">
  <header>
    {#if detail}<IconEditor item={detail} resolve={resolveDeviceIcon} on:saved={() => { loadDetail(detail.id); dispatch("saved"); }} />{/if}
    <div class="title">
      <strong>{#if detail}{#key detail.alias}<AliasEditor device={detail} on:saved={() => { loadDetail(detail.id); dispatch("saved"); }} />{/key}{:else}{device.display_name}{/if}</strong>
      {#if detail}<span class="badge" class:on={detail.online}>{detail.online ? "en línea" : "desconectado"}</span>{/if}
    </div>
    <button class="close" aria-label="Cerrar" on:click={() => dispatch("close")}>×</button>
  </header>

  {#if !detail}
    <p aria-busy="true">Cargando…</p>
  {:else if !editing}
    <dl>
      {#if detail.alias && detail.hostname}<dt>Hostname</dt><dd>{detail.hostname} <small>({SOURCE_LABELS[detail.hostname_source] || detail.hostname_source})</small></dd>{/if}
      <dt>MAC</dt><dd><code>{detail.mac_address}</code></dd>
      <dt>Fabricante</dt><dd>{detail.vendor || "—"}</dd>
      {#if detail.device_type}<dt>Tipo</dt><dd>{detail.device_type}</dd>{/if}
      <dt>Rol</dt><dd>{detail.role}</dd>
      {#if detail.virt}
        <dt>Virtualización</dt>
        <dd><a href={`#/virt?id=${detail.virt.id}`}>{KIND_LABELS[detail.virt.kind]}{#if detail.virt.vmid} {detail.virt.vmid}{/if}{#if detail.virt.parent_name} en {detail.virt.parent_name}{/if}</a></dd>
      {/if}

      <dt>IPv4</dt>
      <dd>
        {#each v4 as a}<div><code>{a.address}</code> <small>{SOURCE_LABELS[a.source] || a.source || ""}</small></div>{:else}—{/each}
      </dd>
      <dt>IPv6</dt>
      <dd>
        {#each v6 as a}<div><code class="v6">{a.address}</code> <small>{scopeLabel(a.scope)}</small></div>{:else}—{/each}
      </dd>
      {#if old.length}
        <dt>IPs antiguas</dt>
        <dd class="old">
          {#each old as a}<div><code class="v6">{a.address}</code> <small>{a.last_seen ? `hasta ${fmt(a.last_seen)}` : "sin confirmar"}</small></div>{/each}
        </dd>
      {/if}

      <dt>Conectado a</dt>
      <dd>
        {#if detail.uplink_path.length}
          <ol class="path">
            {#each detail.uplink_path as hop}
              <li>{hop.display_name}{#if hop.port} <small>{isWifiPort(hop.port) ? "Wi-Fi" : "puerto"} {hop.port}</small>{/if}</li>
            {/each}
          </ol>
          <small class="muted">
            según {SOURCE_LABELS[detail.parent_source] || detail.parent_source || "—"}{#if detail.parent_locked} · colocado a mano{/if}
          </small>
        {:else if detail.role === "router"}
          Es el router
        {:else}
          <span class="warn">Sin ubicar</span>
        {/if}
      </dd>
      {#if detail.wifi_signal != null}<dt>Señal Wi-Fi</dt><dd>{detail.wifi_signal} dBm <small>({signalLabel(detail.wifi_signal)})</small></dd>{/if}
      {#if detail.children.length}
        <dt>Cuelgan de él</dt><dd>{detail.children.length} equipos</dd>
      {/if}
      <dt>Visto por primera vez</dt><dd>{fmt(detail.first_seen)}</dd>
      <dt>Última vez</dt><dd>{fmt(detail.last_seen)}</dd>
      {#if detail.notes}<dt>Notas</dt><dd class="notes">{detail.notes}</dd>{/if}
    </dl>
    <div class="actions">
      <button on:click={startEdit}>Editar</button>
      {#if detail.parent_locked}<button class="secondary outline" on:click={releasePlacement}>Colocación automática</button>{/if}
      {#if !confirmDelete}<button class="danger outline" on:click={() => (confirmDelete = true)}>Eliminar</button>{/if}
    </div>
    {#if confirmDelete}
      <div class="confirm" role="alert" use:reveal>
        <p>
          ¿Eliminar {detail.display_name}? Se borran también su alias, notas, icono e historial.
          {#if detail.online}Está en línea, así que volverá a aparecer en el próximo escaneo.{:else}Si vuelve a conectarse, aparecerá como equipo nuevo.{/if}
          {#if detail.children.length}Los {detail.children.length} equipos que cuelgan de él quedarán sin ubicar hasta que un escaneo los coloque.{/if}
        </p>
        <div class="actions">
          <button class="danger" disabled={deleting} aria-busy={deleting} on:click={remove}>Sí, eliminar</button>
          <button class="secondary outline" disabled={deleting} on:click={() => (confirmDelete = false)}>Cancelar</button>
        </div>
      </div>
    {/if}
  {:else}
    <form on:submit|preventDefault={save}>
      <label>Alias<input bind:value={form.alias} placeholder={detail.hostname || ""} /></label>
      <label>Cuelga de
        <select bind:value={form.parent_id}>
          <option value="">— automático / sin ubicar —</option>
          {#each parents as p}<option value={p.id}>{p.display_name} ({p.role})</option>{/each}
        </select>
      </label>
      <label>Puerto<input bind:value={form.parent_port} placeholder="p. ej. ether5" /></label>
      <label>Rol
        <select bind:value={form.role}>
          <option value="host">equipo</option>
          <option value="switch">switch</option>
          <option value="ap">punto de acceso</option>
          <option value="router">router</option>
        </select>
      </label>
      <label>Tipo<input bind:value={form.device_type} placeholder={detail.device_type || "nas, servidor, tv…"} /></label>
      <label>Notas<textarea rows="2" bind:value={form.notes}></textarea></label>
      <div class="add-ip">
        <input placeholder="Añadir IP a mano" bind:value={newIp} />
        <button type="button" class="secondary" on:click={addIp}>Añadir</button>
      </div>
      {#each detail.addresses.filter((a) => a.source === "manual") as a}
        <div class="manual-ip"><code>{a.address}</code> <button type="button" class="link" on:click={() => removeIp(a)}>quitar</button></div>
      {/each}
      <div class="actions">
        <button type="submit">Guardar</button>
        <button type="button" class="secondary outline" on:click={() => (editing = false)}>Cancelar</button>
      </div>
    </form>
  {/if}
</aside>

<style>
  .panel { width: 340px; flex-shrink: 0; overflow-y: auto; border: 1px solid var(--pico-muted-border-color, #e2e8f0); border-radius: 8px; padding: 0.8rem 1rem; background: var(--pico-background-color, #fff); font-size: 0.88rem; }
  header { display: flex; gap: 0.6rem; align-items: flex-start; margin-bottom: 0.6rem; }
  .title { flex: 1; min-width: 0; }
  header strong { font-size: 1.05rem; margin-right: 0.4rem; }
  .close { width: auto; padding: 0 0.5rem; margin: 0; background: none; border: none; color: var(--pico-muted-color, #64748b); font-size: 1.4rem; line-height: 1; }
  .badge { font-size: 0.7rem; padding: 0.1rem 0.4rem; border-radius: 4px; background: var(--app-badge-background); color: var(--app-badge-color); white-space: nowrap; }
  .badge.on { background: var(--app-badge-on-background); color: var(--app-badge-on-color); }
  dl { margin: 0; }
  dt { font-weight: 600; color: var(--pico-muted-color, #64748b); font-size: 0.75rem; text-transform: uppercase; margin-top: 0.6rem; }
  dd { margin: 0.1rem 0 0; }
  code { font-size: 0.8rem; }
  code.v6 { word-break: break-all; }
  .old { color: var(--pico-muted-color, #64748b); }
  .old code { color: inherit; }
  .path { margin: 0; padding-left: 1.2rem; }
  .path li { margin: 0; }
  .muted { color: var(--pico-muted-color, #64748b); }
  .warn { color: var(--app-warn-color); }
  .notes { white-space: pre-wrap; }
  .actions { display: flex; gap: 0.5rem; margin-top: 1rem; }
  .actions button { width: auto; margin: 0; padding: 0.35rem 0.8rem; }
  .actions { flex-wrap: wrap; }
  .danger { background: #b91c1c; border-color: #b91c1c; color: #fff; }
  .danger.outline { background: transparent; border-color: var(--pico-del-color, #b91c1c); color: var(--pico-del-color, #b91c1c); }
  .confirm { margin-top: 0.8rem; padding: 0.6rem 0.8rem; border: 1px solid var(--pico-del-color, #b91c1c); border-radius: 6px; }
  .confirm p { margin: 0; }
  .confirm .actions { margin-top: 0.6rem; }
  form label { margin-bottom: 0.4rem; font-size: 0.8rem; }
  form input, form select, form textarea { margin: 0.15rem 0 0; padding: 0.35rem 0.5rem; height: auto; font-size: 0.85rem; }
  .add-ip { display: flex; gap: 0.4rem; margin-top: 0.4rem; }
  .add-ip input { margin: 0; }
  .add-ip button { width: auto; margin: 0; padding: 0.3rem 0.6rem; }
  .manual-ip { font-size: 0.8rem; }
  .link { background: none; border: none; color: var(--pico-del-color, #b91c1c); padding: 0; width: auto; margin: 0; font-size: 0.8rem; }
</style>
