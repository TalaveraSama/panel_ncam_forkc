#!/usr/bin/env bash
# ============================================================================
# install-ncam.sh — Instala NCam (webif) junto al panel en la VPS
# Uso:   sudo bash scripts/install-ncam.sh
# Idempotente: se puede repetir sin romper nada (no pisa configs existentes).
# Al terminar el panel (127.0.0.1:8080) conecta con NCam (127.0.0.1:8888)
# sin tocar panel.json si usas los valores por defecto.
# ============================================================================
set -euo pipefail

NCAM_SRC_DIR="${NCAM_SRC_DIR:-/opt/NCam}"
NCAM_CFG_DIR="${NCAM_CFG_DIR:-/opt/ncam-config}"
NCAM_PORT="${NCAM_PORT:-8888}"
NCAM_USER="${NCAM_USER:-admin}"
NCAM_PASS="${NCAM_PASS:-admin}"
# Origen por defecto: NCam-NG (rediseño propio compilado en Actions) — el
# upstream fairbird/NCam queda como alternativa:
#   NCAM_REPO=https://github.com/fairbird/NCam.git NCAM_REF=master sudo -E bash scripts/install-ncam.sh
NCAM_REPO="${NCAM_REPO:-https://github.com/TalaveraSama/Ncam_Fork.git}"
NCAM_REF="${NCAM_REF:-v2.6.0}"   # tag o rama; vacío = rama por defecto del repo

SUDO=""
[ "$(id -u)" -ne 0 ] && SUDO="sudo"

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

# ---------------------------------------------------------------- dependencias
step "[1/6] Dependencias (gcc, make, libssl, git)"
MISSING=()
command -v gcc  >/dev/null 2>&1 || MISSING+=("build-essential")
command -v make >/dev/null 2>&1 || MISSING+=("build-essential")
command -v git  >/dev/null 2>&1 || MISSING+=("git")
# OpenSSL: hace falta el paquete de headers solo si no están ya instalados
# (sin ellos NCam compila igual, desactivando WITH_SSL — el webif digest
#  por HTTP sigue funcionando)
if [ ! -f /usr/include/openssl/ssl.h ] && [ ! -f /usr/local/include/openssl/ssl.h ]; then
  MISSING+=("libssl-dev")
fi
if [ "${#MISSING[@]}" -gt 0 ]; then
  if command -v apt-get >/dev/null 2>&1; then
    echo "   instalando: $(printf '%s ' "${MISSING[@]}" | sort -u)"
    $SUDO apt-get update -y || echo "   ⚠️  apt update falló — seguimos con índices locales"
    uniq_missing=($(printf '%s\n' "${MISSING[@]}" | sort -u))
    $SUDO apt-get install -y "${uniq_missing[@]}" \
      || echo "   ⚠️  apt no pudo instalar todo — si el make falla, instala: ${uniq_missing[*]}"
  else
    echo "⚠️  Instala a mano: ${MISSING[*]} (gestor de paquetes no detectado)"
  fi
else
  echo "   todo presente ✓"
fi

# ------------------------------------------------------------ código fuente
step "[2/6] Código fuente en $NCAM_SRC_DIR ($NCAM_REPO @ ${NCAM_REF:-rama por defecto})"
norm_remote() { printf '%s' "$1" | sed -E 's#^(https?://|git@)##; s#\.git$##; s#/$##; s#^github\.com:##'; }
if [ -d "$NCAM_SRC_DIR/.git" ]; then
  CURRENT_REMOTE="$(git -C "$NCAM_SRC_DIR" remote get-url origin 2>/dev/null || echo "")"
  if [ "$(norm_remote "$CURRENT_REMOTE")" = "$(norm_remote "$NCAM_REPO")" ]; then
    echo "   ya existe — actualizando"
    if [ -n "$NCAM_REF" ]; then
      $SUDO git -C "$NCAM_SRC_DIR" fetch --tags -q origin
      $SUDO git -C "$NCAM_SRC_DIR" checkout -q "$NCAM_REF"
      echo "   en $NCAM_REF ✓"
    else
      $SUDO git -C "$NCAM_SRC_DIR" pull --ff-only || echo "   (pull omitido)"
    fi
  else
    OLD="$NCAM_SRC_DIR.old-$(date +%Y%m%d%H%M%S)"
    echo "   el clon existente es de otro origen ($CURRENT_REMOTE)"
    echo "   — apartándolo a $OLD"
    $SUDO mv "$NCAM_SRC_DIR" "$OLD"
    $SUDO git clone ${NCAM_REF:+--branch "$NCAM_REF" --depth 1} "$NCAM_REPO" "$NCAM_SRC_DIR"
  fi
