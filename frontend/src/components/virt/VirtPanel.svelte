<script>
  import { createEventDispatcher } from "svelte";
  import { put } from "../../lib/api.js";
  import { addToast } from "../../lib/stores.js";
  import { KIND_LABELS, STATUS_LABELS } from "../../lib/virtIcons.js";
  import AliasEditor from "../lan/AliasEditor.svelte";

  export let node;
  export let nodes = [];

  const dispatch = createEventDispatcher();
  let icon = "";
  let iconFor = null;

  $: if (node.id !== iconFor) { iconFor = node.id; icon = node.own_icon || ""; }
  $: parent = nodes.find((n) => n.id === node.parent_id);
  $: path = (() => {
    const out = [];
    for (let n = parent; n && !out.includes(n); n = nodes.find((x) => x.id === n.parent_id)) out.push(n);
    return out;
  })();
  $: children = nodes.filter((n) => n.parent_id === node.id);
  $: runningChildren = children.filter((c) => c.status === "running").length;
  $: portHost = node.ipv4.find((ip) => node.net_mode && !/^(bridge|default|host)$/.test(node.net_mode) && node.device_id) || node.host_ipv4?.[0];

  const SCOPES = { "link-local": "enlace local", ula: "ULA", global: "global" };
  const AGENT = {
    off: "El agente QEMU no está activado en esta VM: sus IP salen del mapa de la LAN.",
    "no-answer": "El agente QEMU no responde: sus IP salen del mapa de la LAN.",
    denied: "El token no puede leer el agente QEMU: sus IP salen del mapa de la LAN.",
  };

  function gib(bytes) {
    const g = bytes / 1024 ** 3;
    return g >= 1 ? `${+g.toFixed(1)} GB` : `${Math.round(bytes / 1024 ** 2)} MB`;
  }

  async function saveIcon() {
    try {
      await put(`/virt/nodes/${node.id}`, { icon: icon.trim() || null });
      addToast("Icono guardado", "success");
      dispatch("saved");
    } catch (e) {
      addToast(e.message, "error");
    }
  }
</script>

