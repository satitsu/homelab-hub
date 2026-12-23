<script>
  // Shows a device's name with a pencil; click it to type an alias, Enter saves, Esc cancels.
  // An empty alias goes back to the discovered hostname.
  import { createEventDispatcher, tick } from "svelte";
  import { put } from "../../lib/api.js";
  import { addToast } from "../../lib/stores.js";

  export let device;
  export let endpoint = "/devices"; // where the alias is saved
  export let html = null; // optional pre-rendered (highlighted) name

  const dispatch = createEventDispatcher();
  let editing = false;
  let value = "";
  let input;
  let saving = false;

  async function start() {
    value = device.alias || "";
    editing = true;
    await tick();
    input?.focus();
    input?.select();
  }

  async function save() {
    if (!editing || saving) return;
    const alias = value.trim() || null;
    if (alias === (device.alias || null)) { editing = false; return; }
    saving = true;
    try {
      await put(`${endpoint}/${device.id}`, { alias });
      device = { ...device, alias, display_name: alias || device.hostname || device.mac_address };
      addToast(alias ? `Alias guardado: ${alias}` : "Alias quitado", "success");
      dispatch("saved", device);
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      saving = false;
      editing = false;
    }
  }

  function onKey(e) {
    if (e.key === "Enter") { e.preventDefault(); save(); }
    if (e.key === "Escape") { e.preventDefault(); editing = false; }
  }
</script>

{#if editing}
  <input
    class="alias-input"
    bind:this={input}
    bind:value
    placeholder={device.hostname || "Alias"}
    on:keydown={onKey}
    on:blur={save}
    on:click|stopPropagation
    disabled={saving}
  />
{:else}
  <span class="alias-view">
    <span class="alias-name">{#if html}{@html html}{:else}{device.display_name}{/if}</span>
    <button type="button" class="pencil" title={device.alias ? "Cambiar alias" : "Poner alias"} aria-label="Editar alias" on:click|stopPropagation={start}>
      <svg xmlns="http://www.w3.org/2000/svg" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>
    </button>
  </span>
{/if}

<style>
  .alias-view { display: inline-flex; align-items: center; gap: 0.25rem; }
  .pencil { background: none; border: none; padding: 0 0.15rem; margin: 0; width: auto; color: #94a3b8; cursor: pointer; line-height: 1; opacity: 0.5; }
  .pencil:hover, .pencil:focus { color: var(--pico-primary, #2563eb); opacity: 1; }
  :global(tr:hover) .pencil { opacity: 1; }
  .alias-input { margin: 0; padding: 0.15rem 0.4rem; height: auto; font-size: 0.85rem; width: 100%; min-width: 140px; }
</style>