else
  $SUDO git clone ${NCAM_REF:+--branch "$NCAM_REF" --depth 1} "$NCAM_REPO" "$NCAM_SRC_DIR"
fi

# ------------------------------------------------------------------ compilar
step "[3/6] Compilar (config por defecto: WEBIF, EMU, NEWCAMD, CCCAM…)"
# El binario en ejecución no puede sobrescribirse (ETXTBSY): paramos ncam
# antes de make; el paso 5 lo vuelve a arrancar con systemd (o nohup).
$SUDO systemctl stop ncam 2>/dev/null \
  || $SUDO pkill -f "ncam -c $NCAM_CFG_DIR" 2>/dev/null \
  || true
echo "   ncam detenido para recompilar (si estaba corriendo)"
cd "$NCAM_SRC_DIR"
if ! ls Distribution/ncam-* >/dev/null 2>&1; then
  $SUDO ./config.sh --restore
fi
$SUDO make -j"$(nproc)"

# --------------------------------------------------------- binario y config
step "[4/6] Binario + configuración webif"
BIN="$(ls "$NCAM_SRC_DIR"/Distribution/ncam-* 2>/dev/null | grep -v debug | head -1)"
if [ -z "$BIN" ]; then
  echo "❌ No se encontró el binario en Distribution/" >&2
  exit 1
fi
$SUDO ln -sf "$BIN" /usr/local/bin/ncam
echo "   /usr/local/bin/ncam -> $BIN"

$SUDO mkdir -p "$NCAM_CFG_DIR"
if [ ! -f "$NCAM_CFG_DIR/ncam.conf" ]; then
  $SUDO tee "$NCAM_CFG_DIR/ncam.conf" > /dev/null <<CFGEOF
[global]
loghistorylines = 1000
logfile = $NCAM_CFG_DIR/ncam.log

[webif]
httpport = $NCAM_PORT
httpuser = $NCAM_USER
httppwd = $NCAM_PASS
httprefresh = 0
httpallowed = 0.0.0.0-255.255.255.255
CFGEOF
  echo "   ncam.conf creado (webif :$NCAM_PORT, usuario $NCAM_USER)"
else
  echo "   ncam.conf ya existe — no se toca"
fi

# ------------------------------------------------------------------- servicio
step "[5/6] Servicio systemd"
$SUDO tee /etc/systemd/system/ncam.service > /dev/null <<SVCEOF
[Unit]
Description=NCam softcam
After=network.target

[Service]
Type=simple
ExecStart=/usr/local/bin/ncam -c $NCAM_CFG_DIR
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
SVCEOF

if $SUDO systemctl daemon-reload 2>/dev/null && $SUDO systemctl enable ncam >/dev/null 2>&1; then
  $SUDO systemctl restart ncam
  echo "   systemd: ncam habilitado y arrancado ✓"
else
  echo "   systemd no disponible — arrancando en segundo plano (nohup)"
  $SUDO pkill -f "ncam -c $NCAM_CFG_DIR" 2>/dev/null || true
  sleep 1
  $SUDO nohup /usr/local/bin/ncam -c "$NCAM_CFG_DIR" >/dev/null 2>&1 &
  echo "   ⚠️  Recuerda crear el servicio systemd (README §8.10) tras reiniciar"
fi

# --------------------------------------------------------------- verificación
step "[6/6] Verificación"
sleep 1
if RESP=$(curl -fsS --digest -u "$NCAM_USER:$NCAM_PASS" \
    "http://127.0.0.1:$NCAM_PORT/ncamapi.json?part=status" 2>/dev/null); then
  printf '   %s\n' "$(printf '%s' "$RESP" | head -c 160)"
  echo ""
  echo "✅ NCam respondiendo en http://127.0.0.1:$NCAM_PORT ($NCAM_USER/$NCAM_PASS)"
  echo "   Siguiente: sudo systemctl restart ncam-panel"
  echo "   Comprobar: curl http://127.0.0.1:8080/api/v1/health"
else
  echo "⚠️  NCam no responde todavía. Mira los errores:"
  echo "   journalctl -u ncam -n 50     (o)     tail -50 $NCAM_CFG_DIR/ncam.log"
  exit 1
fi
