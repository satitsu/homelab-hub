<script>
  import { onMount, onDestroy, tick } from "svelte";
  import { querystring } from "svelte-spa-router";
  import cytoscape from "cytoscape";
  import dagre from "cytoscape-dagre";
  import { get, post } from "../lib/api.js";
  import { addToast } from "../lib/stores.js";
  import { FONT_FAMILY } from "../lib/font.js";
  import { followSidebar } from "../lib/sidebar.js";
  import { mapColors, theme } from "../lib/theme.js";
  import { KIND_LABELS, resolveVirtIcon, virtGenericIcon } from "../lib/virtIcons.js";
  import { clusterPositions } from "../lib/virtLayout.js";
  import VirtPanel from "../components/virt/VirtPanel.svelte";

  cytoscape.use(dagre);

  let container;
  let cy;
  let tree = [];
  let nodes = [];       // every node, flat
  let sourceCount = 0;
  let selectedId = Number(new URLSearchParams($querystring || "").get("id")) || null;
  let search = "";
  let onlyRunning = localStorage.getItem("virtMapOnlyRunning") === "1";
  let kind = "";
  let host = "";
  let layoutMode = localStorage.getItem("virtMapLayout") || "radial";
  let loading = true;
  let reading = false;
  let refreshTimer;
  let lastSignature = "";

  function flatten(list, out = []) {
    for (const n of list) { out.push(n); flatten(n.children, out); }
    return out;
  }

  // A node that does not pass the filter stays if something inside it does.
  function filtered(list, depth = 0) {
    return list
      .filter((n) => depth > 0 || !host || String(n.id) === host)
      .map((n) => ({ ...n, children: filtered(n.children, depth + 1) }))
      .filter((n) => n.children.length || (n.kind === "host" && !kind) ||
        ((!onlyRunning || n.status === "running") && (!kind || n.kind === kind)));
  }

  function label(n) {
    const ip = n.ipv4[0] && !(n.kind === "docker" && !n.device_id) ? n.ipv4[0]
      : n.ports?.length ? `:${n.ports[0].public}` : "";
    const name = n.display_name.length > 22 ? `${n.display_name.slice(0, 21)}…` : n.display_name;
    return ip ? `${name}\n${ip}` : name;
  }

  function buildElements(roots) {
    const flat = flatten(roots);
    const elements = flat.map((n) => ({
      data: {
        id: String(n.id), label: label(n), kind: n.kind, status: n.status || "unknown", icon: virtGenericIcon(n),
        search: [n.display_name, n.name, n.image, n.os_name, n.stack, n.vmid, ...n.macs, ...n.ipv4, ...n.ipv6.map((a) => a.address)]
          .filter(Boolean).join(" ").toLowerCase(),
      },
    }));
    const present = new Set(flat.map((n) => n.id));
    for (const n of flat) {
      if (present.has(n.parent_id)) elements.push({ data: { id: `e${n.id}`, source: String(n.parent_id), target: String(n.id) } });
    }
    return elements;
  }

  const mapStyle = (colors) => [
    {
      selector: "node",
      style: {
        "background-color": "#ffffff", "background-image": "data(icon)", "background-fit": "none", "background-clip": "none",
        "background-width": "66%", "background-height": "66%", "border-width": 2, "border-color": colors.border,
        width: 36, height: 36, label: "data(label)", "font-size": 9, "font-family": FONT_FAMILY, "text-wrap": "wrap", "text-valign": "bottom", "text-margin-y": 4,
        color: colors.label, "font-weight": colors.labelWeight, "text-background-color": colors.labelBackground, "text-background-opacity": 0.85, "text-background-padding": 1,
        "min-zoomed-font-size": 6,
      },
    },
    { selector: 'node[kind = "host"]', style: { width: 68, height: 68, shape: "round-rectangle", "border-width": 3, "font-size": 13, "font-weight": "bold" } },
    { selector: 'node[kind = "vm"]', style: { width: 46, height: 46, shape: "round-rectangle", "font-size": 10 } },
    { selector: 'node[kind = "lxc"], node[kind = "oci"]', style: { width: 44, height: 44, shape: "hexagon", "font-size": 10 } },
    { selector: 'node[status = "running"]', style: { "border-color": colors.online } },
    { selector: 'node[status = "paused"]', style: { "border-color": "#d97706" } },
    { selector: 'node[status = "stopped"], node[status = "unknown"]', style: { opacity: 0.55, "border-style": "dashed" } },
    { selector: "node.match", style: { "border-color": "#f59e0b", "border-width": 4, "z-index": 10 } },
    { selector: "node.dim", style: { opacity: 0.15 } },
    { selector: "node:selected", style: { "border-color": colors.selected, "border-width": 4 } },
    { selector: "edge", style: { width: 1.5, "line-color": colors.edge, "curve-style": "bezier" } },
  ];

  function runLayout(roots) {
    if (layoutMode === "tree") {
      cy.layout({ name: "dagre", rankDir: "LR", nodeSep: 36, rankSep: 130, animate: false }).run();
    } else {
      const aspect = container.clientWidth / Math.max(1, container.clientHeight);
      const positions = clusterPositions(roots, aspect);
      cy.layout({ name: "preset", positions: (n) => positions[n.id()], animate: false }).run();
    }
    cy.fit(undefined, 30);
    if (layoutMode === "tree" && cy.zoom() < 0.75) {
      // A long list would be too small to read: start at the top and let the user scroll down
      cy.zoom(0.75);
      const box = cy.elements().boundingBox();
      cy.pan({ x: container.clientWidth / 2 - ((box.x1 + box.x2) / 2) * 0.75, y: 30 - box.y1 * 0.75 });
    }
  }

  function applyIcons() {
    const byId = new Map(nodes.map((n) => [String(n.id), n]));
    cy.nodes().forEach((el) => {
      resolveVirtIcon(byId.get(el.id())).then((url) => { if (cy && !el.removed()) el.data("icon", url); });
    });
  }

  function draw({ keepView = false } = {}) {
    if (!container) return;
    const roots = filtered(tree);
    const elements = buildElements(roots);
    const pan = cy ? { ...cy.pan() } : null;
    const zoom = cy?.zoom();
    if (!cy) {
      cy = cytoscape({ container, elements, style: mapStyle(mapColors($theme)), minZoom: 0.1, maxZoom: 3, wheelSensitivity: 0.3 });
      cy.on("tap", "node", (e) => (selectedId = Number(e.target.id())));
      cy.on("tap", (e) => { if (e.target === cy) selectedId = null; });
    } else {
      cy.elements().remove();
      cy.add(elements);
    }
    runLayout(roots);
    if (keepView && pan) { cy.zoom(zoom); cy.pan(pan); }
    applySearch({ move: !keepView });
    applyIcons();
    markSelected(selectedId);
  }

  async function load({ keepView = false } = {}) {
    try {
      const res = await get("/virt/tree");
      sourceCount = res.sources;
      // last_seen changes in every pass: it is no reason to draw everything again
      const signature = JSON.stringify(res.data, (k, v) => (k === "last_seen" || k === "status_text" ? undefined : v));
      if (keepView && cy && signature === lastSignature) return;
      lastSignature = signature;
      tree = res.data;
      nodes = flatten(tree);
      draw({ keepView });
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      loading = false;
    }
  }

  function applySearch({ move = true } = {}) {
    if (!cy) return;
    const q = search.trim().toLowerCase();
    cy.nodes().removeClass("match dim");
    if (!q) return;
    const matches = cy.nodes().filter((n) => n.data("search").includes(q));
    if (!matches.length) return;
    cy.nodes().difference(matches).addClass("dim");
    matches.addClass("match");
    matches.predecessors("node").removeClass("dim"); // where it runs, for context
    if (!move) return;
    cy.stop();
    cy.maxZoom(1.6); // a single match would fill the screen
    cy.animate({ fit: { eles: matches.union(matches.predecessors()), padding: 60 }, duration: 300, complete: () => cy?.maxZoom(3) });
    if (matches.length === 1) selectedId = Number(matches[0].id());
  }

  async function readNow() {
    reading = true;
    try {
      await post("/virt/run", {});
      for (let i = 0; i < 60; i++) {
        await new Promise((r) => setTimeout(r, 1500));
        if (!(await get("/virt/sources")).running) break;
      }
      await load({ keepView: true });
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      reading = false;
    }
  }

  function setLayout(mode) {
    layoutMode = mode;
    localStorage.setItem("virtMapLayout", mode);
    draw();
  }

  function markSelected(id) {
    if (!cy) return;
    cy.nodes().unselect();
    if (id != null) cy.getElementById(String(id)).select();
  }

  $: selected = nodes.find((n) => n.id === selectedId) || null;
  $: markSelected(selectedId);
  $: machines = nodes.filter((n) => n.kind !== "host");
  $: counts = ["vm", "lxc", "oci", "docker"].map((k) => [KIND_LABELS[k], machines.filter((n) => n.kind === k).length]).filter(([, c]) => c);

  onMount(async () => {
    await tick();
    await load();
    if (selectedId && cy) {
      const el = cy.getElementById(String(selectedId));
      if (el.length) cy.animate({ center: { eles: el }, zoom: 1, duration: 300 });
    }
    refreshTimer = setInterval(() => { if (!document.hidden) load({ keepView: true }); }, 120000);
  });
  $: if (cy) cy.style(mapStyle(mapColors($theme)));

  onDestroy(followSidebar(() => cy));
  onDestroy(() => {
    clearInterval(refreshTimer);
    cy?.destroy();
    cy = null;
  });
