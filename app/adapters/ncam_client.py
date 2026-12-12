"""Adaptador real: habla con el webif/API de un NCam en ejecución.

Endpoints usados (verificados contra NCam git6e955fc con `apicall=2` JSON):

  GET /ncamapi.json?part=status        -> estado + totals + clientes
  GET /ncamapi.json?part=readerlist    -> lectores
  GET /ncamapi.xml?part=userstats      -> usuarios con el nombre en claro
                                          (el JSON solo trae usermd5 = md5)
  GET /ncamapi.json?part=userconfig    -> guardar cuenta (action=Save)
  GET /ncamapi.json?part=userstats     -> action=delete/enable/disable
  GET /ncamapi.json?part=entitlement   -> entitlements (vacío para claves emu:
                                          la rama item->isKey escribe solo HTML)
  GET /ncamapi.xml?part=readerstats    -> SIEMPRE XML (etiquetas <ecm>/<emm>)
  GET /logpoll.html?lastid=N           -> JSON con lineas en base64
  GET /ncamapi.xml?part=files&file=X   -> XML con CDATA (ncam.conf/ncam.server)

Particularidades documentadas en el análisis del código:
- Los campos hex (caid/provid/srvid) vienen como strings "%04X"/"%06X".
- name_enc/label_enc son JSON-encoded (comillas incluidas).
- Los clientes HTTP no traen usuario en userstats (usermd5 = md5("")).
"""
from __future__ import annotations

import base64
import json
import xml.etree.ElementTree as ET
from typing import Any

import httpx

from ..config import ServerConfig
from ..domain.configparse import (
    parse_port_table,
    parse_reader_blocks,
    parse_user_blocks,
)
from ..domain.models import (
    EcmRow,
    Entitlement,
    LogLine,
    PortEntry,
    ReaderConfig,
    ReaderInfo,
    ReaderStats,
    UserInfo,
)
from ..ports.ncam_backend import BackendError, UserNotFoundError
from .digest import NcamDigestAuth


def _hex(value: Any) -> int | None:
    """'0500'/'0x0500'/500 -> int; ''/None -> None. Los campos CAID de NCam
    son hex siempre, así que int(s, 16) es correcto incluso sin prefijo."""
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip(), 16)
    except ValueError:
        return None


def _int(value: Any, default: int = 0) -> int:
    """Entero decimal tolerante ('240' -> 240)."""
    if value is None or value == "":
        return default
    try:
        return int(str(value).strip())
    except ValueError:
        return default


def _num(value: Any) -> Any:
    """Convierte strings numéricos de stats a int/float; el resto se queda."""
    if not isinstance(value, str):
        return value
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        return value


def _json_str(value: Any) -> str:
    """Descodifica campos JSON-encoded de NCam (name_enc, label_enc)."""
    if value is None:
        return ""
    if not isinstance(value, str):
        return str(value)
    try:
        decoded = json.loads(value)
    except (json.JSONDecodeError, ValueError):
        return value
    return decoded if isinstance(decoded, str) else value


def _b64_or_raw(value: str) -> str:
    """logpoll codifica cada línea en base64; si no lo está, se queda igual."""
    if not value:
        return ""
    try:
        raw = base64.b64decode(value, validate=True)
        return raw.decode("utf-8", "replace")
    except ValueError:
        # binascii.Error (subclase de ValueError) o utf-8 inválido: no era
        # base64, se devuelve tal cual.
        return value


