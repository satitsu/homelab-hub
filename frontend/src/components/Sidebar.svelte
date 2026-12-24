<script>
  import { location } from "svelte-spa-router";
  import { setSidebarCollapsed, sidebarCollapsed } from "../lib/sidebar.js";

  const inventoryTypes = [
    { key: "hardware", label: "Hardware" },
    { key: "vms", label: "VMs" },
    { key: "apps", label: "Apps" },
    { key: "storage", label: "Storage" },
    { key: "networks", label: "Networks" },
    { key: "misc", label: "Misc" },
  ];

  let inventoryExpanded = false;

  function isActive(itemPath, currentPath) {
    if (itemPath === "/") return currentPath === "/";
    return currentPath.startsWith(itemPath);
  }

  function isInventoryActive(currentPath) {
    return currentPath.startsWith("/inventory");
  }

  function toggleInventory() {
    if ($sidebarCollapsed) {
      // There is no room for the subsections: open the menu to show them
      setSidebarCollapsed(false);
      inventoryExpanded = true;
      return;
    }
    inventoryExpanded = !inventoryExpanded;
  }
</script>

<nav class="sidebar" class:collapsed={$sidebarCollapsed}>
  <button
    class="collapse-toggle"
    title={$sidebarCollapsed ? "Desplegar menú" : "Plegar menú"}
    aria-expanded={!$sidebarCollapsed}
    on:click={() => setSidebarCollapsed(!$sidebarCollapsed)}
  >
    <span class="icon"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/><path d={$sidebarCollapsed ? "M13.5 9.5l2.5 2.5-2.5 2.5" : "M16 9.5L13.5 12l2.5 2.5"}/></svg></span>
    <span class="label">Plegar menú</span>
  </button>
  <ul class="nav-list">
    <li>
      <div 
        class="section-header" 
        class:active={isInventoryActive($location)}
        title={$sidebarCollapsed ? "Inventory" : undefined}
        on:click={toggleInventory}
        on:keydown={(e) => e.key === 'Enter' && toggleInventory()}
        tabindex="0"
      >
        <span class="icon"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg></span>
        <span class="label section-title">Inventory</span>
        <span class="expand-icon">
          {#if inventoryExpanded}
            <svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>
          {:else}
            <svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg>
          {/if}
        </span>
      </div>
      {#if inventoryExpanded && !$sidebarCollapsed}
        <ul class="subsection">
          {#each inventoryTypes as type}
            <li>
              <a
                href={"#/inventory/" + type.key}
                class:active={$location === "/inventory/" + type.key}
              >
                {type.label}
              </a>
            </li>
          {/each}
        </ul>
      {/if}
    </li>
    <li>
      <a
        href="#/map"
        title={$sidebarCollapsed ? "Map" : undefined}
        class:active={isActive("/map", $location)}
      >
        <span class="icon"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="6" r="2"/><circle cx="18" cy="6" r="2"/><circle cx="12" cy="18" r="2"/><line x1="8" y1="6" x2="16" y2="6"/><line x1="7" y1="8" x2="11" y2="16"/><line x1="17" y1="8" x2="13" y2="16"/></svg></span>
        <span class="label">Map</span>
      </a>
    </li>
    <li>
      <a
        href="#/devices"
        title={$sidebarCollapsed ? "Equipos" : undefined}
        class:active={isActive("/devices", $location)}
      >
        <span class="icon"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg></span>
        <span class="label">Equipos</span>
      </a>
    </li>
    <li>
      <a
        href="#/lan"
        title={$sidebarCollapsed ? "Mapa LAN" : undefined}
        class:active={isActive("/lan", $location)}
      >
        <span class="icon"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="5" rx="1"/><rect x="2" y="17" width="6" height="5" rx="1"/><rect x="16" y="17" width="6" height="5" rx="1"/><path d="M12 7v5M5 17v-2.5h14V17M12 12v2.5"/></svg></span>
        <span class="label">Mapa LAN</span>
      </a>
    </li>
    <li>
      <a
        href="#/virt"
        title={$sidebarCollapsed ? "Mapa virtual" : undefined}
        class:active={isActive("/virt", $location)}
      >
        <span class="icon"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/></svg></span>
        <span class="label">Mapa virtual</span>
      </a>
    </li>
    <li>
      <a
        href="#/discovery"
        title={$sidebarCollapsed ? "Descubrimiento" : undefined}
        class:active={isActive("/discovery", $location)}
      >
        <span class="icon"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg></span>
        <span class="label">Descubrimiento</span>
      </a>
    </li>
    <li>
      <a
        href="#/docs"
        title={$sidebarCollapsed ? "Docs" : undefined}
        class:active={isActive("/docs", $location)}
      >
        <span class="icon"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><line x1="10" y1="9" x2="8" y2="9"/></svg></span>
        <span class="label">Docs</span>
      </a>
    </li>
  </ul>
</nav>

<style>
  .sidebar {
    width: 220px;
    min-width: 220px;
    background: var(--pico-card-background-color, #1a1a2e);
    border-right: 1px solid var(--pico-muted-border-color, #333);
    display: flex;
    flex-direction: column;
    padding: 0;
    overflow-y: auto;
    flex-shrink: 0;
    height: 100vh;
    letter-spacing: -0.02em;
    position: sticky;
    top: 0;
  }
  
  .nav-list {
    list-style: none;
    padding: 0.5rem 0;
    margin: 0;
    flex: 1;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
  }
  /* Pico pads every nav li and pulls its links out with negative margins. */
  .nav-list li {
    display: block;
    width: 100%;
    margin: 0;
    padding: 0;
  }
  .sidebar li a {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    margin: 0;
    padding: 0.35rem 1rem;
    text-decoration: none;
    color: var(--app-nav-color);
    font-weight: var(--app-nav-weight);
    border-radius: 0;
    transition: background 0.15s;
    width: 100%;
    box-sizing: border-box;
  }
  .sidebar li a:hover {
    background: transparent;
  }
  .sidebar li a.active {
    color: var(--app-nav-active-color);
    background: var(--app-nav-active-background);
    font-weight: 700;
  }
  .icon {
    font-size: 1.1rem;
    width: 1.5rem;
    text-align: center;
    flex-shrink: 0;
  }
  .collapse-toggle {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    width: 100%;
    margin: 0;
    padding: 0.6rem 1rem;
    flex-shrink: 0;
    border: none;
    border-bottom: 1px solid var(--pico-muted-border-color, #333);
    border-radius: 0;
    background: transparent;
    color: var(--pico-muted-color);
    font-size: 0.85rem;
    text-align: left;
  }
  .collapse-toggle:hover {
    color: var(--app-nav-active-color);
  }
  .collapse-toggle:focus:not(:focus-visible) {
    box-shadow: none;
  }
  /* Folded: a strip of icons. The labels stay for screen readers. */
  .sidebar.collapsed {
    width: 3.5rem;
    min-width: 3.5rem;
  }
  .collapsed .label {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }
  .collapsed .expand-icon {
    display: none;
  }
  .collapsed .section-header.active {
    background: var(--app-nav-active-background) !important;
  }
  .section-header {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.35rem 1rem;
    color: var(--app-nav-color);
    font-weight: var(--app-nav-weight);
    cursor: pointer;
    width: 100%;
    box-sizing: border-box;
    transition: background 0.15s;
    background: transparent;
    border: none;
    border-radius: 0;
    text-decoration: none;
  }
  :global(nav.sidebar),
  :global(nav.sidebar ul) {
    padding: 0;
    margin: 0;
  }
  :global(nav.sidebar .section-header) {
    color: var(--app-nav-color) !important;
    padding-left: 1rem;
  }
  :global(nav.sidebar .section-header.active) {
    color: var(--app-nav-active-color) !important;
  }
  .section-header:hover {
    background: transparent;
  }
  .section-header:focus,
  .section-header:focus-visible {
    outline: none;
    background: transparent;
  }
  .section-header.active {
    color: var(--app-nav-active-color);
    background: transparent !important;
  }
  .section-title {
    flex: 1;
  }
  .expand-icon {
    display: flex;
    align-items: center;
    flex-shrink: 0;
  }
  .subsection {
    padding: 0;
    margin: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
  }
  .sidebar .subsection a {
    padding: 0.2rem 1rem 0.2rem 3rem;
    font-size: 0.9rem;
  }
</style>
