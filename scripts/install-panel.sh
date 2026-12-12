#!/usr/bin/env bash
# ============================================================================
# install-panel.sh — Instala y arranca el panel (panel_ncam_forkc) como
# servicio systemd, junto a NCam.
# Uso:   sudo bash scripts/install-panel.sh
# Idempotente: se puede repetir sin romper nada (venv, deps y unidad).
# ============================================================================
set -euo pipefail

PANEL_DIR="${PANEL_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
PANEL_PORT="${PANEL_PORT:-8080}"
SUDO=""
[ "$(id -u)" -ne 0 ] && SUDO="sudo"

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

# ------------------------------------------------------------------ requisitos
step "[1/6] Requisitos"
if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
  echo "❌ hace falta python3 >= 3.10 (sudo apt install -y python3 python3-venv)" >&2
  exit 1
fi
if [ ! -f "$PANEL_DIR/run.py" ] || [ ! -f "$PANEL_DIR/requirements.txt" ]; then
  echo "❌ $PANEL_DIR no parece un clon del panel (falta run.py/requirements.txt)" >&2
  exit 1
fi
echo "   python $(python3 -c 'import platform; print(platform.python_version())') ✓"
echo "   repo $PANEL_DIR ✓"

# --------------------------------------------------------------- entorno virtual
step "[2/6] Entorno virtual"
if [ ! -x "$PANEL_DIR/.venv/bin/python" ]; then
  python3 -m venv "$PANEL_DIR/.venv"
  echo "   .venv creado ✓"
else
  echo "   .venv ya existe ✓"
fi

# ----------------------------------------------------------------- dependencias
step "[3/6] Dependencias (requirements.txt)"
"$PANEL_DIR/.venv/bin/pip" install -q -r "$PANEL_DIR/requirements.txt"
echo "   instaladas ✓"

# ----------------------------------------------------------------- configuración
step "[4/6] Configuración"
if [ -f "$PANEL_DIR/panel.json" ]; then
  BASE="$(grep -o '"base_url"[[:space:]]*:[[:space:]]*"[^"]*"' "$PANEL_DIR/panel.json" | head -1 | sed 's/.*: *"//; s/"$//')"
  echo "   panel.json ✓  base_url=$BASE"
  echo "   (debe apuntar al webif de NCam — si NCam está en esta VPS: http://127.0.0.1:8888)"
else
  echo "   ⚠️  falta panel.json — copia el ejemplo del README (§5) y vuelve a lanzar"
fi

# ---------------------------------------------------------------------- servicio
step "[5/6] Servicio systemd ncam-panel"
$SUDO tee /etc/systemd/system/ncam-panel.service > /dev/null <<UNIT
[Unit]
Description=Panel NCam multi-CAID (resellers)
After=network.target ncam.service

[Service]
Type=simple
WorkingDirectory=$PANEL_DIR
ExecStart=$PANEL_DIR/.venv/bin/python run.py -p $PANEL_PORT
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
# Si lo lanzó un usuario normal vía sudo, ejecutar como él (no como root)
if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
  $SUDO sed -i "/^\[Service\]/a User=$SUDO_USER" /etc/systemd/system/ncam-panel.service
fi
$SUDO systemctl daemon-reload
$SUDO systemctl enable ncam-panel >/dev/null 2>&1 || true
$SUDO systemctl restart ncam-panel
echo "   servicio ncam-panel creado, habilitado y arrancado ✓"

# ------------------------------------------------------------------- verificación
step "[6/6] Verificación"
sleep 2
if RESP=$(curl -fsS "http://127.0.0.1:$PANEL_PORT/api/v1/health" 2>/dev/null); then
  printf '   %s\n' "$(printf '%s' "$RESP" | head -c 400)"
  echo ""
  echo "✅ Panel escuchando en http://TU_VPS:$PANEL_PORT"
  echo "   Logs en vivo: journalctl -u ncam-panel -f"
  echo "   Reiniciar:    sudo systemctl restart ncam-panel"
else
  echo "⚠️  El panel no responde todavía. Mira los errores:"
  echo "   journalctl -u ncam-panel -n 50"
  exit 1
fi
