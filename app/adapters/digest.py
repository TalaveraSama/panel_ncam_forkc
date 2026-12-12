"""Autenticación HTTP Digest MD5 compatible con el webif de NCam.

Especificación verificada en module-webif-lib.c (check_auth, línea 411):

    A1 = MD5(username ":" AUTHREALM ":" password)   con AUTHREALM = "Forbidden"
    A2 = MD5(method ":" uri)                        uri = path + query
    A3 = MD5(A1 ":" nonce ":" nc ":" cnonce ":auth:" A2)

Restricciones de NCam:
- `uri` debe coincidir con la línea de petición (path + query) —
  digest_uri_matches() acepta también formularios absolutos y prefijos
  de reverse proxy, pero usamos el path exacto (el caso estándar).
- `nc` debe ser hexadecimal; `opaque` se ecoa tal cual del reto.
- El reto llega como: Digest algorithm="MD5", realm="Forbidden",
  qop="auth", opaque="...", nonce="..."
"""
from __future__ import annotations

import hashlib
import os
import re

import httpx

_CHALLENGE_RE = re.compile(r'([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|([^\s,]+))')


def _md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def parse_challenge(header: str) -> dict[str, str]:
    """Parsea un cabecera WWW-Authenticate: Digest k=v, ... a dict."""
    m = re.match(r"\s*Digest\s+(.*)", header, re.IGNORECASE | re.DOTALL)
    if not m:
        return {}
    out: dict[str, str] = {}
    for key, quoted, bare in _CHALLENGE_RE.findall(m.group(1)):
        out[key.lower()] = quoted if quoted or bare == "" else bare
    return out


def build_authorization(
    method: str,
    uri: str,
    challenge: dict[str, str],
    username: str,
    password: str,
    nc: str = "00000001",
    cnonce: str | None = None,
) -> str:
    """Construye el valor del cabecera Authorization: Digest ..."""
    realm = challenge.get("realm", "")
    nonce = challenge.get("nonce", "")
    if not nonce:
        raise ValueError("reto Digest sin nonce")
    opaque = challenge.get("opaque", "")
    qops = [q.strip() for q in challenge.get("qop", "").split(",")]
    qop = "auth" if "auth" in qops else ""
    cnonce = cnonce or os.urandom(8).hex()

    ha1 = _md5(f"{username}:{realm}:{password}")
    ha2 = _md5(f"{method}:{uri}")
    if qop:
        response = _md5(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")
    else:
        response = _md5(f"{ha1}:{nonce}:{ha2}")

    parts = [
        f'username="{username}"',
        f'realm="{realm}"',
        f'nonce="{nonce}"',
        f'uri="{uri}"',
        f'response="{response}"',
    ]
    if challenge.get("algorithm"):
        parts.append(f'algorithm="{challenge["algorithm"]}"')
    if opaque:
        parts.append(f'opaque="{opaque}"')
    if qop:
        parts.append(f"qop={qop}")
        parts.append(f"nc={nc}")
        parts.append(f'cnonce="{cnonce}"')
    return "Digest " + ", ".join(parts)


class NcamDigestAuth(httpx.Auth):
    """httpx.Auth que responde al reto Digest del webif de NCam.

    Compatible con clientes síncronos y asíncronos (API auth_flow de httpx).
    """

    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self.password = password

    def auth_flow(self, request: httpx.Request):
        response = yield request
        if response.status_code != 401:
            return
        www = response.headers.get("www-authenticate", "")
        if not re.match(r"\s*Digest\b", www, re.IGNORECASE):
            return
        challenge = parse_challenge(www)
        if not challenge.get("nonce"):
            return
        # uri = request-target exacto (path + query), como espera NCam.
        uri = request.url.raw_path.decode("ascii", "replace")
        request.headers["Authorization"] = build_authorization(
            request.method, uri, challenge, self.username, self.password
        )
        yield request
