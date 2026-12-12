"""Agregación multi-CAID: convierte los datos crudos de NCam en un
índice único por CAID (canales ahora, lectores, puertos, claves y ECM).

Fuentes combinadas para cada CAID (todas cacheadas):

  status.client      -> canales activos ahora mismo por CAID
  ncam.server        -> CAIDs configuradas por lector
  readerstats (XML)  -> filas <ecm> reales por CAID (conteo, media, rc)
  entitlements       -> nº de claves/entitlements por CAID
  ncam.conf          -> puertos que sirven cada CAID (multi-CAID/puerto)
"""
from __future__ import annotations

import asyncio

from ..domain.caid import caid_hex, caid_name
from ..domain.models import CaidChannel, CaidEntry, ReaderInfo, ReaderStats
from ..ports.ncam_backend import NcamBackend
from .cache import TTLCache

_RC_OK = {0, 1, 2, 3}  # found, cache1, cache2, cache3 (stxt[] de module-webif.c)
_RCS_OK = {"found", "cache1", "cache2", "cache3"}

TTL_STATUS = 3.0
TTL_READERS = 4.0
TTL_STATS = 6.0
TTL_ENTITLEMENTS = 10.0
TTL_PORTS = 15.0


class ServerAggregator:
    """Agrega un backend concreto; comparte la caché global del panel."""

    def __init__(self, backend: NcamBackend, cache: TTLCache) -> None:
        self.backend = backend
        self.cache = cache
        self.sid = backend.id

    # ---------------------------------------------------------- fuentes ---

    async def status(self) -> dict:
        return await self.cache.get(
            f"{self.sid}:status", self.backend.status, ttl=TTL_STATUS
        )

    async def readers(self) -> list[ReaderInfo]:
        return await self.cache.get(
            f"{self.sid}:readers", self.backend.readers, ttl=TTL_READERS
        )

    async def users(self):
        return await self.cache.get(
            f"{self.sid}:users", self.backend.users, ttl=TTL_READERS
        )

    async def ports(self):
        return await self.cache.get(
            f"{self.sid}:ports", self.backend.port_map, ttl=TTL_PORTS
        )

    async def configs(self):
        return await self.cache.get(
            f"{self.sid}:configs", self.backend.reader_configs, ttl=TTL_PORTS
        )

    async def stats_for(self, label: str) -> ReaderStats:
        return await self.cache.get(
            f"{self.sid}:stats:{label}",
            lambda: self.backend.reader_stats(label),
            ttl=TTL_STATS,
        )

    async def entitlements_for(self, label: str):
        return await self.cache.get(
            f"{self.sid}:ents:{label}",
            lambda: self.backend.entitlements(label),
            ttl=TTL_ENTITLEMENTS,
        )

    async def _all_stats(self, readers: list[ReaderInfo]) -> dict[str, ReaderStats]:
        results = await asyncio.gather(
            *(self.stats_for(r.label) for r in readers), return_exceptions=True
        )
        return {
            r.label: s
            for r, s in zip(readers, results)
            if isinstance(s, ReaderStats)
        }

    # --------------------------------------------------------- paquetes ---

    async def readers_bundle(self) -> dict:
        """Lectores + configuración + estadísticas en una sola llamada."""
        readers, configs = await asyncio.gather(self.readers(), self.configs())
        stats = await self._all_stats(readers)
        return {
            "readers": [r.model_dump() for r in readers],
            "configs": [c.model_dump() for c in configs],
            "stats": {k: v.model_dump() for k, v in stats.items()},
        }

    async def caid_index(self) -> list[CaidEntry]:
        """Índice multi-CAID: el corazón del panel."""
        status, readers, configs, ports = await asyncio.gather(
            self.status(), self.readers(), self.configs(), self.ports()
        )
        stats = await self._all_stats(readers)

        acc: dict[int, dict] = {}

        def slot(caid: int) -> dict:
            return acc.setdefault(
                caid,
                {
                    "channels": [],
                    "readers": set(),
                    "ports": set(),
                    "ent": 0,
                    "ok": 0,
                    "total": 0,
                    "weighted": 0,
                },
            )

        # 1) canales activos ahora (status.client)
        for c in status.get("clients", []):
            caid = c.get("caid")
            if not caid:
                continue
            slot(int(caid))["channels"].append(
                CaidChannel(
                    client=c.get("name", ""),
                    type=c.get("type", ""),
                    caid=int(caid),
                    provid=c.get("provid"),
                    srvid=c.get("srvid"),
                    chname=c.get("chname", ""),
                    answered=c.get("answered", ""),
                    ecmtime=c.get("ecmtime", ""),
                )
            )

        # 2) qué lectores sirven cada CAID (config + stats + filas ECM)
        cfg_by_label = {c.label: c for c in configs}
        for r in readers:
            caids: set[int] = set()
            cfg = cfg_by_label.get(r.label)
            if cfg:
                caids.update(cfg.caids)
            st = stats.get(r.label)
            if st:
                if st.caid:
                    caids.add(st.caid)
                for row in st.ecm_rows:
                    if row.caid:
                        caids.add(row.caid)
            for cid in caids:
                slot(cid)["readers"].add(r.label)

        # 3) ECM acumulados por CAID (media ponderada por nº de ECM)
        for st in stats.values():
            for row in st.ecm_rows:
                if not row.caid or row.count <= 0:
                    continue
                s = slot(int(row.caid))
                s["total"] += row.count
                s["weighted"] += row.avgtime * row.count
                rc_ok = row.rc in _RC_OK or row.rcs in _RCS_OK
                if rc_ok:
                    s["ok"] += row.count

        # 4) claves/entitlements por CAID (N peticiones, cacheadas)
        ent_lists = await asyncio.gather(
            *(self.entitlements_for(r.label) for r in readers),
            return_exceptions=True,
        )
        for ent_list in ent_lists:
            if isinstance(ent_list, Exception):
                continue
            for e in ent_list:
                if e.caid:
                    slot(int(e.caid))["ent"] += 1

        # 5) puertos que sirven cada CAID (multi-CAID en un solo puerto)
        for p in ports:
            for f in p.filters:
                if f.caid:
                    slot(int(f.caid))["ports"].add(p.port)

        out: list[CaidEntry] = []
        for caid in sorted(acc):
            s = acc[caid]
            total = s["total"]
            out.append(
                CaidEntry(
                    caid=caid,
                    hex=caid_hex(caid),
                    name=caid_name(caid),
                    channels=s["channels"],
                    readers=sorted(s["readers"]),
                    ports=sorted(s["ports"]),
                    entitlements=s["ent"],
                    ecm_ok=s["ok"],
                    ecm_total=total,
                    ecm_avg=round(s["weighted"] / total) if total else 0,
                )
            )
        return out
