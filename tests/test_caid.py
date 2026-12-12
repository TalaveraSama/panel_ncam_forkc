"""Diccionario CAID: hex, nombres y parser de listas."""
from app.domain.caid import caid_hex, caid_name, parse_caid_list


def test_caid_hex_padding():
    assert caid_hex(0x500) == "0500"
    assert caid_hex(0x0B00) == "0B00"
    assert caid_hex(None) == ""


def test_exact_names_from_ncam_source():
    # module-emulator.c / reader-*.c
    assert caid_name(0x0500) == "Viaccess"
    assert caid_name(0x0E00) == "PowerVu"
    assert caid_name(0x1801) == "Nagravision"
    assert caid_name(0x2610) == "BISS2"
    assert caid_name(0x4AEE) == "Bulcrypt"
    assert caid_name(0x4AE0) == "DRE"
    assert caid_name(0x5501) == "Griffin"
    assert caid_name(0x0001) == "BISS"


def test_high_byte_families():
    # familias documentadas en cardlist.c / lectores (byte alto inequívoco)
    assert caid_name(0x0903) == "VideoGuard"
    assert caid_name(0x0B01) == "Conax"
    assert caid_name(0x1702) == "Betacrypt"
    assert caid_name(0x1838) == "Nagravision"
    assert caid_name(0x0610) == "Irdeto"


def test_unknown_caid_falls_back_to_hex():
    assert caid_name(0x1234) == "CAID 1234"


def test_parse_caid_list():
    assert parse_caid_list("0500,0x0604;0B00") == [0x0500, 0x0604, 0x0B00]
    assert parse_caid_list("0500, 0500") == [0x0500]  # dedupe
    assert parse_caid_list("") == []
    assert parse_caid_list("zz,0500") == [0x0500]
