"""Resellers: almacén, enriquecimiento, tarjeta de conexión y API."""
import hashlib

import pytest
from fastapi.testclient import TestClient

from app.config import PanelConfig
from app.domain.configparse import parse_user_blocks
from app.domain.reseller import ResellerInput, ResellerStore, usermd5
from app.main import create_app


def test_usermd5_matches_ncam_formula():
    # verificado contra NCam: usermd5 = "id_" + md5(username)
    assert usermd5("") == "id_d41d8cd98f00b204e9800998ecf8427e"
    assert usermd5("demo1") == "id_" + hashlib.md5(b"demo1").hexdigest()


def test_parse_user_blocks():
    # formato antiguo/OCR: [user] + username/password
    text = (
        "[user]\nusername = demo1\npassword = demo1\ngroup = 1\n\n"
        "[user]\nusername = otro\npassword = x\ngroup = 2\ndisabled = 1\n"
    )
    users = parse_user_blocks(text)
    assert len(users) == 2
    assert users[0] == {
        "username": "demo1", "password": "demo1", "group": "1",
        "disabled": False, "caids": ""
    }
    assert users[1]["disabled"] is True


def test_parse_user_blocks_canonical_account_format():
    # formato real de NCam (write_userdb): [account] + user/pwd/caid
    text = (
        "# ncam.user generated automatically by NCAM Unofficial\n"
        "\n[account]\n"
        "user                          = linea01\n"
        "pwd                           = secreta123\n"
        "caid                          = 0500,1810\n"
        "group                         = 1\n"
        "\n[account]\n"
        "user = otra\npwd = x\ngroup = 2\ndisabled = 1\n"
    )
    users = parse_user_blocks(text)
    assert len(users) == 2
    assert users[0] == {
        "username": "linea01", "password": "secreta123", "group": "1",
        "disabled": False, "caids": "0500,1810",
    }
    assert users[1]["disabled"] is True
    assert users[1]["username"] == "otra"


def test_store_crud(tmp_path):
    store = ResellerStore(tmp_path / "resellers.json")
    assert store.list() == []

    created = store.create(
        ResellerInput(name="  Norte  ", usernames=["demo1"], password="p", quota_lines=10)
    )
    assert created.name == "Norte"  # el nombre se recorta
    assert created.id.startswith("r")
    assert created.created
    assert store.get(created.id).password == "p"

    updated = store.update(
        created.id, ResellerInput(name="Norte 2", status="suspendido")
    )
    assert updated is not None
    assert updated.name == "Norte 2"
    assert updated.status == "suspendido"
    assert store.update("no-existe", ResellerInput(name="x")) is None

    assert store.delete(created.id) is True
    assert store.delete(created.id) is False
    assert store.list() == []


def test_store_ignores_corrupt_file(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{esto no es json", encoding="utf-8")
    assert ResellerStore(path).list() == []


def test_input_validation():
    with pytest.raises(Exception):
        ResellerInput(name="   ")
    with pytest.raises(Exception):
        ResellerInput(name="x", status="otro")
    with pytest.raises(Exception):
        ResellerInput(name="x", protocol="irc")
    with pytest.raises(Exception):
        ResellerInput(name="x", quota_lines=0)
    ok = ResellerInput(name="x", usernames=[" a ", "", "b"], caids=[0x500])
    assert ok.usernames == ["a", "b"]
    assert ok.caids == [1280]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_RESELLERS", str(tmp_path / "resellers.json"))
    return TestClient(create_app(PanelConfig(demo=True)))


def test_resellers_list_empty(client):
    data = client.get("/api/v1/resellers?server=demo").json()
    assert data["resellers"] == []
    assert data["summary"] == {"total": 0, "active": 0, "lines_now": 0}


def test_resellers_crud_and_card(client):
    # crear
    resp = client.post(
        "/api/v1/resellers",
        json={
            "name": "Norte",
            "usernames": ["demo1"],
            "password": "p1",
            "protocol": "newcamd",
            "caids": [0x0500],
            "quota_lines": 12,
        },
    )
    assert resp.status_code == 201
    rid = resp.json()["id"]

    # lista enriquecida contra el backend demo
    data = client.get("/api/v1/resellers?server=demo").json()
    assert data["summary"]["total"] == 1
    item = data["resellers"][0]
    assert item["quota_lines"] == 12

    # stats CW unidas por nombre/md5 desde el mock
    cw = item["live"]["cw"]
    assert cw and cw["ok"] > 0

    # tarjeta: puerto multi-CAID del demo + CAID restringida
    card = item["card"]
    assert card["port"] == 15000
    assert card["multi"] is True
    assert [c["hex"] for c in card["caids"]] == ["0500"]
    assert "Norte" in card["text"]
    assert "0500" in card["text"]
    assert "15000" in card["text"]
    assert card["password"] == "p1"

    # actualizar
    resp = client.put(
        f"/api/v1/resellers/{rid}", json={"name": "Norte 2", "status": "suspendido"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "suspendido"

    # endpoint de tarjeta
    resp = client.get(f"/api/v1/resellers/{rid}/card?server=demo")
    assert resp.status_code == 200
    assert resp.json()["host"]

    # borrar
    assert client.delete(f"/api/v1/resellers/{rid}").status_code == 204
    assert client.get(f"/api/v1/resellers/{rid}/card?server=demo").status_code == 404
    assert client.delete(f"/api/v1/resellers/{rid}").status_code == 404


def test_resellers_validation_api(client):
    assert client.post("/api/v1/resellers", json={"name": ""}).status_code == 422
    assert client.post(
        "/api/v1/resellers", json={"name": "x", "status": "volando"}
    ).status_code == 422


def test_reseller_card_cccam_falls_back_to_cccam_port(client):
    client.post(
        "/api/v1/resellers",
        json={"name": "Sur", "usernames": ["demo2"], "protocol": "cccam"},
    )
    data = client.get("/api/v1/resellers?server=demo").json()
    card = data["resellers"][0]["card"]
    assert card["protocol"] == "cccam"
    assert card["port"] == 12000  # primer puerto cccam del demo
    assert card["multi"] is False
    # sin password en el panel -> usa la real de ncam.user del mock
    assert card["password"] == "demo2"
