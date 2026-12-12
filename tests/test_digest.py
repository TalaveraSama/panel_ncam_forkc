"""Digest MD5 compatible con check_auth() de module-webif-lib.c (NCam)."""
import asyncio
import hashlib
import re

import httpx

from app.adapters.digest import NcamDigestAuth, build_authorization, parse_challenge

# Reto literal del webif de NCam (module-webif.c:10834)
NCAM_CHALLENGE = (
    'Digest algorithm="MD5", realm="Forbidden", qop="auth", '
    'opaque="0123456789abcdef0123456789abcdef", nonce="deadbeefcafe1234"'
)


def md5(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


def parse_header_fields(header: str) -> dict[str, str]:
    fields = dict(re.findall(r'(\w+)=("[^"]*"|[^,\s]+)', header))
    return {k: v.strip('"') for k, v in fields.items()}


def test_parse_challenge_ncam():
    ch = parse_challenge(NCAM_CHALLENGE)
    assert ch["realm"] == "Forbidden"
    assert ch["qop"] == "auth"
    assert ch["algorithm"] == "MD5"
    assert ch["nonce"] == "deadbeefcafe1234"
    assert ch["opaque"] == "0123456789abcdef0123456789abcdef"


def test_build_authorization_matches_ncam_algorithm():
    ch = parse_challenge(NCAM_CHALLENGE)
    header = build_authorization(
        "GET", "/ncamapi.json?part=status", ch, "admin", "admin"
    )
    f = parse_header_fields(header)

    # A1 = MD5(user:AUTHREALM:pass) con AUTHREALM = "Forbidden"
    a1 = md5("admin:Forbidden:admin")
    a2 = md5("GET:/ncamapi.json?part=status")
    # A3 = MD5(A1:nonce:nc:cnonce:auth:A2)  (md5_update_str ... ":auth:")
    expected = md5(f"{a1}:{f['nonce']}:{f['nc']}:{f['cnonce']}:auth:{a2}")

    assert header.startswith("Digest ")
    assert f["response"] == expected
    assert f["uri"] == "/ncamapi.json?part=status"
    assert f["username"] == "admin"
    assert f["qop"] == "auth"
    assert f["nc"] == "00000001"


def test_auth_flow_full_handshake():
    """Cliente httpx contra un servidor que exige el reto de NCam."""
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization")
        if not auth:
            return httpx.Response(
                401, headers={"WWW-Authenticate": NCAM_CHALLENGE}
            )
        captured["auth"] = auth
        return httpx.Response(200, json={"ncam": {"version": "Unofficial"}})

    async def run() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            auth=NcamDigestAuth("admin", "admin"),
            base_url="http://ncam.test",
        ) as client:
            return await client.get("/ncamapi.json", params={"part": "status"})

    resp = asyncio.run(run())
    assert resp.status_code == 200
    assert resp.json()["ncam"]["version"] == "Unofficial"

    # La uri firmada incluye el query string exacto de la petición.
    f = parse_header_fields(captured["auth"])
    assert f["uri"] == "/ncamapi.json?part=status"
    a1 = md5("admin:Forbidden:admin")
    a2 = md5(f"GET:{f['uri']}")
    assert f["response"] == md5(
        f"{a1}:{f['nonce']}:{f['nc']}:{f['cnonce']}:auth:{a2}"
    )
