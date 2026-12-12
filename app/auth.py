"""Autenticación del panel: sesiones firmadas en cookie y control de acceso.

- La autentación se activa con ``panel.json -> auth.admin_password``
  (o la variable de entorno ``PANEL_ADMIN_PASSWORD``). Sin esa clave el
  panel queda abierto (compatibilidad con despliegues ya configurados).
- Dos roles: ``admin`` (panel completo) y ``reseller`` (solo GET de sus
  propios resellers; el resto de la API le devuelve 403).
- La sesión es un token HMAC-SHA256 en cookie ``HttpOnly`` (mismo origen,
  SameSite=Lax): sin dependencias externas ni sesiones en servidor.
- Las contraseñas pueden guardarse en claro o con prefijo ``sha256:``.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from fastapi import Request
from fastapi.responses import JSONResponse

from .config import PanelConfig

COOKIE_NAME = "panel_session"


def _secret(cfg: PanelConfig) -> bytes:
    """Secreto de firma derivado de la contraseña admin (sin config extra)."""
    return hashlib.sha256(
        f"panel-session:{cfg.auth.admin_password}".encode("utf-8")
    ).digest()


def check_password(stored: str, given: str) -> bool:
    """Compara una contraseña guardada (claro o 'sha256:<hex>')."""
    if stored.startswith("sha256:"):
        expect = stored[len("sha256:"):]
        got = hashlib.sha256(given.encode("utf-8")).hexdigest()
        return hmac.compare_digest(expect, got)
    return hmac.compare_digest(stored.encode("utf-8"), given.encode("utf-8"))


def _key(secret: str | bytes) -> bytes:
    return secret.encode("utf-8") if isinstance(secret, str) else secret


def sign_session(payload: dict, secret: str | bytes, hours: int) -> str:
    body = dict(payload)
    body["exp"] = int(time.time()) + hours * 3600
    raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
    token = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_key(secret), token.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{token}.{sig}"


def verify_session(token: str | None, secret: str | bytes) -> dict | None:
    if not token or "." not in token:
        return None
    token_body, sig = token.rsplit(".", 1)
    expect = hmac.new(_key(secret), token_body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, sig):
        return None
    try:
        pad = "=" * (-len(token_body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(token_body + pad))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("exp", 0) < time.time():
        return None
    return payload


def authenticate(
    cfg: PanelConfig, resellers, username: str, password: str
) -> dict | None:
    """Valida contra el admin del panel o contra un login de reseller."""
    if cfg.auth.admin_user and username == cfg.auth.admin_user and check_password(
        cfg.auth.admin_password, password
    ):
        return {"role": "admin", "user": username}
    user = username.strip()
    if user:
        for r in resellers.list():
            if (
                r.login_username
                and r.login_username == user
                and check_password(r.login_password, password)
            ):
                return {
                    "role": "reseller",
                    "user": r.login_username,
                    "rid": r.id,
                    "name": r.name,
                }
    return None


def session_of(request: Request) -> dict | None:
    """Sesión inyectada por el middleware (None = anónimo o auth apagada)."""
    return getattr(request.state, "session", None)


def is_reseller(request: Request) -> bool:
    sess = session_of(request)
    return bool(sess and sess.get("role") == "reseller")


def install_auth(app) -> None:
    """Registra el middleware de sesiones de la app (siempre, aunque
    la auth esté apagada: inyecta session=None y las rutas no fallan)."""
    cfg: PanelConfig = app.state.cfg
    enabled = bool(cfg.auth.admin_password)
    secret = _secret(cfg)
    resellers_store = app.state.resellers

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/"):
            request.state.session = None
            return await call_next(request)

        token = request.cookies.get(COOKIE_NAME)
        sess = verify_session(token, secret) if token else None

        if not enabled:
            # Auth apagada: todo abierto y sin rol (los filtros no actúan).
            request.state.session = None
            return await call_next(request)

        request.state.session = sess

        # Endpoints de sesión: siempre accesibles (el login valida en su ruta).
        if path in (
            "/api/v1/auth/login",
            "/api/v1/auth/logout",
            "/api/v1/auth/me",
        ):
            return await call_next(request)

        if sess is None:
            return JSONResponse(
                {"detail": "no autorizado"}, status_code=401
            )

        if sess.get("role") == "reseller":
            # Solo lectura de sus propios resellers: nada de NCam ni CRUD.
            allowed = request.method == "GET" and (
                path == "/api/v1/resellers"
                or path.startswith("/api/v1/resellers/")
            )
            if not allowed:
                return JSONResponse(
                    {"detail": "acceso restringido para resellers"},
                    status_code=403,
                )

        return await call_next(request)

    # Se usa en login/cookies; se guarda por si otra parte lo necesita.
    app.state.auth_enabled = enabled
    app.state.auth_secret = secret
    app.state.auth_resellers = resellers_store
