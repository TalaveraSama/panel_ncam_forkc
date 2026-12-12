"""API completa del panel sobre el backend demo (modo demo)."""
import base64

from fastapi.testclient import TestClient

from app.adapters.ncam_client import _b64_or_raw, _hex
from app.config import PanelConfig
from app.main import create_app


def client() -> TestClient:
    return TestClient(create_app(PanelConfig(demo=True)))


def test_health_lists_demo_server():
    data = client().get("/api/v1/health").json()
    assert data["panel"]["ok"] is True
    assert data["default"] == "demo"
    demo = [s for s in data["servers"] if s["id"] == "demo"][0]
    assert demo["ok"] is True
    assert demo["demo"] is True


def test_status_endpoint():
    data = client().get("/api/v1/status").json()
    assert data["version"]
    assert data["totals"]["total_cwok"]
    assert any(c["caid"] == 0x0500 for c in data["clients"])


def test_caids_endpoint_multi_caid():
    data = client().get("/api/v1/caids").json()
    by = {e["caid"]: e for e in data["caids"]}
    assert 0x0500 in by and by[0x0500]["name"] == "Viaccess"
    assert by[0x0500]["channels"], "debe incluir canales activos"
    # multi-CAID en un solo puerto: 15000 asociado a tres CAIDs
    assert 15000 in by[0x0500]["ports"]
    assert 15000 in by[0x1810]["ports"]
    assert 15000 in by[0x0604]["ports"]


def test_ports_endpoint():
    data = client().get("/api/v1/ports").json()
    multi = [p for p in data["ports"] if p["port"] == 15000][0]
    assert multi["protocol"] == "newcamd"
    assert len(multi["filters"]) == 3


def test_readers_bundle():
    data = client().get("/api/v1/readers").json()
    assert len(data["readers"]) >= 4
    assert "emu_multi_caid" in data["stats"]
    assert any(c["label"] == "emu_multi_caid" for c in data["configs"])


def test_users_endpoint():
    data = client().get("/api/v1/users").json()
    assert any(u["name"] == "demo1" for u in data["users"])


def test_log_endpoint_incremental():
    c = client()
    first = c.get("/api/v1/log", params={"lastid": 0}).json()["lines"]
    assert len(first) >= 10
    last = max(ln["id"] for ln in first)
    again = c.get("/api/v1/log", params={"lastid": last}).json()["lines"]
    assert again == []


def test_entitlements_requires_label():
    resp = client().get("/api/v1/entitlements")
    assert resp.status_code == 400
    resp = client().get("/api/v1/entitlements", params={"label": "constcw_local"})
    assert resp.status_code == 200
    assert resp.json()["entitlements"]


def test_unknown_server_is_404():
    resp = client().get("/api/v1/status", params={"server": "no-existe"})
    assert resp.status_code == 404


def test_spa_is_served_on_same_port():
    c = client()
    index = c.get("/")
    assert index.status_code == 200
    assert "NCam" in index.text
    assert index.headers["content-type"].startswith("text/html")
    assert c.get("/styles.css").status_code == 200
    assert c.get("/app.js").status_code == 200


def test_client_helpers():
    assert _hex("0500") == 0x0500
    assert _hex("0x0B00") == 0x0B00
    assert _hex("") is None
    raw = "2026/12/12 (main) mensaje de prueba"
    assert _b64_or_raw(base64.b64encode(raw.encode()).decode()) == raw
    assert _b64_or_raw("!!no-base64!!") == "!!no-base64!!"