class NcamClientBackend:
    """Implementación de NcamBackend contra un NCam real (Digest + JSON/XML)."""

    demo = False

    def __init__(self, cfg: ServerConfig, timeout: float = 8.0) -> None:
        self.id = cfg.id
        self.name = cfg.name
        self.base_url = cfg.base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            auth=NcamDigestAuth(cfg.username, cfg.password),
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
            headers={"User-Agent": "panel-ncam/1.0"},
        )

    # ------------------------------------------------------------ HTTP ---

    async def _get_text(self, path: str, params: dict) -> str:
        try:
            resp = await self._client.get(path, params=params)
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise BackendError(f"HTTP {exc.response.status_code} en {path}") from exc
        except httpx.HTTPError as exc:
            raise BackendError(f"sin conexión con {self.base_url}") from exc
        return resp.text

    async def _get_json(self, path: str, params: dict) -> dict:
        text = await self._get_text(path, params)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise BackendError(f"respuesta no JSON desde {path}") from exc
        if not isinstance(data, dict):
            raise BackendError(f"respuesta JSON inesperada desde {path}")
        return data

    async def _ncam_part(self, part: str, **params: Any) -> dict:
        query = {"part": part}
        query.update({k: v for k, v in params.items() if v is not None})
        data = await self._get_json("/ncamapi.json", query)
        ncam = data.get("ncam")
        return ncam if isinstance(ncam, dict) else data

    async def _file_text(self, filename: str) -> str:
        text = await self._get_text(
            "/ncamapi.xml", {"part": "files", "file": filename}
        )
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise BackendError(f"XML inválido al leer {filename}") from exc
        node = root.find("file")
        return (node.text or "") if node is not None else ""

    # -------------------------------------------------------- contrato ---

    async def health(self) -> dict:
        try:
            ncam = await self._ncam_part("status")
            return {
                "ok": True,
                "version": ncam.get("version", ""),
                "revision": ncam.get("revision", ""),
                "uptime": ncam.get("uptime", ""),
                "error": None,
            }
        except BackendError as exc:
            return {
                "ok": False,
                "version": "",
                "revision": "",
                "uptime": "",
                "error": str(exc),
            }
        except Exception as exc:  # noqa: BLE001 - health nunca debe lanzar
            return {
                "ok": False,
                "version": "",
                "revision": "",
                "uptime": "",
                "error": type(exc).__name__,
            }

    async def status(self) -> dict:
        ncam = await self._ncam_part("status")
        st = ncam.get("status") or {}
        clients = []
        for c in st.get("client") or []:
            if not isinstance(c, dict):
                continue
            req = c.get("request") or {}
            conn = c.get("connection") or {}
            times = c.get("times") or {}
            clients.append(
                {
                    "type": c.get("type", ""),
                    "name": _json_str(c.get("name_enc")),
                    "protocol": c.get("protocol", ""),
                    "caid": _hex(req.get("caid")),
                    "provid": _hex(req.get("provid")),
                    "srvid": _hex(req.get("srvid")),
                    "chname": req.get("chname", "") or "",
                    "chprovider": req.get("chprovider", "") or "",
                    "answered": req.get("answered", "") or "",
                    "ecmtime": str(req.get("ecmtime", "") or ""),
                    "ip": conn.get("ip", "") or "",
                    "port": _int(conn.get("port")) or None,
                    "status": conn.get("status", "") or "",
                    "login": times.get("loginfmt", "") or str(times.get("login", "") or ""),
                    "idle": str(times.get("idle", "") or ""),
                    "online": str(times.get("online", "") or ""),
                }
            )
        return {
            "version": ncam.get("version", ""),
            "revision": ncam.get("revision", ""),
            "build": ncam.get("build", ""),
            "uptime": ncam.get("uptime", ""),
            "runtime": ncam.get("runtime", ""),
            "curdate": ncam.get("curdate", ""),
            "curtime": ncam.get("curtime", ""),
            "totals": ncam.get("totals") or {},
            "sysinfo": ncam.get("sysinfo") or {},
            "clients": clients,
        }

    async def readers(self) -> list[ReaderInfo]:
        ncam = await self._ncam_part("readerlist")
        out: list[ReaderInfo] = []
        for r in ncam.get("readers") or []:
            if not isinstance(r, dict):
                continue
            stats_raw = r.get("stats") or {}
            out.append(
                ReaderInfo(
                    label=_json_str(r.get("label_enc", r.get("label"))),
                    status=str(r.get("status", "") or ""),
                    protocol=str(r.get("protocol", "") or ""),
                    ip=str(r.get("ip", "") or ""),
                    enabled=str(r.get("enabled", "1")).lower() in ("1", "true"),
                    stats={k: _num(v) for k, v in stats_raw.items()},
                )
            )
        return out

    async def _user_names(self) -> set[str]:
        """Usernames reales desde el XML de userstats (atributo ``name``).

        El JSON de userstats solo publica ``usermd5`` (= ``id_``+md5(nombre)),
        así que para gestionar usuarios (crear/borrar/verificar) se usa XML.
        """
        text = await self._get_text("/ncamapi.xml", {"part": "userstats"})
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise BackendError("userstats XML inválido") from exc
        names: set[str] = set()
        for u in root.iter("user"):
            name = u.get("name")
            if name:
                names.add(name)
        return names

    async def users(self) -> list[UserInfo]:
        text = await self._get_text("/ncamapi.xml", {"part": "userstats"})
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise BackendError("userstats XML inválido") from exc
        out: list[UserInfo] = []
        for u in root.iter("user"):
            stats_el = u.find("stats")
            stats_raw: dict[str, str] = {}
            if stats_el is not None:
                for child in stats_el:
                    stats_raw[child.tag] = child.text or ""
            out.append(
                UserInfo(
                    usermd5="",
                    name=u.get("name", "") or "",
                    status=u.get("status", "") or "",
                    protocol=u.get("protocol", "") or "",
                    ip=u.get("ip", "") or "",
                    port=None,
                    stats={k: _num(v) for k, v in stats_raw.items()},
                )
            )
        return out

    # ------------------------------------------------ gestión de usuarios ---

    _USER_ERROR_MARKERS = (
        "Write Config failed",
        "readonly mode",
        "user not exist",
        "specified user doesn't exist",
    )

    async def _webif_op(self, query: dict) -> None:
        """Ejecuta una operación de escritura del webif y caza sus errores.

        La respuesta de ``userconfig``/``userstats`` con acción no es JSON
        estable (plantillas), así que se comprueban los mensajes de error
        conocidos y la confirmación se hace después contra la lista XML.
        """
        text = await self._get_text("/ncamapi.json", query)
        for marker in self._USER_ERROR_MARKERS:
            if marker in text:
                raise BackendError(f"NCam rechazó la operación ({marker})")

    async def create_user(
        self, username: str, password: str, group: str = "1", caids: str = ""
    ) -> None:
        if username in await self._user_names():
            raise BackendError(f"el usuario ya existe: {username}")
        query: dict = {
            "part": "userconfig",
            "action": "Save",
            "user": username,
            "pwd": password,
            "group": group or "1",
            # Las cuentas nuevas nacen deshabilitadas en NCam; se pide
            # explícitamente habilitarlas para que la línea sirva ya.
            "disabled": "0",
        }
        if caids:
            query["caid"] = caids
        await self._webif_op(query)
        if username not in await self._user_names():
            raise BackendError("NCam no confirmó la creación del usuario")

    async def update_user(
        self,
        username: str,
        password: str | None = None,
        group: str | None = None,
        caids: str | None = None,
    ) -> None:
        if username not in await self._user_names():
            raise UserNotFoundError(f"usuario no existe: {username}")
        query: dict = {"part": "userconfig", "action": "Save", "user": username}
        if password:
            query["pwd"] = password
        if group:
            query["group"] = group
        if caids is not None:
            # cadena vacía = sin restricción de CAID (todas las del grupo)
            query["caid"] = caids
        if len(query) == 3:
            return  # nada que actualizar
        await self._webif_op(query)
        if username not in await self._user_names():
            raise BackendError("NCam perdió el usuario tras guardar")

    async def delete_user(self, username: str) -> None:
        if username not in await self._user_names():
            raise UserNotFoundError(f"usuario no existe: {username}")
        await self._webif_op(
            {"part": "userstats", "action": "delete", "user": username}
        )
        if username in await self._user_names():
            raise BackendError("NCam no confirmó el borrado del usuario")

    async def set_user_enabled(self, username: str, enabled: bool) -> None:
        if username not in await self._user_names():
            raise UserNotFoundError(f"usuario no existe: {username}")
        action = "enable" if enabled else "disable"
        await self._webif_op(
            {"part": "userstats", "action": action, "user": username}
        )

    async def entitlements(self, label: str) -> list[Entitlement]:
        ncam = await self._ncam_part("entitlement", label=label)
        out: list[Entitlement] = []
        for e in ncam.get("entitlements") or []:
            if not isinstance(e, dict):
                continue
            out.append(
                Entitlement(
                    type=str(e.get("type", "") or ""),
                    caid=_hex(e.get("caid")),
                    provid=_hex(e.get("provid")),
                    id=str(e.get("id", "") or ""),
                    name=str(e.get("name", "") or ""),
                    start=str(e.get("startDate", "") or ""),
                    expire=str(e.get("expireDate", "") or ""),
                    reader=label,
                )
            )
        return out

    async def reader_stats(self, label: str) -> ReaderStats:
        text = await self._get_text(
            "/ncamapi.xml", {"part": "readerstats", "label": label}
        )
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise BackendError(f"readerstats inválido para {label}") from exc
        rdr = root.find("reader")
        if rdr is None:
            raise BackendError(f"lector no encontrado: {label}")

        stats = ReaderStats(
            label=rdr.get("label", label),
            status=rdr.get("status", ""),
            caid=_hex(rdr.get("caid")),
        )
        emm = rdr.find("emmstats")
        if emm is not None:
            rows = []
            for e in emm.findall("emm"):
                rows.append(
                    {
                        "type": e.get("type", ""),
                        "result": e.get("result", ""),
                        "count": _int(e.text),
                    }
                )
            stats.emm = {
                "written": _int(emm.get("totalwritten")),
                "skipped": _int(emm.get("totalskipped")),
                "blocked": _int(emm.get("totalblocked")),
                "error": _int(emm.get("totalerror")),
                "rows": rows,
            }
        ecs = rdr.find("ecmstats")
        if ecs is not None:
            stats.ecm_count = _int(ecs.get("count"))
            stats.ecm_total = _int(ecs.get("totalecm"))
            for e in ecs.findall("ecm"):
                stats.ecm_rows.append(
                    EcmRow(
                        caid=_hex(e.get("caid")),
                        provid=_hex(e.get("provid")),
                        srvid=_hex(e.get("srvid")),
                        channel=e.get("channelname", "") or "",
                        avgtime=_int(e.get("avgtime")),
                        lasttime=_int(e.get("lasttime")),
                        rc=_int(e.get("rc"), -1),
                        rcs=e.get("rcs", "") or "",
                        count=_int(e.text),
                        last=e.get("lastrequest", "") or "",
                    )
                )
        return stats

    async def log(self, lastid: int) -> list[LogLine]:
        ncam = await self._get_json("/logpoll.html", {"lastid": lastid})
        inner = ncam.get("ncam")
        if isinstance(inner, dict):
            ncam = inner
        out: list[LogLine] = []
        for line in ncam.get("lines") or []:
            if not isinstance(line, dict):
                continue
            out.append(
                LogLine(
                    id=_int(line.get("id")),
                    usr=str(line.get("usr", "") or ""),
                    text=_b64_or_raw(str(line.get("line", "") or "")),
                )
            )
        return out

    async def port_map(self) -> list[PortEntry]:
        try:
            text = await self._file_text("ncam.conf")
        except BackendError:
            return []
        return parse_port_table(text)

    async def reader_configs(self) -> list[ReaderConfig]:
        try:
            text = await self._file_text("ncam.server")
        except BackendError:
            return []
        return parse_reader_blocks(text)

    async def user_accounts(self) -> list[dict]:
        try:
            text = await self._file_text("ncam.user")
        except BackendError:
            return []
        return parse_user_blocks(text)

    async def aclose(self) -> None:
        await self._client.aclose()
