"""Fábrica de la aplicación: UN SOLO puerto para API + interfaz.

    create_app()  ->  FastAPI
      /api/v1/*   ->  rutas JSON (router de app.api.routes)
      /*          ->  SPA estática (static/index.html + styles.css + app.js)

Registro de backends: los servidores configurados en panel.json más el
backend de demostración (id='demo') siempre disponible como respaldo.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .api.routes import router
from .auth import install_auth
from .config import PanelConfig, load_config
from .adapters.mock_backend import MockBackend
from .adapters.ncam_client import NcamClientBackend
from .domain.reseller import ResellerStore
from .ports.ncam_backend import NcamBackend
from .services.cache import TTLCache

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class Registry:
    """Conjunto de backends disponibles y cuál es el predeterminado."""

    def __init__(self, backends: list[NcamBackend], default_id: str) -> None:
        self._backends = {b.id: b for b in backends}
        if default_id not in self._backends:
            default_id = next(iter(self._backends))
        self.default_id = default_id

    def get(self, server_id: str | None = None) -> NcamBackend:
        sid = server_id or self.default_id
        if sid not in self._backends:
            raise KeyError(sid)
        return self._backends[sid]

    def all(self) -> list[NcamBackend]:
        return list(self._backends.values())


def build_registry(cfg: PanelConfig) -> Registry:
    backends: list[NcamBackend] = []
    if not cfg.demo:
        backends.extend(NcamClientBackend(s) for s in cfg.servers)
    backends.append(MockBackend())
    default = "demo" if (cfg.demo or not cfg.servers) else cfg.servers[0].id
    return Registry(backends, default)


def create_app(cfg: PanelConfig | None = None) -> FastAPI:
    cfg = cfg or load_config()

    app = FastAPI(
        title="NCam Panel",
        version="1.0.0",
        description=(
            "Panel web moderno multi-CAID para NCam: estado, lectores, "
            "usuarios, registro en vivo e índice multi-CAID, todo en un "
            "solo puerto."
        ),
    )
    app.state.cfg = cfg
    app.state.registry = build_registry(cfg)
    app.state.cache = TTLCache()
    app.state.resellers = ResellerStore()

    # Sesiones/roles (login de admin y resellers) — middleware siempre
    # instalado; actúa solo si cfg.auth.admin_password está definido.
    install_auth(app)

    # Rutas de API primero (ganan en orden de registro)...
    app.include_router(router, prefix="/api/v1")
    # ...y la SPA en la raíz.
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
    return app
