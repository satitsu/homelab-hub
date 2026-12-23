# Descubrimiento de la LAN

Homelab Hub combina varias fuentes en cada pasada (cada 10 minutos por defecto, o con
**Descubrimiento → Ejecutar ahora**). Todo se configura en la página **Descubrimiento**.

| Fuente | Qué aporta | Prioridad para nombres |
|---|---|---|
| Alias manual | El nombre que tú le pongas | 1 (siempre gana) |
| Technitium (DHCP) | MAC, IPv4, hostname | 2 |
| UniFi | Clientes, IPv6, puerto/AP por el que se conectan, equipos UniFi | 3 |
| SNMP / LLDP | Qué MAC está en qué puerto de cada switch, y qué switch cuelga de cuál | — |
| Web del switch | Qué MAC está en qué puerto, en switches sin SNMP | — |
| ARP / NDP | Todo lo que responde en la red, IPv4 e IPv6 | — |
| DNS inverso | Nombres para lo que nadie más nombra | 4 |

Para la topología (de quién cuelga cada equipo) gana la fuente más concreta:
manual > LLDP > SNMP o web del switch > UniFi > deducido. Si colocas un equipo a mano, el descubrimiento ya no lo mueve.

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
