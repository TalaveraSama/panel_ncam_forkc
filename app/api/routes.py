"""API JSON del panel (/api/v1/*).

Todos los endpoints aceptan ?server=<id> (opcional; por defecto el
servidor principal). Los errores del backend NCam se traducen a 502.
"""
from __future__ import annotations

import asyncio
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..auth import (
    COOKIE_NAME,
    authenticate,
    is_reseller,
    session_of,
    sign_session,
)
from ..domain.reseller import ResellerInput, ResellerStore
from ..ports.ncam_backend import BackendError, NcamBackend, UserNotFoundError
from ..services.aggregator import ServerAggregator
from ..services.reseller_service import ResellerService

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
    except UserNotFoundError as exc:
        # Subclase de BackendError: 404 antes que 502.
        raise HTTPException(status_code=404, detail=str(exc)) from exc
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
    """Lista de usuarios + grupo/CAIDs de ncam.user (para precargar el editor)."""
    b = _backend(request, server)
    items = await _run(lambda: _agg(request, b).users())
    accounts = await _run(lambda: b.user_accounts())
    by_name = {a.get("username", ""): a for a in accounts}
    out = []
    for u in items:
        d = u.model_dump()
        acc = by_name.get(u.name)
        if acc:
            d["group"] = acc.get("group", "")
            d["caids"] = acc.get("caids", "")
        out.append(d)
    return {"users": out}


# ------------------------------------------- gestión de usuarios (líneas) ---

_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")


class UserCreateIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=64)
    group: str = "1"
    caids: str = ""


class UserUpdateIn(BaseModel):
    password: str | None = Field(default=None, min_length=1, max_length=64)
    group: str | None = None
    caids: str | None = None


class UserEnabledIn(BaseModel):
    enabled: bool


def _check_username(username: str) -> None:
    if not _USERNAME_RE.match(username):
        raise HTTPException(
            status_code=400,
            detail="usuario no válido: 1-32 caracteres (letras, números, . _ -)",
        )


def _invalidate_users(request: Request, b: NcamBackend) -> None:
    """Tras mutar usuarios, la lista cachéada debe refrescarse ya."""
    cache = getattr(request.app.state, "cache", None)
    if cache is not None:
        cache.invalidate(f"{b.id}:users")
        cache.invalidate(f"{b.id}:status")


@router.post("/users", status_code=201)
async def user_create(request: Request, body: UserCreateIn, server: str | None = None):
    """Crea una línea (cuenta) en NCam, habilitada y con sus CAIDs."""
    _check_username(body.username)
    b = _backend(request, server)
    group = body.group.strip() or "1"
    caids = body.caids.strip()
    await _run(
        lambda: b.create_user(body.username, body.password, group, caids)
    )
    _invalidate_users(request, b)
    return {"username": body.username, "created": True}


@router.put("/users/{username}")
async def user_update(
    request: Request, username: str, body: UserUpdateIn, server: str | None = None
):
    """Actualiza contraseña/grupo/CAIDs de una línea existente."""
    _check_username(username)
    if body.password is None and body.group is None and body.caids is None:
        raise HTTPException(status_code=400, detail="nada que actualizar")
    b = _backend(request, server)
    await _run(
        lambda: b.update_user(username, body.password, body.group, body.caids)
    )
    _invalidate_users(request, b)
    return {"username": username, "updated": True}


@router.post("/users/{username}/enabled")
async def user_set_enabled(
    request: Request, username: str, body: UserEnabledIn, server: str | None = None
):
    """Habilita/deshabilita una línea sin eliminarla."""
    _check_username(username)
    b = _backend(request, server)
    await _run(lambda: b.set_user_enabled(username, body.enabled))
    _invalidate_users(request, b)
    return {"username": username, "enabled": body.enabled}


