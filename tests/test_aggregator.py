"""Agregador multi-CAID sobre el backend de demostración."""
import asyncio

from app.adapters.mock_backend import MockBackend
from app.services.aggregator import ServerAggregator
from app.services.cache import TTLCache


def make_agg() -> ServerAggregator:
    return ServerAggregator(MockBackend(), TTLCache())


def test_caid_index_covers_all_demo_caids():
    idx = asyncio.run(make_agg().caid_index())
    by = {e.caid: e for e in idx}

    # CAIDs del lector emulador multi + constcw + emisiones activas
    for caid in (0x0500, 0x0604, 0x0B00, 0x1810, 0x0100, 0x0D00):
        assert caid in by, f"falta CAID {caid:04X}"

    viaccess = by[0x0500]
    assert viaccess.name == "Viaccess"
    assert viaccess.hex == "0500"
    # canales activos ahora (demo1 en Canal+ Cinema + proxy peer-ecm)
    assert any(c.chname == "Canal+ Cinema" for c in viaccess.channels)
    # lectores que la sirven (config + stats)
    assert "emu_multi_caid" in viaccess.readers
    assert "viaccess_card" in viaccess.readers
    # ECM acumulados desde readerstats
    assert viaccess.ecm_total > 0
    assert viaccess.ecm_avg > 0


def test_single_port_serves_multiple_caids():
    """15000@0500,1810,0604 -> las tres CAIDs aparecen con el puerto 15000."""
    idx = asyncio.run(make_agg().caid_index())
    by = {e.caid: e for e in idx}
    assert 15000 in by[0x0500].ports
    assert 15000 in by[0x1810].ports
    assert 15000 in by[0x0604].ports
    # y el 15001 solo con 0100
    assert 15001 in by[0x0100].ports
    assert 15001 not in by[0x0500].ports


def test_readers_bundle_joins_config_and_stats():
    bundle = asyncio.run(make_agg().readers_bundle())
    labels = {r["label"] for r in bundle["readers"]}
    assert {"emu_multi_caid", "constcw_local", "sky_irdeto"} <= labels
    assert "emu_multi_caid" in bundle["configs"][0]["label"] or any(
        c["label"] == "emu_multi_caid" for c in bundle["configs"]
    )
    stats = bundle["stats"]["emu_multi_caid"]
    assert stats["ecm_rows"], "las filas ECM deben viajar en el bundle"
    assert {row["caid"] for row in stats["ecm_rows"]} >= {0x0500, 0x1810, 0x0604}


def test_status_and_ports_shapes():
    agg = make_agg()
    status = asyncio.run(agg.status())
    assert status["clients"] and status["totals"]["total_cwok"]
    ports = asyncio.run(agg.ports())
    multi = [p for p in ports if p.port == 15000][0]
    assert len(multi.filters) == 3
