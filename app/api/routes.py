"""API JSON del panel (/api/v1/*).

Todos los endpoints aceptan ?server=<id> (opcional; por defecto el
servidor principal). Los errores del backend NCam se traducen a 502.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from ..ports.ncam_backend import BackendError, NcamBackend
from ..services.aggregator import ServerAggregator

router = APIRouter()


def _registry(request: Request):
    return request.app.state.registry


def _backend(request: Request, server: str | None) -> NcamBackend:
    reg = _registry(request)
    try:
        return reg.get(server)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"servidor desconocido: {server}")


def _agg(request: Request, backend: NcamBackend) -> ServerAggregator:
    return ServerAggregator(backend, request.app.state.cache)


def _wrap(coro):
    """Ejecuta una corrutina del backend traduciendo BackendError a 502."""
    return coro


async def _run(factory):
    try:
        return await factory()
    except BackendError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/health")
async def health(request: Request):
    reg = _registry(request)
    backends = reg.all()
    results = await asyncio.gather(
        *(b.health() for b in backends), return_exceptions=True
    )
    servers = []
    for b, r in zip(backends, results):
        info = r if isinstance(r, dict) else {
            "ok": False, "version": "", "revision": "", "uptime": "",
            "error": type(r).__name__ if isinstance(r, Exception) else "error",
        }
        servers.append({
            "id": b.id,
            "name": b.name,
            "demo": getattr(b, "demo", False),
            **info,
        })
    return {
        "panel": {"ok": True, "version": "1.0.0"},
        "default": reg.default_id,
        "servers": servers,
    }


@router.get("/servers")
async def servers(request: Request):
    reg = _registry(request)
    return {
        "default": reg.default_id,
        "servers": [
            {"id": b.id, "name": b.name, "demo": getattr(b, "demo", False)}
            for b in reg.all()
        ],
    }


@router.get("/status")
async def status(request: Request, server: str | None = None):
    b = _backend(request, server)
    return await _run(lambda: _agg(request, b).status())


@router.get("/caids")
async def caids(request: Request, server: str | None = None):
    """Índice multi-CAID agregado (canales, lectores, puertos, ECM)."""
    b = _backend(request, server)
    entries = await _run(lambda: _agg(request, b).caid_index())
    return {"caids": [e.model_dump() for e in entries]}


@router.get("/ports")
async def ports(request: Request, server: str | None = None):
    """Tabla de puertos NCam: qué CAID(s) sirve cada puerto."""
    b = _backend(request, server)
    entries = await _run(lambda: _agg(request, b).ports())
    return {"ports": [p.model_dump() for p in entries]}


@router.get("/readers")
async def readers(request: Request, server: str | None = None):
    b = _backend(request, server)
    return await _run(lambda: _agg(request, b).readers_bundle())


@router.get("/users")
async def users(request: Request, server: str | None = None):
    b = _backend(request, server)
    items = await _run(lambda: _agg(request, b).users())
    return {"users": [u.model_dump() for u in items]}


@router.get("/entitlements")
async def entitlements(request: Request, server: str | None = None, label: str = ""):
    if not label:
        raise HTTPException(status_code=400, detail="falta el parámetro label")
    b = _backend(request, server)
    items = await _run(lambda: _agg(request, b).entitlements_for(label))
    return {"label": label, "entitlements": [e.model_dump() for e in items]}


@router.get("/log")
async def log(request: Request, server: str | None = None, lastid: int = 0):
    b = _backend(request, server)
    lines = await _run(lambda: b.log(lastid))
    return {"lines": [ln.model_dump() for ln in lines]}
