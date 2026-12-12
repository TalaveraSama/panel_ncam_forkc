# NCam Panel — panel web moderno multi-CAID

Panel web nuevo para [NCam](https://github.com/fairbird/NCam) construido desde cero sobre
un **modelo de código propio** (arquitectura hexagonal), con visión **multi-CAID en un
solo puerto**: la API y la interfaz viven en un único puerto, y el panel agrega todos los
CAIDs de la instancia NCam en una sola vista unificada.

```
python run.py          # panel en http://localhost:8080  (API + UI, un solo puerto)
```

---

## 1. Características

| Vista | Qué muestra |
|---|---|
| **Panel** | KPIs en vivo (ECM/min, CW ok/nok/timeout, caché, lectores, usuarios, EMM), clientes activos con su CAID y canal actual, ficha del servidor |
| **Multi-CAID** ⭐ | Índice agregado por CAID: canales **en aire ahora**, lectores que la sirven, claves/entitlements, ECM acumulados (ok/total/media) y **puertos** que la publican |
| **Puertos** | Tabla real de `ncam.conf` parseda: qué CAID(s) sirve cada puerto, con badge **MULTI-CAID** cuando un mismo puerto newcamd sirve varios CAIDs |
| **Lectores** | Estado, protocolo, CAIDs (config ∪ stats ∪ filas ECM), ECM ok/nok/timeout, peso LB; fila expandible con detalle ECM por canal y contadores EMM |
| **Usuarios** | Estado, protocolo, origen y contadores CW + **añadir/editar/borrar/activar líneas** en NCam |
| **Resellers** ⭐ | Gestión de resellers (cuentas NCam agrupadas) + **tarjeta de conexión presentable**: host, puerto multi-CAID, protocolo, CAIDs, grupo y credenciales, con botones de copiar (texto listo para WhatsApp) |
| **Registro** | Log en vivo de NCam (poll incremental por `lastid`), filtro, pausa, colores por severidad |
| **Servidores** | Salud de todas las instancias configuradas + servidor demo de respaldo; conmutación en un clic |

Además:

- **Modo demo** (`demo`): backend con datos multi-CAID de ejemplo, siempre disponible con
  id `demo` como respaldo si el NCam real no responde.
- **Multi-servidor**: varios NCam en `panel.json`, un único puerto para todos.
- **Digest auth** implementado a mano (compatible con `check_auth()` de NCam).

---

## 2. Arquitectura — modelo de código propuesto

Arquitectura **hexagonal (puertos y adaptadores)** en Python 3.11 + FastAPI en el backend
y una **SPA sin build** (JS/CSS vanilla) en el frontend. Sin frameworks pesados, sin
pasos de compilación, despliegue = `python run.py`.

```
panel_ncam_forkc/
├── run.py                  # arranque: uvicorn en UN puerto
├── panel.json              # servidores NCam, puerto, modo demo
├── app/
│   ├── main.py             # fábrica FastAPI: /api/v1/* + SPA, Registry de backends
│   ├── config.py           # PanelConfig (panel.json + env PANEL_PORT/PANEL_DEMO)
│   ├── domain/             # ← núcleo puro, sin I/O, testeable sin red
│   │   ├── caid.py         #    diccionario CAID→nombre (extraído del código NCam)
│   │   ├── models.py       #    modelos pydantic tolerantes
│   │   ├── configparse.py  #    parsers de ncam.conf (puertos), ncam.server, ncam.user
│   │   └── reseller.py     #    modelo + almacén JSON de resellers (resellers.json)
│   ├── ports/
│   │   └── ncam_backend.py # Protocol NcamBackend + BackendError (la interfaz)
│   ├── adapters/           # ← implementaciones del puerto
│   │   ├── digest.py       #    Digest MD5 (httpx.Auth) exacto de NCam
│   │   ├── ncam_client.py  #    cliente real: JSON/XML/CDATA/base64 de NCam
│   │   └── mock_backend.py #    backend demo multi-CAID
│   ├── services/
│   │   ├── cache.py        #    caché TTL con lock por clave
│   │   ├── aggregator.py   #    ⭐ índice multi-CAID (canales+lectores+ECM+puertos)
│   │   └── reseller_service.py  # enriquecimiento + tarjeta de conexión
│   └── api/
│       └── routes.py       #    endpoints REST /api/v1/*
├── static/                 # SPA: index.html + styles.css + app.js (sin build)
└── tests/                  # 30 tests: dominio, digest, agregador, API
```

**Flujo de datos:**

```
NCam (Digest+JSON/XML) ──► adapters/ncam_client ──► normaliza a modelos de dominio
                                                        │
SPA (fetch) ◄── api/routes ◄── services/aggregator ◄─────┘  (caché TTL compartida)
```

Principios del modelo:

1. **El dominio no importa FastAPI ni httpx** — parsers y diccionario CAID son funciones
   puras; se testean sin red.
2. **Un solo puerto `NcamBackend`** — el panel solo conoce ese Protocol; el cliente real,
   el mock y cualquier futuro backend (doble de tests, otro server) son intercambiables.
3. **Normalización en el adaptador** — las particularidades sucias de la API de NCam
   (hex sin `0x`, campos JSON-encoded, XML embebido en URLs `.json`, base64 en el log)
   viven solo en `ncam_client.py`.
4. **Agregación en servicios** — el índice multi-CAID combina 5 fuentes con caché TTL y
   sin duplicar peticiones (locks por clave).
5. **SPA sin build** — cero dependencias de Node, el backend sirve los estáticos.

---

## 3. Multi-CAID en un solo puerto

Se cubren los dos sentidos de la frase:

**(a) El propio panel es multi-CAID en un solo puerto.** Todo el contenido (estado,
lectores, usuarios, log, índice multi-CAID y N instancias NCam configuradas) se sirve
desde `http://<host>:8080` — un único puerto para API + interfaz.

**(b) El panel muestra y parsea la nativa de NCam.** NCam soporta servir varios CAIDs
desde un mismo puerto newcamd con la sintaxis de `ncam.conf`:

```ini
[newcamd]
#                     ┌─ CAID 0500   ┌─ CAID 1810   ┌─ CAID 0604
port = 15000@0500:000000,1810:000000,0604:000001 ; 15001@0100:000000
```

Cada token con `:` después del `@` crea un **filtro CAID nuevo** en el mismo puerto
(esto es exactamente lo que hace `chk_port_tab()` de `ncam-conf-chk.c`: `nfilts++` por
token con dos puntos). El parser del panel (`app/domain/configparse.py`) replica esa
semántica y la vista **Puertos** lo resalta con el badge `MULTI-CAID`.

Por qué funciona en NCam: el proceso ECM (`newcamd_process_ecm`) toma la CAID de la
cabecera del propio ECM y la despacha a los lectores correspondientes; los filtros del
puerto se usan sobre todo para EMM/login. Es decir, **un puerto newcamd puede atender
ECMs de varios CAIDs simultáneamente** — el panel lo hace visible en la vista Multi-CAID
asociando cada CAID a los puertos que la publican (badge ⚡ cuando el puerto está
compartido).

---

## 4. API (`/api/v1`)

| Endpoint | Descripción |
|---|---|
| `GET /health` | Salud del panel y de todos los servidores |
| `GET /servers` | Lista de servidores configurados |
| `GET /status?server=` | Estado NCam: versión, uptime, totals, sysinfo, clientes activos |
| `GET /caids?server=` | ⭐ Índice multi-CAID agregado |
| `GET /ports?server=` | Tabla de puertos con filtros CAID por puerto |
| `GET /readers?server=` | Lectores + configuración + estadísticas ECM/EMM (bundle) |
| `GET /users?server=` | Usuarios con contadores CW |
| `POST /users` · `PUT/DELETE /users/{name}` · `POST /users/{name}/enabled` | **Gestión de líneas**: crear/editar/borrar/activar cuentas en NCam (`userconfig`/`userstats`) |
| `GET /entitlements?server=&label=` | Entitlements de un lector |
| `GET /log?server=&lastid=` | Líneas de log nuevas desde `lastid` (incremental) |
| `GET /resellers?server=` | Resellers con líneas en vivo, stats CW y **tarjeta de conexión** |
| `POST /resellers` · `PUT/DELETE /resellers/{id}` | CRUD de resellers (almacén `resellers.json`) |
| `GET /resellers/{id}/card?server=` | Solo la tarjeta de conexión presentable |
| `POST /auth/login` · `POST /auth/logout` · `GET /auth/me` | Sesión del panel: login admin/reseller, cierre e info de rol (cookie firmada) |

Todos aceptan `?server=<id>`; por defecto el primero de `panel.json`. Errores de NCam →
HTTP 502 con detalle; servidor inexistente → 404. Docs interactivas en `/docs`.

---

## 5. Configuración

`panel.json` (con datos de **presentación** por servidor para las tarjetas de reseller):

```json
{
  "port": 8080,
  "poll_seconds": 5,
  "demo": false,
  "auth": { "admin_user": "admin", "admin_password": "mi-clave", "session_hours": 72 },
  "servers": [
    { "id": "local", "name": "NCam local", "base_url": "http://127.0.0.1:8888",
      "username": "admin", "password": "admin",
      "presentation": {
        "public_host": "lineas.ejemplo.net",
        "brand": "MiTV Líneas",
        "note": "Activación inmediata · soporte 24/7 por WhatsApp",
        "default_protocol": "newcamd"
      } }
  ]
}
```

`presentation` alimenta las tarjetas de conexión de los resellers: `public_host`
(host/IP pública; si se omite, el host de `base_url`), `brand` (encabezado),
`note` (pie) y `default_protocol`.

`resellers.json` (almacén propio del panel, override con `PANEL_RESELLERS`):

```json
{
  "resellers": [
    { "id": "rdemo1", "name": "Distribuidor Norte", "usernames": ["demo1"],
      "password": "norte2026", "protocol": "newcamd", "port": 15000,
      "caids": [], "status": "activo", "quota_lines": 20,
      "note": "Pago mensual", "created": "2026-12-12" }
  ]
}
```

`auth` (opcional): **sin `admin_password` el panel queda abierto**. Si lo defines,
todo exige login: `admin_user` entra con acceso completo; un reseller entra con sus
campos `login_username` / `login_password` (dentro de su entrada en `resellers.json`,
vacíos = sin acceso) y **solo ve sus resellers** — el resto de la API le devuelve
403. `admin_password` admite texto claro o `sha256:<hex>` (recomendado); la sesión
es una cookie firmada que caduca en `session_hours`.

- `usernames`: cuentas NCam (`[user]` de `ncam.user`) que agrupa el reseller.
- `login_username` / `login_password`: acceso de ese reseller al panel (ver `auth`).
- `caids`: restringen las CAIDs de su tarjeta (vacío = todas las servidas).
- `port`: puerto asignado (vacío = primero del protocolo en `ncam.conf`).
- `quota_lines`: cuota de líneas simultáneas (vacío = sin límite).
- El enriquecimiento en vivo une `userstats` con las cuentas del reseller por
  `usermd5 = id_ + md5(username)` (NCam no publica el nombre en ese endpoint).

Variables de entorno: `PANEL_CONFIG` (ruta del json), `PANEL_PORT`, `PANEL_DEMO=1`
(solo backend demo), `PANEL_RESELLERS` (ruta del almacén de resellers),
`PANEL_ADMIN_USER` / `PANEL_ADMIN_PASSWORD` (login del panel, override de `auth`).

---

## 6. Arranque y tests

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python run.py            # o: .venv/bin/python run.py -p 9000
.venv/bin/python -m pytest tests/  # 56 tests
```

---

## 7. Notas del análisis de código NCam (base del panel)

Todo el diseño sale de leer `fairbird/NCam` (verificado contra `git6e955fc`):

- **API**: `/ncamapi.json?part=…` con `apicall=2` (JSON), pero **`readerstats`,
  `files`, `failban` y `ecmhistory` devuelven XML incluso en URLs `.json`** — el
  adaptador los pide por `/ncamapi.xml` y parsea `ElementTree`.
- **`part=files`** devuelve `<file><![CDATA[…]]></file>` con el contenido crudo de
  `ncam.conf`/`ncam.server` — es la vía para leer la config sin acceso al disco
  (de ahí salen los puertos y los `[reader]`).
- **`part=entitlement`** devuelve JSON **vacío para claves del emulador** (la rama
  `item->isKey` en `send_ncam_entitlement()` escribe solo HTML y hace `continue`);
  por eso el índice multi-CAID combina entitlements **y** `caid` de `ncam.server`.
- **`logpoll.html`** exige Digest y devuelve cada línea en **base64**
  (`{ncam:{lines:[{id,usr,line}]}}`); se decodifica en el adaptador.
- **`userstats`** en JSON no publica el nombre (solo `usermd5 = id_ + md5(usr)`),
  así que la vista Usuarios usa **`ncamapi.xml?part=userstats`**, que sí trae el
  atributo `name` en claro — necesario también para crear/borrar líneas.
- **Digest**: `A1=MD5(user:Forbidden:pass)`, `A3=MD5(A1:nonce:nc:cnonce:auth:A2)`,
  `uri` = path+query exactos (`module-webif-lib.c:471-500`) — implementado en
  `app/adapters/digest.py` y testeado contra el reto literal del webif.
- **Diccionario CAID** (`app/domain/caid.py`): extraído de `module-emulator.c`
  (`emu_add_entitlement`), los `.caids` de cada `reader-*.c` y los comentarios de
  `cardlist.c` (p. ej. familia `0x17` = Betacrypt).

### Limitaciones conocidas / roadmap

- `userstats` no trae nombres (limitación de NCam, no del panel).
- Las claves del emulador no aparecen en el contador "Claves" del índice multi-CAID
  (mismo motivo); los CAIDs sí se detectan vía config/stats.
- `serverconfig` de la API NCam está sin implementar en NCam ("not yet avail"), por
  ahora el panel es de **solo lectura** (más un visor de config que un editor).

---

## 8. Instalación en un VPS

**Release completa (NCam + panel en un comando)** — desde la release
[`v1.0.0`](https://github.com/TalaveraSama/panel_ncam_forkc/releases):

```bash
curl -L https://raw.githubusercontent.com/TalaveraSama/panel_ncam_forkc/v1.0.0/install.sh | sudo bash
```

Instala NCam-NG (`v2.6.0`) y el panel como servicio, y verifica ambos. El
instalador descarga el código de la release (asset `ncam-panel-1.0.0.tar.gz`
si está, si no el archivador del tag `v1.0.0`). Alternativa: un clon de git
con los pasos de abajo.


Guía para Ubuntu/Debian (adaptable a cualquier Linux con Python ≥ 3.10).
El panel es solo Python — no necesita Node ni build.

### 8.1 Requisitos

```bash
sudo apt update && sudo apt install -y python3 python3-venv git
python3 --version   # >= 3.10 (ideal 3.11+)
```

NCam debe estar corriendo con el webif activo (`[webif] httpport`, `httpuser`,
`httppwd`). Si NCam está en **otra máquina**, también necesitas su IP.

### 8.2 Clonar e instalar

```bash
# clona como TU usuario de SSH (no con sudo) para no tener problemas
# de permisos con resellers.json más adelante
sudo mkdir -p /opt/panel_ncam_forkc
sudo chown $USER /opt/panel_ncam_forkc
cd /opt/panel_ncam_forkc
#  -b es importante: la rama con el código es arena/5cc1a495-panel-ncam-forkc
#  (main solo contiene el README inicial). El punto final "." clona en el
#  directorio actual, SIN crear una subcarpeta.
git clone -b arena/5cc1a495-panel-ncam-forkc \
  https://github.com/TalaveraSama/panel_ncam_forkc.git .

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# debe mostrar: app/ static/ tests/ run.py panel.json requirements.txt ...
ls
```

### 8.3 Configurar `panel.json`

```bash
nano panel.json
```

```json
{
  "port": 8080,
  "servers": [
    {
      "id": "local",
      "name": "Mi NCam",
      "base_url": "http://127.0.0.1:8888",
      "username": "admin",
      "password": "admin",
      "presentation": {
        "public_host": "lineas.tudominio.com",
        "brand": "Mis Líneas",
        "note": "Soporte 24/7 por WhatsApp",
        "default_protocol": "newcamd"
      }
    }
  ]
}
```

- `base_url`: URL del webif de NCam. Si NCam corre en la misma VPS:
  `http://127.0.0.1:<httpport>`; si está en otra máquina: `http://IP:8888`.
- `username`/`password`: las credenciales del webif de NCam (`httpuser`/`httppwd`).
- `presentation`: lo que verán las tarjetas de conexión de tus resellers.

**Importante (NCam):** el webif de NCam valida la IP de origen — si al conectar
el panel ves `403 unauthorized access ... invalid ip or dyndns`, añade en
`ncam.conf`:

```ini
[webif]
httpallowed = 0.0.0.0-255.255.255.255
```

(o una lista de IPs que incluya la del panel). Reinicia NCam.

### 8.4 Probar en consola

```bash
.venv/bin/python run.py
# Panel en http://TU_VPS:8080  (API + interfaz, un solo puerto)
curl -s http://127.0.0.1:8080/api/v1/health
```

### 8.5 Servicio systemd (arranque automático)

**Atajo (recomendado):** el repo incluye el instalador del servicio — crea el
venv, instala dependencias, escribe la unidad `ncam-panel`, la arranca y
verifica el health:

```bash
cd /opt/panel_ncam_forkc
git pull origin arena/5cc1a495-panel-ncam-forkc
sudo bash scripts/install-panel.sh
curl -s http://127.0.0.1:8080/api/v1/health   # → "panel":{"ok":true, ...}
```

Si prefieres crear la unidad a mano:

```bash
# USUARIO = el usuario con el que te conectas por SSH (mira: whoami)
# (si todo lo haces como root, $USER=root y funciona igual)
sudo tee /etc/systemd/system/ncam-panel.service > /dev/null << UNIT
[Unit]
Description=NCam Panel multi-CAID
After=network.target

[Service]
Type=simple
User=$USER
WorkingDirectory=/opt/panel_ncam_forkc
ExecStart=/opt/panel_ncam_forkc/.venv/bin/python run.py -p 8080
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable --now ncam-panel
systemctl status ncam-panel     # debe decir "active (running)"
journalctl -u ncam-panel -f     # logs en vivo
```

### 8.6 HTTPS con nginx + certbot (recomendado)

```bash
sudo apt install -y nginx certbot python3-certbot-nginx
sudo tee /etc/nginx/sites-available/ncam-panel << 'NGINX'
server {
    listen 80;
    server_name panel.tudominio.com;
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
NGINX
sudo ln -s /etc/nginx/sites-available/ncam-panel /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d panel.tudominio.com
```

Así el puerto 8080 queda solo en `127.0.0.1` y el público entra por
HTTPS 443.

### 8.7 Firewall

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
# NO expongas el puerto del webif de NCam (8888) ni el 8080 directamente
# si usas nginx; el panel habla con NCam por localhost/red interna.
```

### 8.8 Actualizar

```bash
cd /opt/panel_ncam_forkc
git pull
.venv/bin/pip install -r requirements.txt
sudo systemctl restart ncam-panel
```

### 8.9 Notas de seguridad

- `resellers.json` contiene contraseñas de líneas → `chmod 600 resellers.json`
  y no lo subas a git con datos reales.
- La autenticación del panel hacia NCam es HTTP Digest (challenge-response,
  no viaja la contraseña en claro), pero usa HTTPS igualmente delante.
- `panel.json` lleva credenciales del panel, del webif y del login (`auth`):
  mismos permisos (`chmod 600`). Define `auth.admin_password` (o
  `PANEL_ADMIN_PASSWORD`) en cualquier VPS pública: sin ella el panel no pide login.
- Si guardas `admin_password` en claro, preferible `sha256:<hex>`; cambiarla
  invalida todas las sesiones abiertas.

### 8.10 ¿NCam no está instalado en la VPS? (compilarlo)

**Atajo (recomendado):** el repo incluye un instalador idempotente que hace
todo lo de esta sección — dependencias, clone, build, config webif, servicio
systemd y verificación:

```bash
cd /opt/panel_ncam_forkc
git pull origin arena/5cc1a495-panel-ncam-forkc
sudo bash scripts/install-ncam.sh
sudo systemctl restart ncam-panel
curl -s http://127.0.0.1:8080/api/v1/health   # servers.local.ok → true
```

Los valores por defecto (`127.0.0.1:8888`, `admin`/`admin`) coinciden con
`panel.json`, así que no hay que tocar nada más. Variables opcionales:
`NCAM_PORT`, `NCAM_USER`, `NCAM_PASS`, `NCAM_CFG_DIR`.

Por defecto el instalador compila **NCam-NG desde tu propio repo**
(`TalaveraSama/Ncam_Fork` @ tag `v2.6.0`, el que publica los `.deb` en
Actions). Para usar el upstream o otra referencia:

```bash
# upstream fairbird:
NCAM_REPO=https://github.com/fairbird/NCam.git NCAM_REF=master \
  sudo -E bash scripts/install-ncam.sh
# otra rama/tag de tu repo:
NCAM_REF=arena/01a10b7f-ncam-fork sudo -E bash scripts/install-ncam.sh
```

Si prefieres hacerlo paso a paso, o al probar `curl http://127.0.0.1:8888/...`
sale *Connection refused* y `ps aux | grep ncam` está vacío, NCam no corre en
esa máquina. Tres formas:

**(A) Si tu NCam corre en OTRA máquina** — solo apunta el panel ahí:

```bash
nano /opt/panel_ncam_forkc/panel.json
#   "base_url": "http://IP_DE_LA_MAQUINA_NCAM:8888"
#   username/password = httpuser/httppwd de ESA máquina
sudo systemctl restart ncam-panel
```

Y en la máquina de NCam, `ncam.conf` debe permitir la IP de tu VPS:

```ini
[webif]
httpallowed = 0.0.0.0-255.255.255.255
```

**(B) Los `.deb` oficiales de NCam-NG** (lo más rápido — sin compilar;
compilados en Actions y verificados con `SHA256SUMS`):

```bash
curl -fsSL -o install-deb.sh \
  https://github.com/TalaveraSama/Ncam_Fork/releases/latest/download/install-deb.sh
sudo sh install-deb.sh
```

Ajustes importantes si usas este camino junto a `panel_ncam_forkc`:

* El ejemplo de configuración de NCam-NG usa `httpport = 8181` y
  `httpuser = root` — cambia a `8888`/`admin` en `/etc/ncam/ncam.conf`
  (o ajusta `base_url`/`username`/`password` en `panel.json`) y
  `sudo systemctl restart ncam`.
* **No instales también `ncam-ng-panel` (NCPanel)** si vas a usar este
  panel: ambos usan el servicio `ncam-panel` y el puerto `8080`.
  (NCPanel es una alternativa con super admin/reseller/facturación; este
  repo es el panel de estado/multi-CAID/resellers con tarjetas.)

**(C) Compilar a mano** (desarrollo o para tocar el código):

```bash
sudo apt update
sudo apt install -y build-essential libssl-dev git

cd /opt
git clone --branch v2.6.0 --depth 1 https://github.com/TalaveraSama/Ncam_Fork.git NCam
# (alternativa upstream: git clone https://github.com/fairbird/NCam.git NCam)
cd NCam
./config.sh --restore      # config por defecto: WEBIF, EMU, NEWCAMD, CCCAM…
make -j$(nproc)            # binario en Distribution/

BIN=$(ls Distribution/ncam-* | grep -v debug | head -1)
sudo ln -sf "$PWD/$BIN" /usr/local/bin/ncam
```

Config mínima solo con webif (el panel ya conecta aunque no haya lectores):

```bash
sudo mkdir -p /opt/ncam-config
sudo tee /opt/ncam-config/ncam.conf > /dev/null << 'NCEOF'
[global]
logfile = /opt/ncam-config/ncam.log

[webif]
httpport = 8888
httpuser = admin
httppwd = admin
httpallowed = 0.0.0.0-255.255.255.255
NCEOF
```

> Si usas otras credenciales, ajusta también `username`/`password` en
> `panel.json` (deben coincidir con `httpuser`/`httppwd`).

Servicio + verificación:

```bash
sudo tee /etc/systemd/system/ncam.service > /dev/null << 'NCUNIT'
[Unit]
Description=NCam softcam
After=network.target

[Service]
Type=simple
ExecStart=/usr/local/bin/ncam -c /opt/ncam-config
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
NCUNIT
sudo systemctl daemon-reload
sudo systemctl enable --now ncam

# debe devolver JSON:
curl --digest -u admin:admin "http://127.0.0.1:8888/ncamapi.json?part=status" | head -c 200

# y el panel pasa a verde:
sudo systemctl restart ncam-panel
```

Después ya metes tus lectores/usuarios reales en `/opt/ncam-config/`
(`ncam.server`, `ncam.user`, `SoftCam.Key`…) y el panel los refleja solo.
