"""Parsers de ncam.conf (puertos multi-CAID) y ncam.server ([reader])."""
from app.domain.configparse import parse_port_table, parse_reader_blocks

NCAM_CONF = """
# comentario de línea
[newcamd]
port = 15000@0500:000000,1810:000000,0604:000001;15001@0100:000000
serverip = 0.0.0.0

[cccam]
port = 12000
"""

NCAM_SERVER = """
[reader]
label = emu_multi_caid
protocol = emu
caid = 0500,0604,0B00,1810,0100
group = 1,2

[reader]
label = constcw_local
protocol = constcw
caid = 0D00,0001
device = constant.cw
disabled = 0

[reader]
label = viejo
protocol = newcamd
caid = 1810
disabled = 1
"""


def test_multi_caid_on_a_single_port():
    """El requisito estrella: 3 CAIDs servidos desde UN solo puerto 15000."""
    ports = parse_port_table(NCAM_CONF)
    newcamd = [p for p in ports if p.protocol == "newcamd"]
    assert len(newcamd) == 2

    multi = newcamd[0]
    assert multi.port == 15000
    assert [f.caid for f in multi.filters] == [0x0500, 0x1810, 0x0604]
    assert multi.filters[2].providers == [0x000001]

    single = newcamd[1]
    assert single.port == 15001
    assert [f.caid for f in single.filters] == [0x0100]


def test_cccam_plain_port_has_no_filters():
    ports = parse_port_table(NCAM_CONF)
    cccam = [p for p in ports if p.protocol == "cccam"]
    assert len(cccam) == 1
    assert cccam[0].port == 12000
    assert cccam[0].filters == []


def test_providers_without_new_caid_stay_in_same_filter():
    ports = parse_port_table("[newcamd]\nport = 15000@0500:000000,000100\n")
    f = ports[0].filters
    assert len(f) == 1
    assert f[0].caid == 0x0500
    assert f[0].providers == [0x000000, 0x000100]


def test_des_key_segment():
    ports = parse_port_table("[newcamd]\nport = 15002{0123456789ABCDEF}@0500:000000\n")
    assert ports[0].port == 15002
    assert ports[0].des_key == "0123456789ABCDEF"


def test_caid_shorthand_without_colon():
    ports = parse_port_table("[newcamd]\nport = 15000@0500\n")
    assert ports[0].filters[0].caid == 0x0500


def test_comments_are_ignored():
    ports = parse_port_table("# [newcamd]\n; port = 1\n[cccam]\nport = 12000 # commentario\n")
    assert len(ports) == 1
    assert ports[0].port == 12000


def test_reader_blocks():
    readers = parse_reader_blocks(NCAM_SERVER)
    assert [r.label for r in readers] == ["emu_multi_caid", "constcw_local", "viejo"]

    emu = readers[0]
    assert emu.caids == [0x0500, 0x0604, 0x0B00, 0x1810, 0x0100]
    assert emu.protocol == "emu"
    assert emu.enabled is True

    assert readers[1].enabled is True
    assert readers[2].enabled is False  # disabled = 1
