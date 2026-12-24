# Descubrimiento de la LAN

Homelab Hub combina varias fuentes en cada pasada (cada 10 minutos por defecto, o con
**Descubrimiento → Ejecutar ahora**). Todo se configura en la página **Descubrimiento**.

| Fuente | Qué aporta | Prioridad para nombres |
|---|---|---|
| Alias manual | El nombre que tú le pongas | 1 (siempre gana) |
| Technitium (DHCP) | MAC, IPv4, hostname | 2 |
| UniFi | Clientes, IPv6, puerto/AP por el que se conectan, equipos UniFi | 3 |
| Puntos de acceso OpenWRT | Qué equipos están conectados por Wi-Fi a cada uno: red, banda y señal | — |
| SNMP / LLDP | Qué MAC está en qué puerto de cada switch, y qué switch cuelga de cuál | — |
| Web del switch | Qué MAC está en qué puerto, en switches sin SNMP | — |
| ARP / NDP | Todo lo que responde en la red, IPv4 e IPv6 | — |
| DNS inverso | Nombres para lo que nadie más nombra | 4 |

Para la topología (de quién cuelga cada equipo) gana la fuente más concreta:
manual > punto de acceso Wi-Fi > LLDP > SNMP o web del switch > UniFi > deducido. Si colocas un equipo a mano, el descubrimiento ya no lo mueve.

## Equipos que dejan de verse

A los 30 minutos sin verse, un equipo pasa a «desconectado». A los 30 días se borra solo.
Los dos plazos se cambian en **Descubrimiento → General**; con 0 días no se borra nunca.
No se borran solos el router, los switches, los APs, los equipos que hayas personalizado
(alias, icono, notas, tipo, IP a mano o colocados a mano) ni los que alguna fuente siga
conociendo, por ejemplo por una concesión DHCP. A mano se puede borrar cualquiera con el botón
**Eliminar** de su ficha.

## IPs antiguas

Cuando un equipo cambia de IP (v4 o v6), la anterior pasa a «IPs antiguas» en su ficha, con la
última vez que se vio. Ocurre cuando lleva 30 minutos sin verse (el mismo plazo que para
«desconectado») y, mientras, el equipo ya usa otra del mismo tipo u otro equipo se ha quedado
con ella. Un equipo apagado conserva su última IP.

Tener varias IPs a la vez es normal, sobre todo en IPv6: todas las que se siguen viendo cuentan
como activas. A las IPv6 que ninguna fuente menciona se les pregunta con un ping antes de retirarlas.

Se guardan las 3 IPv4 y las 3 IPv6 antiguas más recientes de cada equipo; el número se cambia en
**Descubrimiento → General** (0 = ninguna). El mapa, el listado y el CSV solo muestran las
activas; el buscador de **Equipos** encuentra también por las antiguas. Las IPs puestas a mano no se retiran.

## Technitium: crear un token

1. Entra en la consola web de Technitium (`http://10.10.9.1:5380`).
2. Recomendado: en **Administration → Users** crea un usuario `homelab-hub` y, en
   **Administration → Groups/Permissions**, dale solo **DhcpServer: View**.
3. Con ese usuario, menú de usuario (arriba a la derecha) → **Create API Token**, ponle un nombre y copia el token.
4. En Homelab Hub: URL `http://10.10.9.1:5380` y pega el token.

## UniFi (UCG Fiber): crear una clave API

1. Abre la app **Network** del UCG Fiber.
2. **Settings → Control Plane → Integrations** → **Create API Key**. Copia la clave (solo se muestra una vez).
3. En Homelab Hub: URL `https://<IP-del-UCG>`, sitio `default` y pega la clave.
   Deja sin marcar "Verificar el certificado TLS" si usas el certificado de fábrica.

## Puntos de acceso OpenWRT

En **Descubrimiento → Puntos de acceso OpenWRT** añade tus APs por su IP; con un rango
(`10.10.9.111-116`) se añaden varios a la vez. Cada uno tiene su fila, donde puedes cambiar
la IP, el usuario y la contraseña (los mismos con los que entras en LuCI) o quitarlo. Las
casillas de acceso que dejes vacías usan el acceso común, por si varios lo comparten.

No hay que instalar nada: basta con que tengan LuCI. Funciona también con el firmware de
GL.iNet (probado con el Flint 4) si tiene LuCI instalado; se lee por el puerto 80, así que
no hace falta indicar el 8080.

- **Cambia la IP de un AP:** edítala en su fila.
- **Cambias el equipo y mantienes la IP:** no hay que tocar nada, salvo la contraseña si es otra.
- **Retiras un AP:** quítalo de la lista. El equipo sigue en el mapa como desconectado hasta
  que lo borres: pínchalo en el mapa o en Equipos y pulsa **Eliminar**.

