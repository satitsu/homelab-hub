<script>
  import Router from "svelte-spa-router";
  import Layout from "./components/Layout.svelte";
  import DocsPage from "./pages/DocsPage.svelte";
  import InventoryPage from "./pages/InventoryPage.svelte";
  import MapPage from "./pages/MapPage.svelte";
  import DiscoveryPage from "./pages/DiscoveryPage.svelte";
  import LanMapPage from "./pages/LanMapPage.svelte";
  import VirtMapPage from "./pages/VirtMapPage.svelte";
  import DevicesPage from "./pages/DevicesPage.svelte";
  import Toast from "./components/Toast.svelte";

  const routes = {
    "/": InventoryPage,
    "/inventory": InventoryPage,
    "/inventory/:type": InventoryPage,
    "/inventory/:type/:id": InventoryPage,
    "/map": MapPage,
    "/discovery": DiscoveryPage,
    "/lan": LanMapPage,
    "/virt": VirtMapPage,
    "/devices": DevicesPage,
    "/docs": DocsPage,
    "/docs/:id": DocsPage,
  };
</script>

<Layout>
  <Router {routes} />
</Layout>
<Toast />

<style>
  :global(body) {
    margin: 0;
    min-height: 100vh;
  }
  :global(#app) {
    min-height: 100vh;
  }
</style>
