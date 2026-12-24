<script>
  // The icon of a machine; click it to choose another one. The choice is saved at once.
  import { createEventDispatcher } from "svelte";
  import { put } from "../../lib/api.js";
  import { addToast } from "../../lib/stores.js";
  import { CHOICES, logoUrl, ownIcon } from "../../lib/deviceIcons.js";
  import { iconFromFile, iconFromUrl, loadCatalog, logoLabel, normalize, searchLogos } from "../../lib/iconCatalog.js";

  export let item;                    // device or virtual machine
  export let endpoint = "/devices";   // where the icon is saved
  export let resolve;                 // (item) -> Promise of the image it has now

  const dispatch = createEventDispatcher();
  const MAX = 60;
  const POPULAR = ["proxmox", "synology", "unraid", "docker", "home-assistant", "microsoft-windows",
    "apple", "android", "raspberry-pi", "playstation", "alexa", "esphome"];

  let src = "";
  let open = false;
  let query = "";
  let names = null;
  let listError = "";
  let saving = false;
  let fileInput;

  $: show(item);
  $: own = ownIcon(item);
  $: isUrl = /^https?:\/\/\S+$/i.test(query.trim());
  $: drawings = isUrl ? [] : CHOICES.filter((c) => normalize(query).split(/\s+/).every((w) => normalize(`${c.label} ${c.words || ""}`).includes(w)));
  $: found = isUrl ? [] : query.trim() ? searchLogos(names || [], query) : POPULAR;

  async function show(of) {
    const url = await resolve(of);
    if (of === item) src = url;
  }

  function start() {
    query = listError = "";
    open = true;
    loadCatalog().then((list) => (names = list), (e) => (listError = e.message));
  }

  function modal(dialog) {
    dialog.showModal();
    dialog.querySelector("input[type=search]").focus();
  }

  async function save(icon) {
    if (saving) return;
    saving = true;
    try {
      const value = await icon;
      await put(`${endpoint}/${item.id}`, { icon: value });
      addToast(value ? "Icono guardado" : "El icono vuelve a ser el automático", "success");
      open = false;
      dispatch("saved");
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      saving = false;
    }
  }

  function onFile(e) {
    const file = e.target.files[0];
    e.target.value = "";
    if (file) save(iconFromFile(file));
  }
</script>

