<script>
  // OpenWrt access points: which ones to read, the login they share and each one's own.
  import { get, put } from "../../lib/api.js";
  import { addToast } from "../../lib/stores.js";
  import AliasEditor from "./AliasEditor.svelte";

  export let settings;
  export let results = {};   // {IP: result} of the last run
  let list = settings.openwrt_aps;
  let user = settings.openwrt_user;
  let password = "";
  let saving = false;
  let rows = [];

  async function loadRows() {
    const devices = (await get("/devices")).data;
    rows = devices
      .filter((d) => d.web_driver === "openwrt")
      .map((d) => ({ ...d, _user: d.web_user || "", _pass: "" }))
      .sort((a, b) => a.management_ip.localeCompare(b.management_ip, "es", { numeric: true }));
  }

  // Again after each run: it is what turns the addresses of the list into access points.
  $: results, loadRows().catch((e) => addToast(e.message, "error"));
  $: missing = Object.entries(results).filter(([ip, r]) => !r.ok && !rows.some((d) => d.management_ip === ip));

  async function save() {
    saving = true;
    try {
      const body = { openwrt_aps: list, openwrt_user: user.trim() };
      if (password) body.openwrt_password = password;   // only sent when typed
      const saved = (await put("/discovery/settings", body)).data;
      settings.openwrt_password_set = saved.openwrt_password_set;
      password = "";
      addToast("Puntos de acceso guardados", "success");
      await loadRows();
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      saving = false;
    }
  }

  async function saveRow(ap, clear = false) {
    const body = clear ? { web_user: null, web_password: "" } : { web_user: ap._user.trim() || null };
    if (!clear && ap._pass) body.web_password = ap._pass;
    try {
      const saved = (await put(`/devices/${ap.id}`, body)).data;
      rows = rows.map((r) => (r.id === ap.id ? { ...saved, _user: saved.web_user || "", _pass: "" } : r));
      addToast(`${ap.display_name} guardado`, "success");
    } catch (e) {
      addToast(e.message, "error");
    }
  }

  function outcome(r) {
    if (!r) return "aún sin leer";
    if (!r.ok) return r.error;
    return `${r.clients} ${r.clients === 1 ? "cliente" : "clientes"}${r.unknown ? ` (${r.unknown} sin identificar)` : ""}`;
  }
</script>

<article>
  <header><strong>Puntos de acceso OpenWRT</strong> <small>qué equipos están conectados por Wi-Fi a cada uno</small></header>
  <form on:submit|preventDefault={save}>
    <label>IPs de los puntos de acceso, separadas por comas (admite rangos)
      <input autocomplete="off" bind:value={list} placeholder="p. ej. 10.10.9.111-116, 10.10.9.141" />
    </label>
    <div class="grid">
      <label>Usuario común<input autocomplete="off" bind:value={user} placeholder="root" /></label>
      <label>Contraseña común
        <input type="password" autocomplete="new-password" bind:value={password}
          placeholder={settings.openwrt_password_set ? "•••••• (guardada)" : "la de LuCI"} />
      </label>
    </div>
    <button type="submit" class="save" aria-busy={saving} disabled={saving}>Guardar puntos de acceso</button>
  </form>
  {#each missing as [ip, r]}<p class="err">{ip}: {r.error}</p>{/each}
  {#if rows.length}
    <div class="table-scroll">
      <table>
        <thead><tr><th>Punto de acceso</th><th>Última lectura</th><th>Acceso propio (si no usa el común)</th><th></th></tr></thead>
        <tbody>
          {#each rows as ap (ap.id)}
            <tr>
              <td><AliasEditor device={ap} on:saved={loadRows} /><br /><small class="muted">{ap.management_ip} · {ap.mac_address}</small></td>
              <td class:err={results[ap.management_ip] && !results[ap.management_ip].ok}>{outcome(results[ap.management_ip])}</td>
              <td>
                <div class="login">
                  <input autocomplete="off" aria-label="Usuario propio" bind:value={ap._user} placeholder="usuario común" />
                  <input type="password" autocomplete="new-password" aria-label="Contraseña propia" bind:value={ap._pass}
                    placeholder={ap.has_web_password ? "contraseña guardada" : "contraseña común"} />
                </div>
              </td>
              <td class="buttons">
                <button type="button" class="small" on:click={() => saveRow(ap)}>Guardar</button>
                {#if ap.has_web_password}<button type="button" class="small secondary outline" on:click={() => saveRow(ap, true)}>Usar el común</button>{/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</article>

<style>
  .muted { color: var(--pico-muted-color); }
  .err { color: var(--pico-del-color); }
  .save { width: auto; }
  .small { padding: 0.25rem 0.6rem; font-size: 0.85rem; width: auto; margin: 0; }
  .table-scroll { overflow-x: auto; }
  td:first-child { min-width: 11rem; }
  td input { margin: 0; padding: 0.3rem 0.5rem; height: auto; font-size: 0.8rem; min-width: 9rem; }
  .login { display: flex; gap: 0.3rem; }
  .buttons { white-space: nowrap; }
</style>
