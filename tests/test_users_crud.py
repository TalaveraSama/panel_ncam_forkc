"""CRUD de usuarios/líneas contra el backend demo (mock con mutaciones)."""
from fastapi.testclient import TestClient

from app.config import PanelConfig
from app.main import create_app


def client() -> TestClient:
    return TestClient(create_app(PanelConfig(demo=True)))


def test_create_update_toggle_delete_roundtrip():
    c = client()

    # crear
    r = c.post(
        "/api/v1/users",
        json={"username": "linea01", "password": "secreta",
              "group": "1", "caids": "0500,1810"},
    )
    assert r.status_code == 201, r.text
    names = [u["name"] for u in c.get("/api/v1/users").json()["users"]]
    assert "linea01" in names

    # editar contraseña
    r = c.put("/api/v1/users/linea01", json={"password": "nueva-pass"})
    assert r.status_code == 200, r.text

    # desactivar -> la lista lo refleja
    r = c.post("/api/v1/users/linea01/enabled", json={"enabled": False})
    assert r.status_code == 200, r.text
    u = [x for x in c.get("/api/v1/users").json()["users"]
         if x["name"] == "linea01"][0]
    assert u["status"] == "disabled"

    # reactivar
    r = c.post("/api/v1/users/linea01/enabled", json={"enabled": True})
    assert r.status_code == 200, r.text
    u = [x for x in c.get("/api/v1/users").json()["users"]
         if x["name"] == "linea01"][0]
    assert u["status"] == "active"

    # eliminar
    assert c.delete("/api/v1/users/linea01").status_code == 204
    names = [x["name"] for x in c.get("/api/v1/users").json()["users"]]
    assert "linea01" not in names


def test_delete_missing_user_is_404():
    c = client()
    r = c.delete("/api/v1/users/noexiste")
    assert r.status_code == 404
    assert "no existe" in r.json()["detail"]


def test_invalid_username_is_400():
    c = client()
    r = c.post("/api/v1/users",
               json={"username": "mal usuario!", "password": "x"})
    assert r.status_code == 400


def test_create_duplicate_is_502():
    c = client()
    r = c.post("/api/v1/users", json={"username": "demo1", "password": "x"})
    assert r.status_code == 502
    assert "ya existe" in r.json()["detail"]


def test_update_without_fields_is_400():
    c = client()
    r = c.put("/api/v1/users/demo1", json={})
    assert r.status_code == 400


def test_update_missing_user_is_404():
    c = client()
    r = c.put("/api/v1/users/nope", json={"password": "x"})
    assert r.status_code == 404


def test_users_include_group_and_caids_for_editor():
    """GET /users mergea grupo y CAIDs de ncam.user para precargar el editor."""
    c = client()
    c.post("/api/v1/users",
           json={"username": "l2", "password": "p", "group": "2",
                 "caids": "0604"})
    u = [x for x in c.get("/api/v1/users").json()["users"]
         if x["name"] == "l2"][0]
    assert u["group"] == "2"
    assert u["caids"] == "0604"
    # las cuentas base también traen group (sin caids = "")
    d1 = [x for x in c.get("/api/v1/users").json()["users"]
          if x["name"] == "demo1"][0]
    assert d1["group"] == "1"
