"""Modelos de dominio del panel (normalizados desde la API de NCam)."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class Tolerant(BaseModel):
    """Modelo tolerante a campos extra (la API de NCam evoluciona)."""

    model_config = ConfigDict(extra="allow")


# ---------------------------------------------------------------- estado ---


class ClientChannel(Tolerant):
    """Cliente conectado visto en status.client (emisor/monitor/proxy/lector)."""

    type: str = ""  # c=usuario m=monitor p=proxy r=lector h=http
    name: str = ""
    protocol: str = ""
    caid: int | None = None
    provid: int | None = None
    srvid: int | None = None
    chname: str = ""
    chprovider: str = ""
    answered: str = ""
    ecmtime: str = ""
    ip: str = ""
    port: int | None = None
    status: str = ""
    login: str = ""
    idle: str = ""
    online: str = ""


# -------------------------------------------------------------- lectores ---


class ReaderInfo(Tolerant):
    label: str
    status: str = ""
    protocol: str = ""
    ip: str = ""
    enabled: bool = True
    stats: dict = {}


class EcmRow(Tolerant):
    """Fila <ecm> de readerstats (XML de NCam)."""

    caid: int | None = None
    provid: int | None = None
    srvid: int | None = None
    channel: str = ""
    avgtime: int = 0
    lasttime: int = 0
    rc: int = -1
    rcs: str = ""
    count: int = 0
    last: str = ""


class ReaderStats(Tolerant):
    label: str
    status: str = ""
    caid: int | None = None
    ecm_count: int = 0
    ecm_total: int = 0
    emm: dict = {}
    ecm_rows: list[EcmRow] = []


class ReaderConfig(Tolerant):
    """Bloque [reader] de ncam.server."""

    label: str
    caids: list[int] = []
    protocol: str = ""
    device: str = ""
    group: str = ""
    enabled: bool = True


# ------------------------------------------------------------- usuarios ---


class UserInfo(Tolerant):
    """Entrada de userstats. NCam no publica el nombre aquí (solo usermd5)."""

    usermd5: str = ""
    name: str = ""
    status: str = ""
    protocol: str = ""
    ip: str = ""
    port: int | None = None
    stats: dict = {}


class Entitlement(Tolerant):
    type: str = ""
    caid: int | None = None
    provid: int | None = None
    id: str = ""
    name: str = ""
    start: str = ""
    expire: str = ""
    reader: str = ""
    is_key: bool = False


# --------------------------------------------------------------- puertos ---


class PortFilter(Tolerant):
    """Un filtro CAID[:provid...] dentro de un puerto newcamd."""

    caid: int | None = None
    providers: list[int] = []


class PortEntry(Tolerant):
    """Puerto servido por NCam (newcamd/cccam/...) con sus filtros CAID."""

    protocol: str
    port: int
    des_key: str | None = None
    filters: list[PortFilter] = []


# ----------------------------------------------------------- multi-CAID ---


class CaidChannel(Tolerant):
    client: str = ""
    type: str = ""
    caid: int = 0
    provid: int | None = None
    srvid: int | None = None
    chname: str = ""
    answered: str = ""
    ecmtime: str = ""


class CaidEntry(Tolerant):
    """Índice multi-CAID agregado: qué CAID está vivo, dónde y en qué puerto."""

    caid: int
    hex: str
    name: str
    channels: list[CaidChannel] = []
    readers: list[str] = []
    ports: list[int] = []
    entitlements: int = 0
    ecm_ok: int = 0
    ecm_total: int = 0
    ecm_avg: int = 0


# ------------------------------------------------------------------ log ---


class LogLine(BaseModel):
    id: int
    usr: str = ""
    text: str = ""
