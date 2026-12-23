<script>
  // Where VMs and containers are read from: Proxmox, Synology, Unraid, Docker, Arcane, Portainer.
  import { onMount } from "svelte";
  import { get, post, put, del } from "../../lib/api.js";
  import { addToast } from "../../lib/stores.js";

  const KINDS = {
    proxmox: {
      label: "Proxmox", url: "https://10.10.9.21:8006", user: "ID del token", userHint: "homelab@pve!mapa", secret: "Secreto del token",
      steps: [
        "En la web de Proxmox: Datacenter → Permissions → Users → Add. User name: homelab, Realm: Proxmox VE authentication server, y una contraseña cualquiera.",
        "Datacenter → Permissions → API Tokens → Add. User: homelab@pve, Token ID: mapa, y desmarca «Privilege Separation». Copia el Secret: solo se ve una vez.",
        "Datacenter → Permissions → Add → User Permission. Path: /, User: homelab@pve, Role: PVEAuditor (solo lectura), con «Propagate» marcado.",
        "Basta un nodo por clúster. Para que siga funcionando si ese nodo se apaga, pon las URL de varios separadas por comas.",
      ],
    },
    unraid: {
      label: "Unraid", url: "http://10.10.9.10", secret: "Clave API",
      steps: [
        "En la web de Unraid: Settings → Management Access → API Keys → Create API Key.",
        "Nombre: homelab-hub. Rol: VIEWER (solo lectura). Crea la clave y cópiala.",
        "Hace falta Unraid 7.2 o posterior; en versiones anteriores, instala antes el plugin Unraid Connect desde Apps.",
      ],
    },
    synology: {
      label: "Synology", url: "http://IP-del-NAS:5000", user: "Usuario", userHint: "homelab-hub", secret: "Contraseña",
      steps: [
        "Synology no tiene tokens: hace falta una cuenta. En DSM: Panel de control → Usuario y grupo → Crear. Nombre: homelab-hub.",
        "Grupo: administrators (Container Manager solo responde a administradores). En las carpetas compartidas marca «Sin acceso».",
        "No le actives la verificación en dos pasos.",
        "Si no quieres guardar aquí una cuenta de administrador, añade el NAS como «Docker» o por Arcane: se ven los contenedores, pero no las VM.",
      ],
    },
    docker: {
      label: "Docker", url: "http://10.10.8.5:2375",
      steps: [
        "Para los Docker que corren dentro de una VM o un LXC. En esa máquina arranca un proxy de solo lectura:",
        "docker run -d --name docker-proxy --restart unless-stopped -p 2375:2375 -e CONTAINERS=1 -e INFO=1 -v /var/run/docker.sock:/var/run/docker.sock:ro tecnativa/docker-socket-proxy",
        "Aquí pon la IP de la máquina con el puerto 2375. Los contenedores se cuelgan solos de su VM o LXC.",
        "Ojo: cualquiera de tu LAN podrá leer por ese puerto los datos de los contenedores, incluidas sus variables de entorno. Si gestionas ese Docker con Arcane, es mejor opción.",
      ],
    },
    arcane: {
      label: "Arcane", url: "http://IP-de-Arcane:3552", secret: "Clave API",
      steps: [
        "En Arcane: menú lateral → Sistema → Claves API → Crear clave de API. En Arcane 2 o anterior: Ajustes → Claves API.",
        "Ponle un nombre (homelab-hub) y deja vacía la caducidad. Si te pide permisos, marca solo List en Environments y List en Containers. Copia la clave: solo se ve una vez.",
        "Con una sola clave se leen el Docker de Arcane y todos sus agentes.",
        "Cada agente se cuelga de la máquina que se llame igual: si alguno sale suelto, ponle en Arcane el nombre de su VM, LXC o NAS.",
      ],
    },
    portainer: {
      label: "Portainer", url: "https://IP-de-Portainer:9443", secret: "Token de acceso",
      steps: [
        "En Portainer: tu usuario (arriba a la derecha) → My account → Access tokens → Add access token.",
        "Ponle un nombre, confirma tu contraseña y copia el token: solo se ve una vez.",
        "Con un solo token se leen todos los entornos Docker que tengas en Portainer.",
      ],
    },
  };

  let sources = [];
  let form = null; // source being added or edited
  let busy = null; // id of the source being read, or "form"
  let loaded = false;

  async function load() {
    try {
      sources = (await get("/virt/sources")).data;
    } catch (e) {
      addToast(e.message, "error");
    }
    loaded = true;
  }

  function edit(source) {
    form = source ? { ...source, username: source.username || "", secret: "" }
      : { kind: "proxmox", name: "", url: "", username: "", secret: "", verify_tls: false, enabled: true };
  }

  async function save() {
    busy = "form";
    try {
      const { id, kind, name, url, username, verify_tls, enabled } = form;
      const body = { kind, name: name.trim() || KINDS[kind].label, url, username, verify_tls, enabled };
      if (form.secret) body.secret = form.secret.trim(); // only sent when typed, so saving does not wipe it
      const saved = (await (id ? put(`/virt/sources/${id}`, body) : post("/virt/sources", body))).data;
      form = null;
      await load();
      if (saved.enabled) await read(saved);
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      busy = null;
    }
  }

  async function read(source) {
    busy = source.id;
    try {
      if (source.login_rejected) await put(`/virt/sources/${source.id}`, {}); // asked for by hand: try the login again
      const result = (await post(`/virt/sources/${source.id}/run`, {})).data;
      if (result.last_ok) addToast(`${source.name}: leído`, "success");
      else addToast(`${source.name}: ${result.last_message}`, "error");
    } catch (e) {
      addToast(e.message, "error");
    } finally {
      busy = null;
      await load();
    }
  }

  async function remove(source) {
    if (!confirm(`¿Quitar ${source.name} y sus máquinas del mapa?`)) return;
    try {
      await del(`/virt/sources/${source.id}`);
    } catch (e) {
      addToast(e.message, "error");
    }
    await load();
  }

  function fmt(ts) {
    return ts ? new Date(/Z|\+/.test(ts) ? ts : ts + "Z").toLocaleString() : "sin leer todavía";
  }

  onMount(load);
