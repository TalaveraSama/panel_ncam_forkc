"""Parsers puros de archivos de configuración de NCam.

ncam.conf  -> tabla de puertos (multi-CAID en un solo puerto)
ncam.server -> bloques [reader]

La sintaxis de puertos se refleja fielmente a chk_port_tab() de
ncam-conf-chk.c: cada segmento separado por ';' es un puerto
`puerto[{DES key}]@CAID[:provid][,provid]...`; un token con ':' después
del '@' inicia un filtro CAID nuevo (así se logra multi-CAID en un
solo puerto: `15000@0500:000000,1810:000000,0604:000000`), y los tokens
sin ':' son providers adicionales del filtro actual.
"""
from __future__ import annotations

import re

from .caid import parse_caid_list
from .models import PortEntry, PortFilter, ReaderConfig

# Secciones que definen una tabla de puertos y su protocolo normalizado.
_PORT_SECTIONS = {
    "newcamd": "newcamd",
    "cccam": "cccam",
    "radegast": "radegast",
    "gbox": "gbox",
    "camd35": "camd35",
    "camd35tcp": "camd35",
    "cs378x": "camd35",
    "camd33": "camd33",
}

_SEGMENT_RE = re.compile(r"^(\d+)(?:\{([0-9A-Fa-f]+)\})?(?:@(.+))?$")


def _clean_lines(text: str):
    """Itera líneas útiles: recorta comentarios '#' y ';' de línea completa."""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if "#" in line:
            line = line.split("#", 1)[0].rstrip()
        if line:
            yield line


def _hex(token: str, default: int | None = None) -> int | None:
    tok = token.strip()
    if not tok:
        return default
    try:
        return int(tok, 16)
    except ValueError:
        return default


def _parse_segments(protocol: str, value: str) -> list[PortEntry]:
    entries: list[PortEntry] = []
    for seg in value.split(";"):
        seg = seg.strip()
        if not seg:
            continue
        m = _SEGMENT_RE.match(seg)
        if not m:
            continue
        port = int(m.group(1))
        des_key = m.group(2)
        rest = m.group(3)
        filters: list[PortFilter] = []
        if rest:
            for tok in (t.strip() for t in rest.split(",")):
                if not tok:
                    continue
                if ":" in tok:
                    caid_txt, _, prov_txt = tok.partition(":")
                    filters.append(
                        PortFilter(
                            caid=_hex(caid_txt),
                            providers=[_hex(prov_txt, 0)] if prov_txt.strip() else [],
                        )
                    )
                elif not filters:
                    # Primera sin ':': la sintaxis documentada es @CAID
                    # (ncam.conf.txt: `port[{key}]@CAID[:provid]...`).
                    if len(tok) <= 4:
                        filters.append(PortFilter(caid=_hex(tok), providers=[]))
                    else:
                        filters.append(PortFilter(caid=None, providers=[_hex(tok, 0)]))
                else:
                    filters[-1].providers.append(_hex(tok, 0))
        entries.append(PortEntry(protocol=protocol, port=port, des_key=des_key, filters=filters))
    return entries


def parse_port_table(text: str) -> list[PortEntry]:
    """Extrae la tabla de puertos de un ncam.conf (multi-CAID por puerto)."""
    out: list[PortEntry] = []
    section = ""
    for line in _clean_lines(text):
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if "=" not in line:
            continue
        key, _, val = line.partition("=")
        if key.strip().lower() != "port":
            continue
        protocol = _PORT_SECTIONS.get(section)
        if protocol:
            out.extend(_parse_segments(protocol, val.strip()))
    return out


def _build_reader(block: dict[str, str]) -> ReaderConfig:
    return ReaderConfig(
        label=block.get("label", "").strip(),
        caids=parse_caid_list(block.get("caid", "")),
        protocol=block.get("protocol", "").strip(),
        device=block.get("device", "").strip(),
        group=block.get("group", "").strip(),
        enabled=block.get("disabled", "0").strip().lower() not in ("1", "true", "yes"),
    )


def parse_reader_blocks(text: str) -> list[ReaderConfig]:
    """Extrae los bloques [reader] de un ncam.server."""
    out: list[ReaderConfig] = []
    block: dict[str, str] | None = None
    for line in _clean_lines(text):
        if line.startswith("[") and line.endswith("]"):
            if block is not None:
                out.append(_build_reader(block))
                block = None
            if line[1:-1].strip().lower() == "reader":
                block = {}
            continue
        if block is None or "=" not in line:
            continue
        key, _, val = line.partition("=")
        block[key.strip().lower()] = val.strip()
    if block is not None:
        out.append(_build_reader(block))
    return out


def parse_user_blocks(text: str) -> list[dict]:
    """Extrae las cuentas de un ncam.user.

    NCam escribe bloques ``[account]`` con claves ``user``/``pwd`` (ver
    ncam-config-account.c); los ficheros antiguos/OCR usan ``[user]`` con
    ``username``/``password``. Se aceptan ambos formatos.

    Devuelve dicts con claves: username, password, group, disabled, caids.
    """
    out: list[dict] = []
    block: dict[str, str] | None = None

    def flush() -> None:
        if block is None:
            return
        username = (block.get("username") or block.get("user") or "").strip()
        password = block.get("password") or block.get("pwd") or ""
        if not username:
            return
        out.append(
            {
                "username": username,
                "password": password,
                "group": (block.get("group") or "").strip(),
                "disabled": (block.get("disabled") or "0").strip().lower()
                in ("1", "true", "yes"),
                "caids": (block.get("caid") or "").strip(),
            }
        )

    for line in _clean_lines(text):
        if line.startswith("[") and line.endswith("]"):
            flush()
            section = line[1:-1].strip().lower()
            block = {} if section in ("user", "account") else None
            continue
        if block is None or "=" not in line:
            continue
        key, _, val = line.partition("=")
        block[key.strip().lower()] = val.strip()
    flush()
    return out
