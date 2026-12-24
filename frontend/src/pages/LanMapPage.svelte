<script>
  import { onMount, onDestroy, tick } from "svelte";
  import cytoscape from "cytoscape";
  import dagre from "cytoscape-dagre";
  import { get } from "../lib/api.js";
  import { addToast } from "../lib/stores.js";
  import { FONT_FAMILY } from "../lib/font.js";
  import { followSidebar } from "../lib/sidebar.js";
  import { mapColors, theme } from "../lib/theme.js";
  import { genericIcon, UNPLACED_ICON } from "../lib/deviceIcons.js";
  import { resolveDeviceIcon } from "../lib/virtIcons.js";
  import { isWifiPort } from "../lib/wifi.js";
  import DevicePanel from "../components/lan/DevicePanel.svelte";

  cytoscape.use(dagre);

  let container;
  let cy;
  let devices = [];          // flat list, for the panel and search
  let unplacedCount = 0;
  let selectedId = null;
  let search = "";
  let onlyOnline = false;
  let layoutMode = localStorage.getItem("lanMapLayout") || "radial";
  let loading = true;
  let refreshTimer;
  let lastSignature = "";

  const UNPLACED_ID = "unplaced";

  function flatten(node, parentId, out) {
    out.push({ ...node, _parentId: parentId });
    for (const child of node.children || []) flatten(child, node.id, out);
  }

  function label(d) {
    const ip = d.ipv4?.[0] ? `\n${d.ipv4[0]}` : "";
    return `${d.display_name}${ip}`;
  }

  function buildElements(tree) {
    const flat = [];
    for (const root of tree.roots) flatten(root, null, flat);
    const unplaced = [];
    for (const u of tree.unplaced) flatten(u, null, unplaced);
    unplacedCount = tree.unplaced.length;
    devices = [...flat, ...unplaced];

    const nodes = [];
    const edges = [];
    for (const d of devices) {
      if (onlyOnline && !d.online && d.role === "host") continue;
      nodes.push({
        data: {
          id: String(d.id),
          label: label(d),
          role: d.role,
          online: d.online ? 1 : 0,
          icon: genericIcon(d),
          search: [d.display_name, d.hostname, d.alias, d.mac_address, d.vendor, ...(d.ipv4 || []), ...(d.ipv6 || [])]
            .filter(Boolean).join(" ").toLowerCase(),
        },
      });
    }
    const present = new Set(nodes.map((n) => n.data.id));
    for (const d of devices) {
      if (!present.has(String(d.id))) continue;
      let parent = d._parentId;
      if (parent == null && d.role !== "router" && tree.unplaced.some((u) => u.id === d.id)) parent = UNPLACED_ID;
      if (parent == null) continue;
      if (parent !== UNPLACED_ID && !present.has(String(parent))) continue;
      edges.push({
        data: { id: `e${d.id}`, source: String(parent), target: String(d.id), port: d.parent_port || "", manual: d.parent_locked ? 1 : 0, wifi: isWifiPort(d.parent_port) ? 1 : 0 },
      });
    }
    if (tree.unplaced.length) {
      nodes.push({ data: { id: UNPLACED_ID, label: `Sin ubicar (${tree.unplaced.length})`, role: "group", online: 1, icon: UNPLACED_ICON } });
    }
    return { nodes, edges };
  }

  const mapStyle = (colors) => [
    {
      selector: "node",
      style: {
        "background-color": "#ffffff",
        "background-image": "data(icon)",
        "background-fit": "none",
        "background-clip": "none",
        "background-width": "70%",
        "background-height": "70%",
        "border-width": 2,
        "border-color": colors.border,
        width: 34,
        height: 34,
        label: "data(label)",
        "font-size": 9, "font-family": FONT_FAMILY,
        "text-wrap": "wrap",
        "text-valign": "bottom",
        "text-margin-y": 4,
        color: colors.label, "font-weight": colors.labelWeight,
        "text-background-color": colors.labelBackground,
        "text-background-opacity": 0.85,
        "text-background-padding": 1,
        "min-zoomed-font-size": 7, // hide labels when zoomed far out (big speed-up with many devices)
      },
    },
    { selector: "node[online = 1]", style: { "border-color": colors.online } },
    { selector: "node[online = 0]", style: { opacity: 0.55, "border-style": "dashed" } },
    { selector: 'node[role = "router"]', style: { width: 64, height: 64, "border-width": 3, "font-size": 12, "font-weight": "bold" } },
    { selector: 'node[role = "switch"]', style: { width: 48, height: 48, shape: "round-rectangle", "font-size": 10, "font-weight": "bold" } },
    { selector: 'node[role = "ap"]', style: { width: 42, height: 42, shape: "round-rectangle" } },
    { selector: 'node[role = "group"]', style: { shape: "round-rectangle", "border-color": "#b45309", "border-style": "dashed", width: 44, height: 44 } },
    { selector: "node.match", style: { "border-color": "#f59e0b", "border-width": 4, "z-index": 10 } },
    { selector: "node.dim", style: { opacity: 0.15 } },
    { selector: "node:selected", style: { "border-color": colors.selected, "border-width": 4 } },
    {
      selector: "edge",
      style: { width: 1.5, "line-color": colors.edge, "curve-style": "bezier", "target-arrow-shape": "none" },
    },
    { selector: "edge[?wifi]", style: { "line-style": "dotted", width: 2, "line-color": colors.wifi } },
    { selector: "edge[?manual]", style: { "line-style": "dashed" } },
    {
      selector: "edge.show-port",
      style: { label: "data(port)", "font-size": 8, "font-family": FONT_FAMILY, color: colors.portLabel, "text-rotation": "autorotate", "text-background-color": colors.labelBackground, "text-background-opacity": 1 },
    },
  ];

  // Radial tree: the router in the centre, each depth on its own ring, and every
  // subtree gets an angle proportional to how many leaves it has, so branches never cross.
  function radialPositions() {
    const positions = {};
    const RING = 150;
    const children = (n) => n.outgoers("node").filter((c) => c.id() !== UNPLACED_ID);
    const leaves = new Map();
    const countLeaves = (n) => {
      const kids = children(n);
      const c = kids.length ? kids.reduce((sum, k) => sum + countLeaves(k), 0) : 1;
      leaves.set(n.id(), c);
      return c;
    };
    const place = (n, depth, start, end) => {
      const angle = (start + end) / 2;
      positions[n.id()] = depth === 0 ? { x: 0, y: 0 } : { x: Math.cos(angle) * depth * RING, y: Math.sin(angle) * depth * RING };
      const kids = children(n).sort((a, b) => (a.data("role") === "host") - (b.data("role") === "host"));
      const total = leaves.get(n.id()) || 1;
      let cursor = start;
      for (const k of kids) {
        const span = ((end - start) * (leaves.get(k.id()) || 1)) / total;
        place(k, depth + 1, cursor, cursor + span);
        cursor += span;
      }
    };
    const roots = cy.nodes('[role = "router"]').filter((n) => n.indegree() === 0);
    let offsetX = 0;
    roots.forEach((r) => {
      countLeaves(r);
      place(r, 0, 0, 2 * Math.PI);
      if (offsetX) for (const id of Object.keys(positions)) if (!positions[id].shifted) positions[id] = { x: positions[id].x + offsetX, y: positions[id].y, shifted: true };
      offsetX += 2 * (maxDepth(r) + 1) * RING;
    });
    // Everything not reached (unplaced group, orphan switches) goes in a grid to the right.
    const rest = cy.nodes().filter((n) => !positions[n.id()]);
    const placedX = Object.values(positions).map((p) => p.x);
    const left = (placedX.length ? Math.max(...placedX) : 0) + RING * 1.5;
    const cols = Math.max(2, Math.ceil(Math.sqrt(rest.length)));
    rest.sort((a, b) => (b.id() === UNPLACED_ID) - (a.id() === UNPLACED_ID)).forEach((n, i) => {
      positions[n.id()] = { x: left + (i % cols) * 90, y: -RING + Math.floor(i / cols) * 80 };
    });
    return positions;
  }

  function maxDepth(n) {
    const kids = n.outgoers("node");
    return kids.length ? 1 + Math.max(...kids.map(maxDepth)) : 0;
  }

  function layoutOptions() {
    if (layoutMode === "tree") {
      return { name: "dagre", rankDir: "TB", nodeSep: 18, rankSep: 70, animate: false };
    }
    const positions = radialPositions();
    return { name: "preset", positions: (n) => positions[n.id()], animate: false };
  }

  function runLayout() {
    if (!cy) return;
    cy.layout(layoutOptions()).run();
    cy.fit(undefined, 30);
  }

  async function applyBrandIcons() {
    const byId = new Map(devices.map((d) => [String(d.id), d]));
    await Promise.all(
      cy.nodes().map(async (n) => {
        const d = byId.get(n.id());
        if (!d) return; // the "unplaced" group
        const url = await resolveDeviceIcon(d);
        if (cy && !n.removed()) n.data("icon", url);
      })
    );
  }

  async function load({ keepView = false } = {}) {
    try {
      const tree = (await get("/devices/tree")).data;
      // Periodic refreshes only redraw when something changed, so the map does not
      // re-layout (and jump) every two minutes for nothing.
      const signature = JSON.stringify([tree, onlyOnline]);
      if (keepView && cy && signature === lastSignature) return;
      lastSignature = signature;
      const elements = buildElements(tree);
      const pan = cy?.pan();
      const zoom = cy?.zoom();
      if (!cy) {
        const big = elements.nodes.length > 120;
        cy = cytoscape({
          container, elements, style: mapStyle(mapColors($theme)), minZoom: 0.1, maxZoom: 3, wheelSensitivity: 0.3,
          // Large networks: draw a cached bitmap while panning/zooming instead of every node.
          textureOnViewport: big, hideEdgesOnViewport: big, motionBlur: false, pixelRatio: 1,
        });
        cy.on("tap", "node", (e) => {
          const id = e.target.id();
          selectedId = id === UNPLACED_ID ? null : Number(id);
        });
        cy.on("tap", (e) => { if (e.target === cy) selectedId = null; });
        cy.on("mouseover", "node", (e) => e.target.connectedEdges().addClass("show-port"));
        cy.on("mouseout", "node", (e) => e.target.connectedEdges().removeClass("show-port"));
      } else {
        cy.elements().remove();
        cy.add(elements);
      }
      runLayout();
      if (keepView && pan) { cy.zoom(zoom); cy.pan(pan); }
      applySearch();
      applyBrandIcons();
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      loading = false;
    }
  }

  function applySearch() {
    if (!cy) return;
    const q = search.trim().toLowerCase();
    cy.nodes().removeClass("match dim");
    if (!q) return;
    const matches = cy.nodes().filter((n) => (n.data("search") || "").includes(q));
    if (!matches.length) return;
    cy.nodes().difference(matches).addClass("dim");
    matches.addClass("match");
    // Keep the path to the router visible for context.
    matches.predecessors("node").removeClass("dim");
    cy.animate({ fit: { eles: matches.union(matches.predecessors()), padding: 60 }, duration: 300 });
    if (matches.length === 1) selectedId = Number(matches[0].id());
  }

  function setLayout(mode) {
    layoutMode = mode;
    localStorage.setItem("lanMapLayout", mode);
    runLayout();
  }

  $: selected = devices.find((d) => d.id === selectedId) || null;
  $: if (cy && selectedId != null) {
    cy.nodes().unselect();
    cy.getElementById(String(selectedId)).select();
  }

  async function onSaved() {
    await load({ keepView: true });
  }

  onMount(async () => {
    await tick();
    await load();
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

<div class="lan-page">
  <div class="toolbar">
    <h2>Mapa de la LAN</h2>
    <input
      type="search"
      placeholder="Buscar por nombre, alias, IP o MAC"
      bind:value={search}
      on:input={applySearch}
    />
    <label class="toggle">
      <input type="checkbox" bind:checked={onlyOnline} on:change={() => load({ keepView: true })} />
      Solo en línea
    </label>
    <div class="layout-switch">
      <button class:active={layoutMode === "radial"} on:click={() => setLayout("radial")}>Radial</button>
      <button class:active={layoutMode === "tree"} on:click={() => setLayout("tree")}>Árbol</button>
    </div>
    <button class="secondary" on:click={() => load()}>Recargar</button>
  </div>

  <div class="body">
    <div class="map" bind:this={container}>
      {#if loading}<p class="hint">Cargando…</p>{/if}
      {#if !loading && devices.length === 0}
        <p class="hint">Todavía no hay equipos. Ve a <a href="#/discovery">Descubrimiento</a> y lanza un escaneo.</p>
      {/if}
    </div>
    {#if selected}
      <DevicePanel device={selected} {devices} on:close={() => (selectedId = null)} on:saved={onSaved} />
    {/if}
  </div>

  <div class="legend">
    <span><i class="dot on"></i>En línea</span>
    <span><i class="dot off"></i>Desconectado</span>
    <span><i class="dots" style="border-color: {mapColors($theme).wifi}"></i>Por Wi-Fi</span>
    <span><i class="dash"></i>Colocado a mano</span>
    {#if unplacedCount}<span>{unplacedCount} sin ubicar: pínchalos y elige de qué switch cuelgan</span>{/if}
  </div>
</div>

<style>
  .lan-page { display: flex; flex-direction: column; height: calc(100vh - 110px); }
  .toolbar { display: flex; gap: 0.75rem; align-items: center; flex-wrap: wrap; margin-bottom: 0.5rem; }
  .toolbar h2 { margin: 0 1rem 0 0; font-size: 1.3rem; }
  .toolbar input[type="search"] { flex: 1; min-width: 220px; margin: 0; }
  .toolbar button { width: auto; margin: 0; padding: 0.4rem 0.8rem; }
  .toggle { display: flex; align-items: center; gap: 0.3rem; margin: 0; white-space: nowrap; }
  .toggle input { margin: 0; }
  .layout-switch { display: flex; }
  .layout-switch button { border-radius: 0; background: transparent; color: var(--pico-primary); width: auto; border: 1px solid var(--pico-primary); }
  .layout-switch button:first-child { border-radius: 6px 0 0 6px; }
  .layout-switch button:last-child { border-radius: 0 6px 6px 0; }
  .layout-switch button.active { background: var(--pico-primary-background); color: #fff; }
  .body { flex: 1; display: flex; min-height: 0; gap: 0.75rem; }
  .map { flex: 1; min-width: 0; position: relative; border: 1px solid var(--pico-muted-border-color, #e2e8f0); border-radius: 8px; background: var(--app-map-background); }
  .hint { position: absolute; top: 40%; width: 100%; text-align: center; color: var(--pico-muted-color, #64748b); }
  .legend { display: flex; gap: 1.2rem; font-size: 0.8rem; color: var(--pico-muted-color, #64748b); padding-top: 0.4rem; flex-wrap: wrap; }
  .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; border: 2px solid; }
  .dot.on { border-color: #16a34a; }
  .dot.off { border-color: #94a3b8; border-style: dashed; }
  .dots { display: inline-block; width: 18px; border-top: 3px dotted; margin-right: 4px; vertical-align: middle; }
  .dash { display: inline-block; width: 18px; border-top: 2px dashed #94a3b8; margin-right: 4px; vertical-align: middle; }
</style>