@router.delete("/users/{username}", status_code=204)
async def user_delete(request: Request, username: str, server: str | None = None):
    """Elimina una línea de NCam (ncam.user)."""
    _check_username(username)
    b = _backend(request, server)
    await _run(lambda: b.delete_user(username))
    _invalidate_users(request, b)
    return None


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


# ------------------------------------------------------------ sesión ---


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


@router.post("/auth/login")
async def auth_login(request: Request, body: LoginIn):
    """Valida admin o reseller y firma la cookie de sesión."""
    cfg = request.app.state.cfg
    if not cfg.auth.admin_password:
        raise HTTPException(status_code=400, detail="login no configurado")
    sess = authenticate(
        cfg, request.app.state.resellers, body.username, body.password
    )
    if sess is None:
        # pequeño retardo anti-fuerza bruta
        import asyncio
        await asyncio.sleep(0.4)
        raise HTTPException(status_code=401, detail="usuario o contraseña incorrectos")
    token = sign_session(
        sess, request.app.state.auth_secret, cfg.auth.session_hours
    )
    resp = JSONResponse(sess)
    resp.set_cookie(
        COOKIE_NAME,
        token,
        max_age=cfg.auth.session_hours * 3600,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


@router.post("/auth/logout")
async def auth_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@router.get("/auth/me")
async def auth_me(request: Request):
    """Info de sesión para la SPA: {enabled, role, user, ...}."""
    cfg = request.app.state.cfg
    enabled = bool(cfg.auth.admin_password)
    if not enabled:
        # Sin login configurado: el panel se comporta como admin.
        return {"enabled": False, "role": "admin", "user": None}
    sess = session_of(request)
    if not sess:
        return {"enabled": True, "role": None, "user": None}
    return {"enabled": True, **sess}


# ------------------------------------------------------- resellers ---


def _store(request: Request) -> ResellerStore:
    return request.app.state.resellers


def _reseller_service(request: Request, server: str | None) -> ResellerService:
    b = _backend(request, server)
    cfg = getattr(request.app.state, "cfg", None)
    presentation = None
    if cfg is not None:
        for srv in cfg.servers:
            if srv.id == b.id:
                presentation = srv.presentation
                break
    return ResellerService(
        b, request.app.state.cache, _store(request), presentation
    )


@router.get("/resellers")
async def resellers_list(request: Request, server: str | None = None):
    """Lista de resellers con líneas en vivo, stats CW y tarjeta de conexión.

    Un reseller en sesión solo ve el suyo.
    """
    svc = _reseller_service(request, server)
    data = await _run(svc.list_enriched)
    if is_reseller(request):
        rid = session_of(request).get("rid")
        data = {
            **data,
            "resellers": [r for r in data.get("resellers", []) if r.get("id") == rid],
        }
    return data


@router.post("/resellers", status_code=201)
async def reseller_create(request: Request, body: ResellerInput):
    return _store(request).create(body).model_dump()


@router.put("/resellers/{reseller_id}")
async def reseller_update(request: Request, reseller_id: str, body: ResellerInput):
    updated = _store(request).update(reseller_id, body)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"reseller no encontrado: {reseller_id}")
    return updated.model_dump()


@router.delete("/resellers/{reseller_id}", status_code=204)
async def reseller_delete(request: Request, reseller_id: str):
    if not _store(request).delete(reseller_id):
        raise HTTPException(status_code=404, detail=f"reseller no encontrado: {reseller_id}")
    return None


@router.get("/resellers/{reseller_id}/card")
async def reseller_card(request: Request, reseller_id: str, server: str | None = None):
    """Tarjeta de conexión presentable de un reseller (fresca)."""
    if is_reseller(request) and session_of(request).get("rid") != reseller_id:
        raise HTTPException(status_code=404, detail=f"reseller no encontrado: {reseller_id}")
    svc = _reseller_service(request, server)
    card = await _run(lambda: svc.card_for(reseller_id))
    if card is None:
        raise HTTPException(status_code=404, detail=f"reseller no encontrado: {reseller_id}")
    return card