</script>

<article id="virt-sources">
  <header><strong>Máquinas virtuales y Docker</strong> <small>de aquí sale el <a href="#/virt">mapa virtual</a></small></header>
  {#if sources.length}
    <div class="table-scroll">
      <table>
        <thead><tr><th>Nombre</th><th>Tipo</th><th>Dirección</th><th>Última lectura</th><th></th></tr></thead>
        <tbody>
          {#each sources as s (s.id)}
            <tr class:off={!s.enabled}>
              <td>{s.name}</td>
              <td>{KINDS[s.kind]?.label || s.kind}</td>
              <td><code>{s.url}</code></td>
              <td>
                {#if !s.enabled}<span class="muted">desactivada</span>
                {:else if s.last_ok === null}<span class="muted">sin leer todavía</span>
                {:else if s.last_ok}<span class="ok">OK</span> · {s.machines} máquinas · {fmt(s.last_run)}
                {:else}<span class="err">Error</span> · {fmt(s.last_run)}{/if}
                {#if s.last_message}<br /><small class:err={!s.last_ok}>{s.last_message}{#if s.login_rejected}. No se reintenta hasta que lo guardes de nuevo{/if}</small>{/if}
              </td>
              <td><div class="buttons">
                <button type="button" class="small" disabled={busy !== null} aria-busy={busy === s.id} on:click={() => read(s)}>Leer ahora</button>
                <button type="button" class="small secondary" on:click={() => edit(s)}>Editar</button>
                <button type="button" class="small secondary outline" on:click={() => remove(s)}>Quitar</button>
              </div></td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {:else if loaded}
    <p class="muted">Añade tu Proxmox, tus NAS y tus Docker. Al elegir el tipo verás dónde se crea su clave.</p>
  {/if}

  {#if form}
    {@const kind = KINDS[form.kind]}
    <form on:submit|preventDefault={save}>
      <div class="grid">
        <label>Tipo
          <select bind:value={form.kind} disabled={!!form.id}>
            {#each Object.entries(KINDS) as [value, k]}<option {value}>{k.label}</option>{/each}
          </select>
        </label>
        <label>Nombre<input bind:value={form.name} placeholder={kind.label} /></label>
        <label>URL<input required bind:value={form.url} placeholder={kind.url} /></label>
      </div>
      <ol class="steps">{#each kind.steps as step}<li>{#if step.startsWith("docker run")}<code>{step}</code>{:else}{step}{/if}</li>{/each}</ol>
      {#if kind.secret}
        <div class="grid">
          {#if kind.user}<label>{kind.user}<input required autocomplete="off" bind:value={form.username} placeholder={kind.userHint} /></label>{/if}
          <label>{kind.secret}<input type="password" autocomplete="new-password" required={!form.has_secret} bind:value={form.secret} placeholder={form.has_secret ? "•••••• (guardado)" : ""} /></label>
        </div>
      {/if}
      <label><input type="checkbox" bind:checked={form.enabled} /> Leer en cada pasada</label>
      <label><input type="checkbox" bind:checked={form.verify_tls} /> Verificar el certificado TLS (déjalo desmarcado con el certificado de fábrica)</label>
      <div class="buttons">
        <button type="submit" disabled={busy !== null} aria-busy={busy === "form"}>Guardar y leer</button>
        <button type="button" class="secondary outline" on:click={() => (form = null)}>Cancelar</button>
      </div>
    </form>
  {:else}
    <button type="button" class="secondary add" on:click={() => edit(null)}>Añadir</button>
  {/if}
</article>

<style>
  .muted { color: var(--pico-muted-color); }
  .ok { color: var(--pico-ins-color); font-weight: 600; }
  .err { color: var(--pico-del-color); }
  .off { opacity: 0.6; }
  .table-scroll { overflow-x: auto; }
  .buttons { display: flex; gap: 0.4rem; }
  .buttons button, .add { width: auto; margin: 0; white-space: nowrap; }
  .small { padding: 0.25rem 0.6rem; font-size: 0.85rem; }
  .steps { font-size: 0.9rem; }
  .steps code { word-break: break-all; }
  form { margin: 1rem 0 0; }
</style>
