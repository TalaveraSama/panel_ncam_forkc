"""Diccionario CAID -> nombre, basado en el código real de NCam.

Fuentes consultadas en fairbird/NCam (commit 6e955fc):

- module-emulator.c  -> emu_add_entitlement(): CAIDs estáticas del emulador
      ViKeys 0x0500 | PowervuKeys 0x0E00 | TandbergKeys 0x1010 | NagraKeys 0x1801
      Biss2Keys 0x2610 | OmnicryptKeys 0x00FF | Irdeto/Cw: provider >> 8
- reader-*.c         -> struct .caids de cada lector (CAIDs completas 4 hex)
      dre {4AE0,4AE1,7BE0,7BE1,2710} | dre-cas {4AE1} | bulcrypt {5581,4AEE}
      griffin {5501..551A} | dgcrypt {4AB0,4ABF} | streamguard {4AD2,4AD3}
      tongfang {4A02} | jet {4A30}
- cardlist.c         -> comentarios ATR: "Nagra + Betacrypt 0x17" (familia 0x17xx)
- ncam.conf.txt      -> sintaxis de puertos newcamd multi-CAID

Los entries de UN byte en .caids de los lectores (0x01, 0x05, 0x06, 0x09,
0x0B, 0x0D, 0x17, 0x18) son IDs de sistema; se usan como fallback por byte
alto solo cuando la familia es inequívoca.
"""
from __future__ import annotations

# CAIDs exactas (emulador + lectores con CAID completa + familias clásicas).
_EXACT: dict[int, str] = {
    0x0001: "BISS",
    0x00FF: "Omnicrypt",
    0x0100: "Seca",
    0x0101: "Seca2",
    0x0500: "Viaccess",
    0x0501: "Viaccess2",
    0x0600: "Irdeto",
    0x0601: "Irdeto2",
    0x0602: "Irdeto3",
    0x0604: "Irdeto",
    0x0900: "VideoGuard",
    0x0901: "VideoGuard2",
    0x0902: "VideoGuard3",
    0x0907: "VideoGuard",
    0x0B00: "Conax",
    0x0D00: "Cryptoworks",
    0x0D01: "Cryptoworks2",
    0x0E00: "PowerVu",
    0x1010: "Tandberg",
    0x1101: "Nagravision",
    0x1701: "Betacrypt",
    0x1702: "Betacrypt",
    0x1801: "Nagravision",
    0x1810: "Nagravision",
    0x1830: "Nagravision",
    0x1831: "Nagravision",
    0x1833: "Nagravision",
    0x1834: "Nagravision",
    0x1835: "Nagravision",
    0x1836: "Nagravision",
    0x1837: "Nagravision",
    0x1838: "Nagravision",
    0x2610: "BISS2",
    0x4A02: "Tongfang",
    0x4A30: "Jet",
    0x4AB0: "DGcrypt",
    0x4ABF: "DGcrypt",
    0x4AD2: "StreamGuard",
    0x4AD3: "StreamGuard",
    0x4AE0: "DRE",
    0x4AE1: "DRE",
    0x4AEE: "Bulcrypt",
    0x5501: "Griffin",
    0x5502: "Griffin",
    0x5504: "Griffin",
    0x5506: "Griffin",
    0x5508: "Griffin",
    0x5509: "Griffin",
    0x550E: "Griffin",
    0x5511: "Griffin",
    0x551A: "Griffin",
    0x5581: "Bulcrypt",
    0x7BE0: "DRE",
    0x7BE1: "DRE",
    0x2710: "DRE",
}

# Familias por byte alto (solo si es inequívoco en el código de NCam).
_HIGH: dict[int, str] = {
    0x01: "Seca",
    0x05: "Viaccess",
    0x06: "Irdeto",
    0x09: "VideoGuard",
    0x0B: "Conax",
    0x0D: "Cryptoworks",
    0x17: "Betacrypt",
    0x18: "Nagravision",
    0x7B: "DRE",
}


def caid_hex(caid: int | None) -> str:
    """CAID como 4 dígitos hex en mayúsculas ('0500')."""
    if caid is None:
        return ""
    return f"{int(caid) & 0xFFFF:04X}"


def caid_name(caid: int) -> str:
    """Nombre legible de una CAID; si se desconoce, 'CAID XXXX'."""
    caid = int(caid) & 0xFFFF
    name = _EXACT.get(caid)
    if name:
        return name
    name = _HIGH.get(caid >> 8)
    if name:
        return name
    return f"CAID {caid_hex(caid)}"


def parse_caid_list(text: str) -> list[int]:
    """Parsea listas de CAID de config de NCam: '0500,0x0604;0B00'."""
    out: list[int] = []
    for chunk in text.replace(";", ",").replace(" ", ",").split(","):
        tok = chunk.strip().lower().removeprefix("0x")
        if not tok:
            continue
        try:
            val = int(tok, 16) & 0xFFFF
        except ValueError:
            continue
        if val not in out:
            out.append(val)
    return out
