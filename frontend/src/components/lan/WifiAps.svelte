<script>
  // OpenWrt access points: the list, with the login of each one, and the one they share.
  import { get, post, put, del } from "../../lib/api.js";
  import { addToast } from "../../lib/stores.js";
  import AliasEditor from "./AliasEditor.svelte";

  export let settings;
  export let results = {};   // {IP: result} of the last run
  const EMPTY = { hosts: "", username: "", password: "" };
  let rows = [];
  let added = { ...EMPTY };
  let user = settings.openwrt_user;
  let password = "";
  let saving = false;
  let removing = null;       // id of the row that is asking for confirmation

  const editable = (ap) => ({ ...ap, _host: ap.host, _user: ap.username || "", _pass: "" });

  async function loadRows() {
    const typed = new Map(rows.map((r) => [r.id, r]));
    rows = (await get("/access-points")).data.map((ap) => {
      // Keep what is typed and not saved yet.
      const old = typed.get(ap.id);
      return old && changed(old) ? { ...ap, _host: old._host, _user: old._user, _pass: old._pass } : editable(ap);
    });
  }

  function changed(ap) {
    return ap._host.trim() !== ap.host || ap._user.trim() !== (ap.username || "") || ap._pass !== "";
  }

  // Again after each run, which is when names and refused logins can change.
  $: results, loadRows().catch((e) => addToast(e.message, "error"));

  async function attempt(action, message) {
    saving = true;
    try {
      await action();
      await loadRows();
      addToast(message, "success");
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      saving = false;
    }
  }

  const add = () => attempt(async () => {
    await post("/access-points", added);
    added = { ...EMPTY };
  }, "Añadido. Se leerá en el próximo escaneo");

  const saveRow = (ap, extra = {}) => attempt(async () => {
    const body = { host: ap._host, username: ap._user, ...extra };
    if (ap._pass) body.password = ap._pass;      // only sent when typed
    const saved = (await put(`/access-points/${ap.id}`, body)).data;
    rows = rows.map((r) => (r.id === ap.id ? editable(saved) : r));
  }, `${ap._host} guardado`);

  const removeRow = (ap) => attempt(async () => {
    await del(`/access-points/${ap.id}`);
    removing = null;
  }, `${ap.host} quitado de la lista`);

  const saveShared = () => attempt(async () => {
    const body = { openwrt_user: user.trim() };
    if (password) body.openwrt_password = password;
    settings.openwrt_password_set = (await put("/discovery/settings", body)).data.openwrt_password_set;
    password = "";
  }, "Acceso común guardado");

  function outcome(r) {
    if (!r) return "aún sin leer";
    if (!r.ok) return r.error;
    return `${r.clients} ${r.clients === 1 ? "cliente" : "clientes"}${r.unknown ? ` (${r.unknown} sin identificar)` : ""}`;
  }
</script>

<article>
  <header><strong>Puntos de acceso OpenWRT</strong> <small>qué equipos están conectados por Wi-Fi a cada uno</small></header>
  <div class="table-scroll">
    <table>
      <thead><tr><th>Punto de acceso</th><th>IP</th><th>Usuario</th><th>Contraseña</th><th>Última lectura</th><th></th></tr></thead>
      <tbody>
        {#each rows as ap (ap.id)}
          <tr>
            <td>
              {#if ap.device}{#key ap.device.display_name}<AliasEditor device={ap.device} on:saved={loadRows} />{/key}<br /><small class="muted">{ap.device.mac_address}</small>
              {:else}<span class="muted">sin detectar</span>{/if}
            </td>
            <td><input class="ip" aria-label="IP" autocomplete="off" bind:value={ap._host} /></td>
            <td><input aria-label="Usuario" autocomplete="off" bind:value={ap._user} placeholder="el común" /></td>
            <td>
              <input type="password" aria-label="Contraseña" autocomplete="new-password" bind:value={ap._pass}
                placeholder={ap.has_password ? "•••••• (propia)" : "la común"} />
              {#if ap.has_password}<button type="button" class="link" disabled={saving} on:click={() => saveRow(ap, { password: "" })}>usar la común</button>{/if}
            </td>
            <td class="result" class:err={results[ap.host] && !results[ap.host].ok}>{outcome(results[ap.host])}</td>
            <td class="buttons">
              {#if removing === ap.id}
                <button type="button" class="small danger" disabled={saving} on:click={() => removeRow(ap)}>Sí, quitar</button>
                <button type="button" class="small secondary outline" on:click={() => (removing = null)}>No</button>
              {:else}
                <button type="button" class="small" disabled={saving || !changed(ap)} on:click={() => saveRow(ap)}>Guardar</button>
                <button type="button" class="small secondary outline" on:click={() => (removing = ap.id)}>Quitar</button>
              {/if}
            </td>
          </tr>
        {:else}
          <tr><td colspan="6" class="muted">Aún no hay ninguno. Añade el primero aquí debajo.</td></tr>
        {/each}
      </tbody>
    </table>
  </div>

  <form class="line" on:submit|preventDefault={add}>
    <label>Añadir por IP o rango<input autocomplete="off" required bind:value={added.hosts} placeholder="p. ej. 10.10.9.111-116" /></label>
    <label>Usuario<input autocomplete="off" bind:value={added.username} placeholder="el común" /></label>
    <label>Contraseña<input type="password" autocomplete="new-password" bind:value={added.password} placeholder="la común" /></label>
    <button type="submit" disabled={saving}>Añadir</button>
  </form>

  <form class="line" on:submit|preventDefault={saveShared}>
    <label>Usuario común<input autocomplete="off" bind:value={user} placeholder="root" /></label>
    <label>Contraseña común
      <input type="password" autocomplete="new-password" bind:value={password}
        placeholder={settings.openwrt_password_set ? "•••••• (guardada)" : "la de LuCI"} />
    </label>
    <button type="submit" class="secondary" disabled={saving}>Guardar acceso común</button>
  </form>
  <small class="muted">El acceso común se usa en los que no tengan usuario o contraseña propios.</small>
</article>

<style>
  .muted { color: var(--pico-muted-color); }
  .err { color: var(--pico-del-color); }
  .small { padding: 0.25rem 0.6rem; font-size: 0.85rem; width: auto; margin: 0; }
  .table-scroll { overflow-x: auto; }
  td, th { padding: 0.5rem 0.4rem; }
  td:first-child { min-width: 10rem; }
  td input { margin: 0; padding: 0.3rem 0.5rem; height: auto; font-size: 0.8rem; min-width: 8rem; }
  .result { min-width: 9rem; font-size: 0.85rem; }
  .buttons { white-space: nowrap; }
  .danger { background: #b91c1c; border-color: #b91c1c; color: #fff; }
  .link { background: none; border: none; color: var(--pico-primary); padding: 0; margin: 0; width: auto; font-size: 0.75rem; }
  .line { display: flex; gap: 0.75rem; align-items: flex-end; flex-wrap: wrap; margin: 1rem 0 0.5rem; }
  .line label { flex: 1; min-width: 11rem; margin: 0; }
  .line input { margin-bottom: 0; }
  .line button { width: auto; margin: 0; }
</style>
