"""Configuración del panel (panel.json + variables de entorno)."""
from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent


class PresentationConfig(BaseModel):
    """Datos de presentación de la conexión para las tarjetas de reseller.

    Por servidor NCam (panel.json -> servers[].presentation):
    - public_host: host/IP pública que verá el reseller (si está vacío,
      se usa el host de base_url).
    - brand: nombre comercial que encabeza la tarjeta.
    - note: nota al pie (soporte, pagos, etc.).
    - default_protocol: protocolo por defecto de las líneas.
    """

    public_host: str = ""
    brand: str = ""
    note: str = ""
    default_protocol: str = "newcamd"


class ServerConfig(BaseModel):
    """Un servidor NCam al que se conecta el panel."""

    id: str
    name: str
    base_url: str
    username: str = ""
    password: str = ""
    presentation: PresentationConfig = PresentationConfig()


class PanelConfig(BaseModel):
    port: int = 8080
    poll_seconds: int = 5
    # demo=true: solo el backend de demostración (sin servidores reales)
    demo: bool = False
    servers: list[ServerConfig] = Field(default_factory=list)


def load_config(path: str | None = None) -> PanelConfig:
    """Carga panel.json (o PANEL_CONFIG) y aplica overrides de entorno.

    - PANEL_PORT: puerto del panel.
    - PANEL_DEMO: 1/true fuerza modo demostración.
    """
    cfg_path = Path(path or os.environ.get("PANEL_CONFIG") or (ROOT / "panel.json"))
    cfg = PanelConfig()
    if cfg_path.exists():
        cfg = PanelConfig(**json.loads(cfg_path.read_text(encoding="utf-8")))

    if os.environ.get("PANEL_PORT"):
        cfg.port = int(os.environ["PANEL_PORT"])
    if os.environ.get("PANEL_DEMO"):
        cfg.demo = os.environ["PANEL_DEMO"].strip().lower() in ("1", "true", "yes")

    # IDs únicos; "demo" está reservado para el backend de demostración.
    seen: set[str] = set()
    for i, srv in enumerate(cfg.servers):
        sid = (srv.id or "").strip() or f"srv{i + 1}"
        while sid == "demo" or sid in seen:
            sid += "_"
        srv.id = sid
        seen.add(sid)
    return cfg