En cada pasada la app pregunta a cada AP quién está conectado y cuelga esos equipos de él,
con su red, banda y señal. No cambia nada en el AP. Un equipo que se apaga o se va se queda
en el último AP en que se vio; si vuelve por cable u otro AP, se mueve solo. "Sin
identificar" son conexiones con una MAC que ninguna otra fuente ha visto en la LAN. La
contraseña viaja por HTTP sin cifrar, igual que cuando entras con el navegador.

Los AP de UniFi no van aquí: sus clientes llegan con la clave API de UniFi.

### Opcional: un usuario que solo pueda leer la Wi-Fi

Para no guardar la contraseña de `root` en la app, pega esto por SSH en cada AP, cambiando
`CONTRASEÑA`, y usa el usuario `homelab-hub`:

```
cat > /usr/share/rpcd/acl.d/homelab-hub.json <<'EOF'
{"homelab-hub": {"description": "Homelab Hub: clientes Wi-Fi, solo lectura",
 "read": {"ubus": {"iwinfo": ["devices", "info", "assoclist"], "hostapd.*": ["get_clients", "get_status"]}}}}
EOF
HASH="$(uhttpd -m 'CONTRASEÑA')"
if [ -n "$HASH" ]; then
  uci set rpcd.homelabhub=login
  uci set rpcd.homelabhub.username='homelab-hub'
  uci set rpcd.homelabhub.password="$HASH"
  uci -q delete rpcd.homelabhub.read
  uci add_list rpcd.homelabhub.read='homelab-hub'
  uci commit rpcd && /etc/init.d/rpcd restart
  echo /usr/share/rpcd/acl.d/homelab-hub.json >> /etc/sysupgrade.conf
else echo "No se pudo cifrar la contraseña: no se ha creado el usuario"; fi
```

## SNMP en los switches

Activa SNMP v2c de **solo lectura** y, si el switch lo permite, LLDP. En
"Comunidades por defecto" puedes poner varias separadas por comas (p. ej.
`micomunidad,public`): en cada switch se prueban en orden hasta que una responde. Si
un switch usa otra distinta, ponla en su casilla de la tabla de switches.

### SNMPv3 (usuario y contraseña)

Para los switches que piden usuario y contraseña:

- **Usuarios SNMPv3 por defecto**: uno por línea, `usuario:contraseña` (solo
  autenticación) o `usuario:contraseña:clave de cifrado` (autenticación y cifrado).
  Se prueban después de las comunidades, en orden, en los switches sin acceso propio.
- **Por switch**: en la tabla, pon la versión en `3` y escribe su usuario y
  contraseñas. Si dejas el usuario vacío se usan los usuarios por defecto.

Los protocolos (SHA, MD5 o SHA-256 para la contraseña; AES o DES para el cifrado)
se detectan solos y se recuerdan para el siguiente escaneo. net-snmp exige
contraseñas de al menos 8 caracteres. Las contraseñas no se vuelven a mostrar en la
web: deja la casilla vacía para conservarlas.

**MikroTik (RouterOS):**

```
/snmp set enabled=yes
/snmp community set [find default=yes] name=homelab addresses=<IP-del-LXC>/32 read-access=yes write-access=no
/ip neighbor discovery-settings set discover-interface-list=all protocol=lldp,mndp,cdp
```

**Netgear, Cudy, Mokerlink:** en la interfaz web, apartado *SNMP* → activar v2c,
comunidad de solo lectura. LLDP suele estar en *LLDP* o *Discovery*.
Las gamas "Plus" / "Easy Smart" a veces no tienen SNMP: mira el apartado siguiente.

## Switches sin SNMP

**Tenda TEG2208D y TEG2210P, Cudy HS108ES1, GS1024E y GS108ES2 (web):** en la tabla de switches pon el
método en **Web Tenda** o en el **Web Cudy** de tu modelo y escribe el usuario y la contraseña de su web. En cada pasada la app
entra, lee la tabla MAC y cierra la sesión; no cambia nada en el switch. Si el switch
rechaza la contraseña no se vuelve a intentar hasta que la guardes de nuevo, para no
bloquear el acceso. Una actualización de firmware puede romper esta lectura. La
contraseña viaja por HTTP sin cifrar, igual que cuando entras con el navegador.

**Netgear GS308EP y otros sin tabla MAC:** márcalos como switch con el método
**Sin tabla MAC**. Los equipos
que compartan su puerto en el switch o router de arriba se cuelgan de él, sin número de
puerto. Si en ese puerto hay dos switches sin tabla no se puede saber cuál es, y los
equipos se quedan donde estaban: colócalos a mano.

Después, en **Descubrimiento → Switches y router**, marca tus switches (por IP, MAC o
nombre) si no se detectan solos. Los equipos UniFi se marcan automáticamente. Con el lápiz
les pones un alias (el mismo que se ve en el mapa y en Equipos), y la tabla se ordena por
nombre, IP o MAC.