</script>

<div class="virt-page">
  <div class="toolbar">
    <h2>Mapa virtual</h2>
    <input type="search" placeholder="Buscar por nombre, alias, IP, MAC, imagen o ID" bind:value={search} on:input={() => applySearch()} />
    <select aria-label="Servidor" bind:value={host} on:change={() => draw()}>
      <option value="">Todos los servidores</option>
      {#each tree as n (n.id)}<option value={String(n.id)}>{n.display_name}</option>{/each}
    </select>
    <select aria-label="Tipo" bind:value={kind} on:change={() => draw()}>
      <option value="">Todos los tipos</option>
      <option value="vm">Máquinas virtuales</option>
      <option value="lxc">LXC</option>
      <option value="oci">OCI</option>
      <option value="docker">Docker</option>
    </select>
    <label class="toggle">
      <input type="checkbox" bind:checked={onlyRunning} on:change={() => { localStorage.setItem("virtMapOnlyRunning", onlyRunning ? "1" : "0"); draw(); }} />
      Solo en marcha
    </label>
    <div class="layout-switch">
      <button class:active={layoutMode === "radial"} on:click={() => setLayout("radial")}>Radial</button>
      <button class:active={layoutMode === "tree"} on:click={() => setLayout("tree")}>Árbol</button>
    </div>
    <button class="secondary" on:click={readNow} disabled={reading || !sourceCount} aria-busy={reading}>{reading ? "Leyendo…" : "Leer ahora"}</button>
  </div>

  <div class="body">
    <div class="map" bind:this={container}>
      {#if loading}<p class="hint">Cargando…</p>
      {:else if !sourceCount}
        <p class="hint">Todavía no hay de dónde leer. Añade tu Proxmox, tus NAS y tus Docker en <a href="#/discovery">Descubrimiento</a>.</p>
      {:else if !nodes.length}
        <p class="hint">Aún no hay máquinas. Mira en <a href="#/discovery">Descubrimiento</a> si alguna fuente da error.</p>
      {/if}
    </div>
    {#if selected}
      <VirtPanel node={selected} {nodes} on:close={() => (selectedId = null)} on:select={(e) => (selectedId = e.detail)} on:saved={() => load({ keepView: true })} />
    {/if}
  </div>

  <div class="legend">
    <span><i class="dot on"></i>En marcha</span>
    <span><i class="dot off"></i>Parado</span>
    {#each counts as [name, c]}<span>{c} {name}</span>{/each}
    {#if machines.length}<span>{machines.filter((n) => n.status === "running").length} en marcha</span>{/if}
  </div>
</div>

<style>
  .virt-page { display: flex; flex-direction: column; height: calc(100vh - 110px); }
  .toolbar { display: flex; gap: 0.75rem; align-items: center; flex-wrap: wrap; margin-bottom: 0.5rem; }
  .toolbar h2 { margin: 0 1rem 0 0; font-size: 1.3rem; }
  .toolbar input[type="search"] { flex: 1; min-width: 220px; margin: 0; }
  .toolbar input[type="search"], .toolbar select { height: auto; padding-top: 0.4rem; padding-bottom: 0.4rem; font-size: 0.95rem; }
  .toolbar select { width: auto; margin: 0; }
  .toolbar button { width: auto; margin: 0; padding: 0.4rem 0.8rem; }
  .toggle { display: flex; align-items: center; gap: 0.3rem; margin: 0; white-space: nowrap; }
  .toggle input { margin: 0; }
  .layout-switch { display: flex; }
  .layout-switch button { border-radius: 0; background: transparent; color: var(--pico-primary); border: 1px solid var(--pico-primary); }
  .layout-switch button:first-child { border-radius: 6px 0 0 6px; }
  .layout-switch button:last-child { border-radius: 0 6px 6px 0; }
  .layout-switch button.active { background: var(--pico-primary-background); color: #fff; }
  .body { flex: 1; display: flex; min-height: 0; gap: 0.75rem; }
  .map { flex: 1; min-width: 0; position: relative; border: 1px solid var(--pico-muted-border-color, #e2e8f0); border-radius: 8px; background: var(--app-map-background); }
  .hint { position: absolute; top: 40%; width: 100%; text-align: center; color: var(--pico-muted-color, #64748b); z-index: 1; }
  .legend { display: flex; gap: 1.2rem; font-size: 0.8rem; color: var(--pico-muted-color, #64748b); padding-top: 0.4rem; flex-wrap: wrap; }
  .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; border: 2px solid; }
  .dot.on { border-color: #16a34a; }
  .dot.off { border-color: #94a3b8; border-style: dashed; }
</style>
