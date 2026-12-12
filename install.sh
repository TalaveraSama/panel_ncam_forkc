#!/usr/bin/env bash
# ============================================================================
# install.sh — NCam + NCam Panel en una sola pasada (release v1.0.0)
#
# Desde cualquier VPS (una línea):
#   curl -L https://raw.githubusercontent.com/TalaveraSama/panel_ncam_forkc/v1.0.0/install.sh | sudo bash
#
# Desde un clon o el tarball ya extraído:
#   sudo bash install.sh
#
# Variables opcionales:
#   PANEL_PORT=8080           puerto del panel        (por defecto 8080)
#   NCAM_PORT=8888            puerto del webif NCam   (por defecto 8888)
#   NCAM_USER / NCAM_PASS     credenciales del webif  (admin/admin)
#   PANEL_DIR=/opt/ncam-panel destino al descargar desde la release
#
# Idempotente: repetirlo no pisa configs existentes (ncam.conf, panel.json).
# ============================================================================
set -euo pipefail

TAG="${PANEL_RELEASE_TAG:-v1.0.0}"
REPO="TalaveraSama/panel_ncam_forkc"
TARBALL="ncam-panel-1.0.0.tar.gz"
PANEL_PORT="${PANEL_PORT:-8080}"
NCAM_PORT="${NCAM_PORT:-8888}"
NCAM_USER="${NCAM_USER:-admin}"
NCAM_PASS="${NCAM_PASS:-admin}"

SUDO=""
[ "$(id -u)" -ne 0 ] && SUDO="sudo"

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

# ------------------------------------------------------- 1) código del panel
step "[1/4] Código del panel"
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "$(dirname "${BASH_SOURCE[0]}")/run.py" ]; then
  # ejecutado desde el clon o desde el tarball extraído
  PANEL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  echo "   código local: $PANEL_DIR"
else
  # curl | bash → descargar la release
  PANEL_DIR="${PANEL_DIR:-/opt/ncam-panel}"
  echo "   descargando $TARBALL ($TAG) → $PANEL_DIR"
  $SUDO mkdir -p "$PANEL_DIR"
  TMP_TGZ="$(mktemp /tmp/ncam-panel.XXXXXX --suffix=.tar.gz)"
  # 1) asset de la release si existe; 2) archivador del tag (siempre disponible)
  if ! curl -fsSL "https://github.com/$REPO/releases/download/$TAG/$TARBALL" -o "$TMP_TGZ"; then
    echo "   (asset de release no disponible → archivador del tag $TAG)"
    curl -fsSL "https://github.com/$REPO/archive/refs/tags/$TAG.tar.gz" -o "$TMP_TGZ"
  fi
  $SUDO tar -xzf "$TMP_TGZ" -C "$PANEL_DIR" --strip-components=1
  rm -f "$TMP_TGZ"
  if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
    $SUDO chown -R "$SUDO_USER" "$PANEL_DIR"
  fi
fi

# ------------------------------------------------------------ 2) NCam
step "[2/4] NCam (webif) junto al panel"
NCAM_PORT="$NCAM_PORT" NCAM_USER="$NCAM_USER" NCAM_PASS="$NCAM_PASS" \
  bash "$PANEL_DIR/scripts/install-ncam.sh"

# ----------------------------------------------------------- 3) panel
step "[3/4] Panel (servicio ncam-panel)"
PANEL_DIR="$PANEL_DIR" PANEL_PORT="$PANEL_PORT" \
  bash "$PANEL_DIR/scripts/install-panel.sh"

# si lo lanzó root vía sudo, dejar el árbol legible para el usuario real
if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
  $SUDO chown -R "$SUDO_USER" "$PANEL_DIR" 2>/dev/null || true
fi

# ------------------------------------------------------ 4) verificación
step "[4/4] Verificación (NCam + panel locales)"
ok=1
if curl -s -o /dev/null --connect-timeout 5 "http://127.0.0.1:$NCAM_PORT/"; then
  echo "   NCam   http://127.0.0.1:$NCAM_PORT   ✓"
else
  echo "   ❌ NCam no responde en :$NCAM_PORT (journalctl -u ncam -n 50)"
  ok=0
fi
if curl -fsS --connect-timeout 5 "http://127.0.0.1:$PANEL_PORT/api/v1/health" >/dev/null; then
  echo "   Panel  http://127.0.0.1:$PANEL_PORT   ✓"
else
  echo "   ❌ el panel no responde en :$PANEL_PORT (journalctl -u ncam-panel -n 50)"
  ok=0
fi
[ "$ok" -eq 1 ] || exit 1

cat <<MSG

✅ Instalación completa — NCam + panel juntos
   Panel:   http://TU_VPS:$PANEL_PORT   (API /api/v1 · docs /docs)
   Webif:   http://TU_VPS:$NCAM_PORT    ($NCAM_USER / $NCAM_PASS)
   Login:   el panel queda ABIERTO salvo que defines "auth" en panel.json
            ("admin_password") o la env PANEL_ADMIN_PASSWORD (ver README §5).
   Resellers: en el panel → Resellers → Editar → usuario/contraseña de acceso.
   Logs:    journalctl -u ncam-panel -f  ·  journalctl -u ncam -f
MSG