<button type="button" class="current" title="Cambiar icono" aria-label="Cambiar icono" on:click={start}>
  {#if src}<img {src} alt="" />{/if}
  <span class="pencil" aria-hidden="true">
    <svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>
  </span>
</button>

{#if open}
  <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-noninteractive-element-interactions (Esc closes it too) -->
  <dialog use:modal aria-label="Elegir icono" on:close={() => (open = false)} on:click|self={() => (open = false)}>
    <article aria-busy={saving}>
      <div class="top">
        <strong>Icono de {item.display_name}</strong>
        <button type="button" class="close" aria-label="Cerrar" on:click={() => (open = false)}>×</button>
      </div>
      <input type="search" bind:value={query} placeholder="Busca un logo o dibujo, o pega una URL" aria-label="Buscar icono" />

      <div class="results">
        {#if isUrl}
          <button type="button" class="use-url" disabled={saving} on:click={() => save(iconFromUrl(query.trim()))}>Usar esta imagen</button>
        {/if}
        <section class:last={!query.trim()}>
        {#if drawings.length}
          <h6>Dibujos</h6>
          <div class="grid">
            {#each drawings as c (c.key)}
              <button type="button" class="option" class:chosen={own === `generic:${c.key}`} disabled={saving} on:click={() => save(`generic:${c.key}`)}>
                <img src={c.src} alt="" /><span>{c.label}</span>
              </button>
            {/each}
          </div>
        {/if}
        </section>
        <section>
        {#if !isUrl}
          <h6>Logos</h6>
          {#if query.trim() && listError}
            <p class="muted">{listError}. Comprueba la conexión a internet de este navegador.</p>
          {:else if query.trim() && !names}
            <p class="muted" aria-busy="true">Buscando…</p>
          {:else if !found.length}
            <p class="muted">Ningún logo se llama así. Puedes subir una imagen.</p>
          {:else}
            <div class="grid">
              {#each found.slice(0, MAX) as name (name)}
                <button type="button" class="option" class:chosen={own === name} disabled={saving} title={logoLabel(name)} on:click={() => save(name)}>
                  <img src={logoUrl(name)} alt="" loading="lazy" /><span>{logoLabel(name)}</span>
                </button>
              {/each}
            </div>
            {#if found.length > MAX}<p class="muted">Hay {found.length - MAX} más: escribe algo más concreto.</p>{/if}
            {#if !query.trim()}<p class="muted">Estos son algunos. Busca por nombre entre {names ? names.length.toLocaleString("es") : "miles"}.</p>{/if}
          {/if}
        {/if}
        </section>
      </div>

      <div class="bottom">
        <button type="button" class="secondary" disabled={saving} on:click={() => fileInput.click()}>Subir imagen</button>
        <input bind:this={fileInput} type="file" accept="image/*" hidden on:change={onFile} />
        {#if own}<button type="button" class="secondary outline" disabled={saving} on:click={() => save(null)}>Volver al automático</button>{/if}
      </div>
    </article>
  </dialog>
{/if}

<style>
  .current { position: relative; flex-shrink: 0; width: 44px; height: 44px; margin: 0; padding: 5px; background: #fff; border: 1px solid var(--pico-muted-border-color, #e2e8f0); border-radius: 8px; }
  .current:hover, .current:focus-visible { border-color: var(--pico-primary); }
  .current img { display: block; width: 100%; height: 100%; object-fit: contain; }
  .pencil { position: absolute; right: -5px; bottom: -5px; display: flex; padding: 3px; border-radius: 50%; background: var(--pico-primary-background); color: #fff; }
  article { display: flex; flex-direction: column; width: min(640px, 94vw); max-width: none; height: min(640px, 88vh); margin: 0; padding: 1rem; font-size: 0.88rem; }
  .top { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.6rem; }
  .top strong { font-size: 1.05rem; overflow-wrap: anywhere; }
  .close { width: auto; padding: 0 0.5rem; margin: 0; background: none; border: none; color: var(--pico-muted-color, #64748b); font-size: 1.4rem; line-height: 1; }
  input[type="search"] { margin: 0; height: auto; padding-top: 0.45rem; padding-bottom: 0.45rem; font-size: 0.9rem; }
  .results { display: flex; flex-direction: column; flex: 1; min-height: 0; overflow-y: auto; padding: 0.2rem 0.3rem 0.6rem 0; }
  section { flex-shrink: 0; margin: 0; }
  .last { order: 1; } /* nothing typed yet: the logos go first, there are few */
  h6 { margin: 0.8rem 0 0.4rem; font-size: 0.8rem; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(84px, 1fr)); gap: 0.4rem; }
  .option { display: flex; flex-direction: column; align-items: center; gap: 0.3rem; width: auto; margin: 0; padding: 0.45rem 0.2rem; background: none; border: 1px solid transparent; border-radius: 8px; color: inherit; font-weight: inherit; }
  .option:hover, .option:focus-visible { border-color: var(--pico-primary); }
  .option.chosen { border-color: var(--pico-primary); background: rgba(59, 130, 246, 0.18); }
  .option img { width: 44px; height: 44px; padding: 5px; object-fit: contain; background: #fff; border-radius: 8px; }
  .option span { font-size: 0.7rem; line-height: 1.2; text-align: center; overflow-wrap: anywhere; }
  .use-url { align-self: flex-start; flex-shrink: 0; width: auto; margin: 0.8rem 0 0; padding: 0.4rem 0.9rem; font-size: 0.85rem; }
  .muted { margin: 0.5rem 0 0; color: var(--pico-muted-color, #64748b); font-size: 0.8rem; }
  .bottom { display: flex; flex-wrap: wrap; gap: 0.5rem; padding-top: 0.7rem; border-top: 1px solid var(--pico-muted-border-color, #e2e8f0); }
  .bottom button { width: auto; margin: 0; padding: 0.4rem 0.9rem; font-size: 0.85rem; }
</style>
