"""Servicio de resellers: CRUD + enriquecimiento en vivo + tarjeta de
conexión presentable.

Flujo de la lista enriquecida (todo cacheado, sin golpear NCam dos veces):

    store.list()          -> resellers del panel (resellers.json)
    status()              -> líneas ahora (clients.name ∈ usernames)
    users()               -> stats CW por usuario (join por md5)
    port_map()            -> puertos/protocolos del servidor
    caid_index()          -> CAIDs servidas con nombre
    user_accounts()       -> grupo y contraseña real de ncam.user

La tarjeta de conexión usa, por este orden de precedencia:
    host   = presentation.public_host || host(base_url)
    puerto = reseller.port || primer puerto del protocolo en ncam.conf
    CAIDs  = reseller.caids (si las hay) || todas las servidas
    pass   = reseller.password || password real de ncam.user
"""
from __future__ import annotations

import asyncio
from urllib.parse import urlparse

from ..domain.caid import caid_hex, caid_name
from ..domain.models import UserInfo
from ..domain.reseller import Reseller, ResellerInput, ResellerStore, usermd5
from ..ports.ncam_backend import NcamBackend
from ..services.aggregator import ServerAggregator
from ..services.cache import TTLCache

RC_OK = {0, 1, 2, 3}


def _host_from(base_url: str) -> str:
    try:
        return urlparse(base_url).hostname or base_url
    except Exception:  # noqa: BLE001
        return base_url


class ResellerService:
    def __init__(
        self,
        backend: NcamBackend,
        cache: TTLCache,
        store: ResellerStore,
        presentation=None,
    ) -> None:
        self.backend = backend
        self.cache = cache
        self.store = store
        self.agg = ServerAggregator(backend, cache)
        self.presentation = presentation

    # -------------------------------------------------------- fuentes ---

    async def _all(self):
        status, users, ports, caidx, accounts = await asyncio.gather(
            self.agg.status(),
            self.agg.users(),
            self.agg.ports(),
            self.agg.caid_index(),
            self.backend.user_accounts(),
        )
        return status, users, ports, caidx, accounts

    def _lines_for(self, status: dict, usernames: set[str]) -> list[dict]:
        if not usernames:
            return []
        out = []
        for c in status.get("clients", []):
            if (c.get("name") or "") in usernames:
                out.append(c)
        return out

    def _cw_for(self, users: list[UserInfo], usernames: set[str]) -> dict | None:
        """Estadísticas CW agregadas de las cuentas del reseller.

        userstats no trae el nombre: se une con md5(username) contra
        usermd5 (id_ + md5). En el backend demo los usuarios sí traen
        name, así que también se prueba por nombre.
        """
        if not usernames:
            return None
        wanted = {usermd5(u) for u in usernames}
        acc = {"ok": 0, "nok": 0, "cache": 0, "timeout": 0}
        found = False
        for u in users:
            match = u.usermd5 in wanted or (u.name and u.name in usernames)
            if not match:
                continue
            found = True
            s = u.stats or {}
            acc["ok"] += int(s.get("cwok", 0) or 0)
            acc["nok"] += int(s.get("cwnok", 0) or 0)
            acc["cache"] += int(s.get("cwcache", 0) or 0)
            acc["timeout"] += int(s.get("cwtimeout", 0) or 0)
        return acc if found else None

    # ------------------------------------------------------------ card ---

    def build_card(
        self,
        reseller: Reseller,
        ports: list,
        caidx: list,
        accounts: list[dict],
        base_url: str = "",
    ) -> dict:
        pres = self.presentation
        brand = (pres.brand if pres else "") or ""
        host = (
            (pres.public_host if pres else "")
            or _host_from(base_url)
            or "localhost"
        )
        note = (pres.note if pres else "") or reseller.note
        default_proto = (pres.default_protocol if pres else "") or "newcamd"

        protocol = reseller.protocol or default_proto
        proto_ports = [p for p in ports if p.protocol == protocol]

        # Puerto: el asignado al reseller o el primero del protocolo.
        port = reseller.port
        if port is None and proto_ports:
            port = proto_ports[0].port

        # CAIDs: las del reseller o todas las servidas por el servidor.
        if reseller.caids:
            caids = [
                {"hex": caid_hex(c), "name": caid_name(c)} for c in reseller.caids
            ]
        else:
            caids = [{"hex": e.hex, "name": e.name} for e in caidx]

        # Credenciales: la del panel o la real de ncam.user.
        username = reseller.usernames[0] if reseller.usernames else ""
        real = next(
            (a for a in accounts if a.get("username") == username), None
        )
        password = reseller.password or (real.get("password", "") if real else "")
        group = real.get("group", "") if real else ""
        pwd_matches = (
            not (reseller.password and real)
            or reseller.password == real.get("password", "")
        )

        # Puerto multi-CAID: ¿este puerto sirve 2+ CAIDs?
        multi = False
        for p in proto_ports:
            if p.port == port and len(p.filters) > 1:
                multi = True

        caid_txt = ", ".join(c["hex"] for c in caids) or "varias"
        title = f"{brand} · {reseller.name}" if brand else (reseller.name or "Conexión NCam")
        port_txt = str(port) if port is not None else "—"
        text_lines = [
            title,
            "—————————————",
            f"Servidor: {host}",
            f"Puerto: {port_txt} ({protocol})" + (" · multi-CAID" if multi else ""),
            f"CAIDs: {caid_txt}",
        ]
        if username:
            text_lines.append(f"Usuario: {username}")
        if password:
            text_lines.append(f"Contraseña: {password}")
        if note:
            text_lines.append(str(note))

        return {
            "brand": brand,
            "host": host,
            "protocol": protocol,
            "port": port,
            "multi": multi,
            "ports": [
                {"port": p.port, "multi": len(p.filters) > 1} for p in proto_ports
            ],
            "caids": caids,
            "username": username,
            "password": password,
            "group": group,
            "note": note or "",
            "status": reseller.status,
            "pwd_matches_ncam_user": pwd_matches,
            "text": "\n".join(text_lines),
        }

    # ------------------------------------------------------- lista API ---

    async def list_enriched(self) -> dict:
        items = self.store.list()
        status, users, ports, caidx, accounts = await asyncio.gather(
            self.agg.status(),
            self.agg.users(),
            self.agg.ports(),
            self.agg.caid_index(),
            self.backend.user_accounts(),
        )
        base_url = getattr(self.backend, "base_url", "")
        out = []
        lines_total = 0
        active = 0
        for r in items:
            usernames = set(r.usernames)
            lines = self._lines_for(status, usernames)
            lines_total += len(lines)
            if r.status == "activo":
                active += 1
            out.append(
                {
                    **r.model_dump(),
                    "live": {
                        "lines": lines,
                        "lines_now": len(lines),
                        "cw": self._cw_for(users, usernames),
                    },
                    "card": self.build_card(
                        r, ports, caidx, accounts, base_url
                    ),
                }
            )
        return {
            "resellers": out,
            "summary": {
                "total": len(out),
                "active": active,
                "lines_now": lines_total,
            },
        }

    async def card_for(self, reseller_id: str) -> dict | None:
        r = self.store.get(reseller_id)
        if r is None:
            return None
        ports, caidx, accounts = await asyncio.gather(
            self.agg.ports(), self.agg.caid_index(), self.backend.user_accounts()
        )
        base_url = getattr(self.backend, "base_url", "")
        return self.build_card(r, ports, caidx, accounts, base_url)