<aside class="panel">
  <header>
    <div>
      <strong>{#key `${node.id}:${node.alias}`}<AliasEditor device={{ ...node, hostname: node.name }} endpoint="/virt/nodes" on:saved={() => dispatch("saved")} />{/key}</strong>
      <span class="badge kind">{KIND_LABELS[node.kind]}</span>
      <span class="badge" class:on={node.status === "running"}>{STATUS_LABELS[node.status] || node.status}</span>
    </div>
    <button class="close" aria-label="Cerrar" on:click={() => dispatch("close")}>×</button>
  </header>

  <dl>
    {#if node.alias && node.alias !== node.name}<dt>Nombre</dt><dd>{node.name}</dd>{/if}
    {#if node.vmid}<dt>ID</dt><dd>{node.vmid}</dd>{/if}
    {#if node.os_name || node.os}<dt>Sistema</dt><dd>{node.os_name || node.os}</dd>{/if}
    {#if node.image}<dt>Imagen</dt><dd><code class="wrap">{node.image}</code></dd>{/if}

    <dt>IPv4</dt>
    <dd>
      {#each node.ipv4 as ip}<div><code>{ip}</code></div>{:else}{#if node.net_mode === "host" && node.host_ipv4?.length}<code>{node.host_ipv4[0]}</code> <small>la de {node.parent_name}</small>{:else}—{/if}{/each}
    </dd>
    <dt>IPv6</dt>
    <dd>
      {#each node.ipv6 as a}<div><code class="wrap">{a.address}</code> <small>{SCOPES[a.scope] || ""}</small></div>{:else}{#if node.net_mode === "host" && parent?.ipv6?.length}<code class="wrap">{parent.ipv6[0].address}</code> <small>la de {node.parent_name}</small>{:else}—{/if}{/each}
      {#if AGENT[node.agent]}<small class="muted">{AGENT[node.agent]}</small>{/if}
    </dd>
    <dt>MAC</dt><dd>{#each node.macs as mac}<div><code>{mac}</code></div>{:else}—{/each}</dd>

    {#if node.ports.length}
      <dt>Puertos publicados</dt>
      <dd>
        {#each node.ports as p}
          <div>
            {#if portHost && p.proto === "tcp"}<a href={`http://${portHost}:${p.public}`} target="_blank" rel="noreferrer">{portHost}:{p.public}</a>{:else}<code>{p.public}/{p.proto}</code>{/if}
            {#if p.private !== p.public}<small>al {p.private} del contenedor</small>{/if}
          </div>
        {/each}
      </dd>
    {/if}
    {#if node.stack}<dt>Stack</dt><dd>{node.stack}</dd>{/if}
    {#if node.net_mode}<dt>Red</dt><dd>{node.net_mode}</dd>{/if}
    {#if node.cores || node.memory}<dt>Recursos</dt><dd>{[node.cores && `${node.cores} CPU`, node.memory && `${gib(node.memory)} de RAM`].filter(Boolean).join(" · ")}</dd>{/if}

    {#if path.length}
      <dt>Está en</dt>
      <dd><ol class="path">{#each path as p}<li><button type="button" class="link" on:click={() => dispatch("select", p.id)}>{p.display_name}</button> <small>{KIND_LABELS[p.kind]}</small></li>{/each}</ol></dd>
    {/if}
    {#if children.length}<dt>Contiene</dt><dd>{children.length} {children.length === 1 ? "máquina" : "máquinas"}, {runningChildren} en marcha</dd>{/if}
    <dt>Fuente</dt><dd>{node.source_name}</dd>
    {#if node.device_id}
      <dt>En la LAN</dt>
      <dd><a href={`#/devices?q=${encodeURIComponent(node.macs[0] || node.ipv4[0] || node.name)}`}>Ver en Equipos</a>
        {#if node.device_match === "name"}<small>emparejado por el nombre</small>{/if}</dd>
    {/if}
  </dl>
  <form on:submit|preventDefault={saveIcon}>
    <label>Icono
      <span class="row"><input bind:value={icon} placeholder="automático (p. ej. debian-linux, plex)" /><button type="submit" class="secondary">Guardar</button></span>
    </label>
  </form>
</aside>

<style>
  .panel { width: 340px; flex-shrink: 0; overflow-y: auto; border: 1px solid var(--pico-muted-border-color, #e2e8f0); border-radius: 8px; padding: 0.8rem 1rem; background: var(--pico-background-color, #fff); font-size: 0.88rem; }
  header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.6rem; }
  header strong { font-size: 1.05rem; margin-right: 0.4rem; }
  .close { width: auto; padding: 0 0.5rem; margin: 0; background: none; border: none; color: var(--pico-muted-color, #64748b); font-size: 1.4rem; line-height: 1; }
  .badge { font-size: 0.7rem; padding: 0.1rem 0.4rem; border-radius: 4px; background: var(--app-badge-background); color: var(--app-badge-color); white-space: nowrap; }
  .badge.on { background: var(--app-badge-on-background); color: var(--app-badge-on-color); }
  .badge.kind { background: var(--app-badge-info-background); color: var(--app-badge-info-color); }
  dl { margin: 0; }
  dt { font-weight: 600; color: var(--pico-muted-color, #64748b); font-size: 0.75rem; text-transform: uppercase; margin-top: 0.6rem; }
  dd { margin: 0.1rem 0 0; }
  code { font-size: 0.8rem; }
  .wrap { word-break: break-all; }
  .path { margin: 0; padding-left: 1.2rem; }
  .path li { margin: 0; }
  .muted { color: var(--pico-muted-color, #64748b); display: block; }
  .link { background: none; border: none; color: var(--pico-primary); padding: 0; margin: 0; width: auto; font-size: inherit; }
  form { margin: 0.9rem 0 0; }
  form label { font-size: 0.8rem; margin: 0; }
  .row { display: flex; gap: 0.4rem; margin-top: 0.15rem; }
  .row input { margin: 0; padding: 0.35rem 0.5rem; height: auto; font-size: 0.85rem; }
  .row button { width: auto; margin: 0; padding: 0.3rem 0.6rem; font-size: 0.85rem; }
</style>
