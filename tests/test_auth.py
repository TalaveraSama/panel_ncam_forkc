"""Login del panel: sesión de admin, reseller restringido y auth apagada."""
from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from app.auth import (
    COOKIE_NAME,
    authenticate,
    check_password,
    sign_session,
    verify_session,
)
from app.config import AuthConfig, PanelConfig
from app.domain.reseller import ResellerInput
from app.main import create_app


def _sha(pw: str) -> str:
    return "sha256:" + hashlib.sha256(pw.encode()).hexdigest()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Panel con login activo (admin/admin123) y backend demo."""
    monkeypatch.setenv("PANEL_RESELLERS", str(tmp_path / "resellers.json"))
    cfg = PanelConfig(
        demo=True,
        auth=AuthConfig(admin_user="admin", admin_password="admin123", session_hours=1),
    )
    return TestClient(create_app(cfg))


@pytest.fixture()
def open_client(tmp_path, monkeypatch):
    """Panel SIN password configurado → abierto (compatibilidad)."""
    monkeypatch.setenv("PANEL_RESELLERS", str(tmp_path / "resellers.json"))
    return TestClient(create_app(PanelConfig(demo=True)))


# ----------------------------------------------------------- unidades ---


def test_check_password_plain_and_hashed():
    assert check_password("admin123", "admin123")
    assert check_password(_sha("admin123"), "admin123")
    assert not check_password("admin123", "otra")
    assert not check_password("sha256:zz", "admin123")


def test_session_sign_verify_tamper_expiry():
    tok = sign_session({"role": "admin", "user": "admin"}, "secret", 1)
    assert verify_session(tok, "secret")["role"] == "admin"
    assert verify_session(tok, "otro-secreto") is None
    bad = tok[:-2] + ("AA" if tok[-2:] != "AA" else "BB")
    assert verify_session(bad, "secret") is None
    assert verify_session("basura", "secret") is None
    expired = sign_session({"role": "admin", "user": "a"}, "secret", 0)
    assert verify_session(expired, "secret") is None


def test_authenticate_admin_and_reseller(tmp_path):
    from app.domain.reseller import ResellerStore

    cfg = PanelConfig(
        auth=AuthConfig(admin_user="admin", admin_password="admin123"),
    )
    store = ResellerStore(tmp_path / "r.json")
    store.create(
        ResellerInput(
            name="Uno",
            usernames=["u1"],
            password="x",
            login_username="carlos",
            login_password="secreto1",
        )
    )

    assert authenticate(cfg, store, "admin", "admin123")["role"] == "admin"
    assert authenticate(cfg, store, "admin", "mala") is None
    assert authenticate(cfg, store, "noexiste", "secreto1") is None

    sess = authenticate(cfg, store, "carlos", "secreto1")
    assert sess["role"] == "reseller"
    assert sess["rid"]
    assert authenticate(cfg, store, "carlos", "mala") is None
    # hash sha256: en las credenciales del reseller también vale
    store.update(
        sess["rid"],
        ResellerInput(
            name="Uno",
            usernames=["u1"],
            password="x",
            login_username="carlos",
            login_password=_sha("secreto1"),
        ),
    )
    assert authenticate(cfg, store, "carlos", "secreto1")["role"] == "reseller"


# ------------------------------------------------------------ abierto ---


def test_auth_disabled_is_fully_open(open_client):
    assert open_client.get("/api/v1/users").status_code == 200
    me = open_client.get("/api/v1/auth/me").json()
    assert me == {"enabled": False, "role": "admin", "user": None}
    # sin password no hay login posible
    resp = open_client.post(
        "/api/v1/auth/login", json={"username": "a", "password": "b"}
    )
    assert resp.status_code == 400


# ------------------------------------------------------------- admin ---


def test_auth_enabled_requires_login(client):
    assert client.get("/api/v1/users").status_code == 401
    assert client.get("/api/v1/resellers").status_code == 401
    resp = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "mala"}
    )
    assert resp.status_code == 401
    me = client.get("/api/v1/auth/me").json()
    assert me["enabled"] is True and me["role"] is None


def test_admin_login_and_logout(client):
    resp = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "admin123"}
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"
    assert COOKIE_NAME in resp.cookies

    # con la cookie todo el panel es accesible
    assert client.get("/api/v1/users").status_code == 200
    assert client.get("/api/v1/resellers").status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["role"] == "admin" and me["user"] == "admin"

    # logout borra la sesión
    client.post("/api/v1/auth/logout")
    assert client.get("/api/v1/users").status_code == 401


def test_login_with_hashed_admin_password(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_RESELLERS", str(tmp_path / "resellers.json"))
    cfg = PanelConfig(
        demo=True,
        auth=AuthConfig(admin_user="admin", admin_password=_sha("admin123")),
    )
    c = TestClient(create_app(cfg))
    assert c.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "admin123"}
    ).status_code == 200
    assert c.get("/api/v1/users").status_code == 200


# ----------------------------------------------------------- reseller ---


def _seed_reseller(client, username="carlos", password="secreto1"):
    store = client.app.state.resellers
    return store.create(
        ResellerInput(
            name="Carlos",
            usernames=["carloslinea"],
            password="pw",
            login_username=username,
            login_password=password,
        )
    )


def test_reseller_login_and_restricted_access(client):
    r1 = _seed_reseller(client)
    other = client.app.state.resellers.create(
        ResellerInput(name="Otro", usernames=["otro"], password="pw")
    )

    resp = client.post(
        "/api/v1/auth/login", json={"username": "carlos", "password": "secreto1"}
    )
    assert resp.status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["role"] == "reseller" and me["rid"] == r1.id

    # Lista: solo el suyo
    data = client.get("/api/v1/resellers").json()
    ids = [r["id"] for r in data["resellers"]]
    assert ids == [r1.id]

    # Su tarjeta sí; la de otro, 404 (como si no existiera)
    assert client.get(f"/api/v1/resellers/{r1.id}/card").status_code == 200
    assert client.get(f"/api/v1/resellers/{other.id}/card").status_code == 404
    assert client.get(f"/api/v1/resellers/{other.id}").status_code in (403, 404)

    # Nada del resto del panel
    assert client.get("/api/v1/users").status_code == 403
    assert client.get("/api/v1/stats").status_code == 403
    assert client.get("/api/v1/servers").status_code == 403
    assert client.post(
        "/api/v1/resellers", json={"name": "x", "usernames": ["x"], "password": "p"}
    ).status_code == 403
    assert client.put(
        f"/api/v1/resellers/{r1.id}/status", json={"status": "suspendido"}
    ).status_code == 403

    # logout → sin sesión otra vez
    client.post("/api/v1/auth/logout")
    assert client.get("/api/v1/resellers").status_code == 401


def test_reseller_without_login_cannot_enter(client):
    _seed_reseller(client, username="", password="")
    resp = client.post(
        "/api/v1/auth/login", json={"username": "sinlogin", "password": "x"}
    )
    assert resp.status_code == 401
