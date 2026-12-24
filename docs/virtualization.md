# Mapa virtual: máquinas virtuales, LXC, OCI y Docker

El **Mapa virtual** muestra qué corre en cada servidor. Se lee en cada pasada del
descubrimiento, justo después de la LAN, o con **Leer ahora**. Las fuentes se añaden en
**Descubrimiento → Máquinas virtuales y Docker → Añadir**. Todo es de solo lectura.

| Fuente | Qué se ve | Qué hace falta |
|---|---|---|
| Proxmox | Nodos, VM, LXC y OCI, con sus MAC, IPv4, IPv6 y sistema | Token con el rol PVEAuditor |
| Unraid | Contenedores y VM (de las VM, solo nombre y estado) | Clave API con el rol VIEWER |
| Synology | Contenedores y VM de Virtual Machine Manager | Cuenta administradora sin 2FA |
| Docker | Contenedores de cualquier máquina | Un proxy de solo lectura del socket |
| Arcane | Contenedores de su Docker y de todos sus agentes | Clave API |
| Portainer | Contenedores de todos sus entornos Docker | Token de acceso |

## Proxmox

1. **Datacenter → Permissions → Users → Add**. User name `homelab`, Realm *Proxmox VE authentication server*.
2. **Datacenter → Permissions → API Tokens → Add**. User `homelab@pve`, Token ID `mapa`, y desmarca
   *Privilege Separation*. Copia el Secret: solo se ve una vez.
3. **Datacenter → Permissions → Add → User Permission**. Path `/`, User `homelab@pve`, Role `PVEAuditor`, *Propagate* marcado.
4. En Homelab Hub: URL `https://<IP-de-un-nodo>:8006`, ID del token `homelab@pve!mapa` y el secreto.

Basta un nodo por clúster. Con varias URL separadas por comas se usa la primera que responda.

Las IP y el sistema de una VM los da el agente QEMU (**VM → Options → QEMU Guest Agent**, y el
paquete `qemu-guest-agent` dentro). Sin él, o en Proxmox 8, donde PVEAuditor no puede
leerlo, las IP salen del mapa de la LAN por la MAC.

## Unraid

**Settings → Management Access → API Keys → Create API Key**, con el rol `VIEWER`. Viene de
serie desde Unraid 7.2; antes hace falta el plugin Unraid Connect. Si la web redirige a
HTTPS o a una dirección `myunraid.net`, pon esa URL.

La API no da la MAC de las VM: se emparejan con el equipo de la LAN que se llame igual.

## Synology

DSM no tiene tokens. **Panel de control → Usuario y grupo → Crear**: usuario `homelab-hub`, grupo
`administrators`, *Sin acceso* en las carpetas compartidas y sin verificación en dos pasos. La URL es
`http://<IP-del-NAS>:5000` o `https://<IP-del-NAS>:5001`.

La contraseña se guarda en la base de datos de Homelab Hub sin cifrar, igual que el resto de
claves. Si prefieres no guardar una cuenta de administrador, añade el NAS como Docker o por Arcane.

Si DSM rechaza la contraseña no se vuelve a intentar hasta que la guardes de nuevo o pulses
**Leer ahora**, para que no bloquee la IP.

## Docker dentro de una VM o un LXC

En esa máquina:

```
docker run -d --name docker-proxy --restart unless-stopped -p 2375:2375 \
  -e CONTAINERS=1 -e INFO=1 -v /var/run/docker.sock:/var/run/docker.sock:ro \
  tecnativa/docker-socket-proxy
```

Y en Homelab Hub, tipo Docker con la URL `http://<IP>:2375`. Los contenedores se cuelgan solos de la VM o LXC que
tenga esa IP. El proxy no permite cambiar nada, pero cualquiera de la LAN podrá leer por ese
puerto los datos de los contenedores, incluidas sus variables de entorno.

## Arcane

**Sistema → Claves API → Crear clave de API** (en Arcane 2 o anterior, **Ajustes → Claves API**). Si pide permisos, basta con
*List* en *Environments* y *List* en *Containers*. La URL es `http://<IP-de-Arcane>:3552`.

Con una clave se leen el Docker donde corre Arcane y todos sus agentes. Cada agente se cuelga de la
máquina que se llame igual (en su fuente, en su alias o en la LAN) o, si no hay ninguna, de la VM o LXC desde
cuya IP se conecta. Si los agentes llegan a Arcane por un proxy inverso, esa IP es la del proxy y no se usa. Arcane no da la MAC de los
contenedores: los que tienen IP propia en la LAN se emparejan por ella.

## Portainer

**Tu usuario → My account → Access tokens → Add access token**. Con un token se leen todos los
entornos Docker. Un contenedor que también llegue por otra fuente solo sale una vez.

## Iconos y nombres

Las VM y los LXC llevan el logo de su sistema; los contenedores, el de su aplicación.

Para cambiar el icono de cualquier equipo, pincha en él y luego en el icono de su ficha. Se puede
elegir un logo de [dashboard-icons](https://dashboardicons.com), un dibujo genérico (cámara,
bombilla, portátil…), subir una imagen o pegar su dirección. **Volver al automático** quita el elegido.

El icono y el alias son los mismos aquí, en el mapa de la LAN y en Equipos.
