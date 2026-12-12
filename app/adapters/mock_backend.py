"""Backend de demostración: datos multi-CAID de ejemplo sin NCam.

Permite usar el panel entero (vista Multi-CAID, puertos, lectores,
usuarios, registro) sin ningún NCam en ejecución. El id es siempre
'demo' y se registra junto a los servidores reales como alternativa.
"""
from __future__ import annotations

from ..domain.models import (
    EcmRow,
    Entitlement,
    LogLine,
    PortEntry,
    PortFilter,
    ReaderConfig,
    ReaderInfo,
    ReaderStats,
    UserInfo,
)
from ..ports.ncam_backend import BackendError, UserNotFoundError


def _ecm(caid: int, provid: int, srvid: int, channel: str, avg: int, count: int, rc: int = 0) -> EcmRow:
    rcs = {0: "found", 1: "cache1", 4: "not found", 5: "timeout"}.get(rc, "found")
    return EcmRow(
        caid=caid, provid=provid, srvid=srvid, channel=channel,
        avgtime=avg, lasttime=avg, rc=rc, rcs=rcs, count=count,
        last="2026-12-12T05:20:00+0000",
    )


class MockBackend:
    """Implementación de NcamBackend con datos de demostración."""

    id = "demo"
    name = "NCam Demo (multi-CAID)"
    demo = True
    base_url = "http://demo.local:8888"

    def __init__(self) -> None:
        # Mutaciones de usuarios hechas por la API (create/update/delete/
        # enable): se aplican encima de la lista base de demostración para
        # que el CRUD se pueda probar sin NCam.
        self._created: dict[str, dict] = {}
        self._deleted: set[str] = set()
        self._updated: dict[str, dict] = {}
        self._log: list[LogLine] = [
            LogLine(id=1, usr="server", text="2026/12/12 04:45:19 00000000 s       (main) System name   = Linux"),
            LogLine(id=2, usr="server", text="2026/12/12 04:45:19 00000000 s       (main) Host name     = e2b.local"),
            LogLine(id=3, usr="server", text="2026/12/12 04:45:19 00000000 s       (main) NCam version  = Unofficial git6e955fc"),
            LogLine(id=4, usr="server", text="2026/12/12 04:45:20 00000000 c0001   (emu_multi_caid) reader initialized, CAIDs 0500,0604,0B00,1810,0100"),
            LogLine(id=5, usr="server", text="2026/12/12 04:45:20 00000000 c0002   (constcw_local) reader initialized, CAID 0D00"),
            LogLine(id=6, usr="server", text="2026/12/12 04:45:20 00000000 c0003   (newcamd_remote) connect failed: Connection refused (127.0.0.1:15000)"),
            LogLine(id=7, usr="demo1", text="2026/12/12 05:01:11 00000000 c0100   (client) login for user 'demo1' from 192.168.1.50"),
            LogLine(id=8, usr="demo1", text="2026/12/12 05:01:14 00000000 c0100   (emu_multi_caid) ECM decode OK  CAID 0500 srvid 1F3D ch 'Canal+ Cinema' 240 ms"),
            LogLine(id=9, usr="demo2", text="2026/12/12 05:03:42 00000000 c0101   (client) login for user 'demo2' from 192.168.1.60"),
            LogLine(id=10, usr="demo2", text="2026/12/12 05:03:45 00000000 c0101   (emu_multi_caid) ECM decode OK  CAID 1810 srvid 0546 ch 'Canal Deportes HD' 187 ms"),
            LogLine(id=11, usr="demo1", text="2026/12/12 05:07:03 00000000 c0100   (sky_irdeto) ECM decode OK  CAID 0604 srvid 0023 ch 'Sky Sport1' 312 ms"),
            LogLine(id=12, usr="server", text="2026/12/12 05:09:58 00000000 c0003   (newcamd_remote) reader state changed to OFFLINE"),
            LogLine(id=13, usr="demo2", text="2026/12/12 05:12:31 00000000 c0101   (constcw_local) ECM decode OK  CAID 0D00 srvid 0001 ch 'Prueba ConstantCW' 96 ms"),
            LogLine(id=14, usr="server", text="2026/12/12 05:15:00 00000000 c0004   (loadbalancer) reader 'viaccess_card' disabled after 3 consecutive errors"),
            LogLine(id=15, usr="demo1", text="2026/12/12 05:18:47 00000000 c0100   (emu_multi_caid) ECM decode OK  CAID 0B00 srvid 07E2 ch 'TVN Factual' 205 ms"),
            LogLine(id=16, usr="server", text="2026/12/12 05:21:12 00000000 c0000   (cache) hit for CAID 0500 srvid 1F3D (previous request 4 s ago)"),
            LogLine(id=17, usr="demo3", text="2026/12/12 05:24:33 00000000 c0102   (client) login for user 'demo3' from 192.168.1.70"),
            LogLine(id=18, usr="demo3", text="2026/12/12 05:24:36 00000000 c0102   (emu_multi_caid) ECM decode OK  CAID 0100 srvid 0087 ch 'M6 Sat' 410 ms"),
            LogLine(id=19, usr="server", text="2026/12/12 05:27:04 00000000 c0005   (webif) user 'admin' logged in from 127.0.0.1"),
            LogLine(id=20, usr="demo2", text="2026/12/12 05:29:58 00000000 c0101   (emu_multi_caid) ECM decode OK  CAID 1810 srvid 0546 ch 'Canal Deportes HD' 178 ms"),
        ]

    # -------------------------------------------------------- contrato ---

    async def health(self) -> dict:
        return {
            "ok": True,
            "version": "Unofficial",
            "revision": "git6e955fc",
            "uptime": "3d 04:12:07",
            "error": None,
        }

    async def status(self) -> dict:
        return {
            "version": "Unofficial",
            "revision": "git6e955fc",
            "build": "12-12-2026",
            "uptime": "3d 04:12:07",
            "runtime": "04:12:07",
            "curdate": "2026-12-12",
            "curtime": "05:30:12",
            "totals": {
                "total_users": "6",
                "total_active": "3",
                "total_connected": "3",
                "total_online": "3",
                "total_disabled": "2",
                "total_expired": "1",
                "total_readers": "5",
                "total_active_readers": "4",
                "total_connected_readers": "3",
                "total_disabled_readers": "1",
                "total_cw": "154002",
                "total_cwok": "148320",
                "total_cwnok": "4127",
                "total_cwtout": "892",
                "total_cwcache": "82311",
                "total_cwign": "1204",
                "total_ecm_min": "47",
                "total_emok": "214",
                "total_emnok": "12",
                "total_cachexhit": "9310",
                "total_cachesize": "2000",
            },
            "sysinfo": {
                "cpu_load_0": "0,42",
                "cpu_load_1": "0,38",
                "cpu_load_2": "0,35",
                "mem_cur_used": "148 MB",
                "mem_cur_total": "512 MB",
                "ncam_rsssize": "42 MB",
                "server_procs": "1",
            },
            "clients": [
                {
                    "type": "c", "name": "demo1", "protocol": "newcamd",
                    "caid": 0x0500, "provid": 0x000000, "srvid": 0x1F3D,
                    "chname": "Canal+ Cinema", "chprovider": "CSAT",
                    "answered": "emu_multi_caid", "ecmtime": "240",
                    "ip": "192.168.1.50", "port": 41000, "status": "connected",
                    "login": "05:01:11", "idle": "4", "online": "00:29:01",
                },
                {
                    "type": "c", "name": "demo2", "protocol": "cccam",
                    "caid": 0x1810, "provid": 0x000000, "srvid": 0x0546,
                    "chname": "Canal Deportes HD", "chprovider": "NC+",
                    "answered": "emu_multi_caid", "ecmtime": "187",
                    "ip": "192.168.1.60", "port": 41022, "status": "connected",
                    "login": "05:03:42", "idle": "2", "online": "00:26:30",
                },
                {
                    "type": "c", "name": "demo3", "protocol": "newcamd",
                    "caid": 0x0604, "provid": 0x000001, "srvid": 0x0023,
                    "chname": "Sky Sport1", "chprovider": "Sky DE",
                    "answered": "sky_irdeto", "ecmtime": "312",
                    "ip": "192.168.1.70", "port": 41088, "status": "connected",
                    "login": "05:24:33", "idle": "12", "online": "00:05:39",
                },
                {
                    "type": "m", "name": "admin", "protocol": "http",
                    "caid": None, "provid": None, "srvid": None,
                    "chname": "", "chprovider": "", "answered": "", "ecmtime": "",
                    "ip": "127.0.0.1", "port": 8888, "status": "connected",
                    "login": "05:27:04", "idle": "1", "online": "00:03:08",
                },
                {
                    "type": "p", "name": "peer-ecm", "protocol": "cccam",
                    "caid": 0x0500, "provid": 0x000000, "srvid": 0x07E2,
                    "chname": "TVN Factual", "chprovider": "TNP",
                    "answered": "constcw_local", "ecmtime": "96",
                    "ip": "10.0.0.9", "port": 12000, "status": "connected",
                    "login": "04:58:00", "idle": "7", "online": "00:32:12",
                },
            ],
        }

    async def readers(self) -> list[ReaderInfo]:
        return [
            ReaderInfo(
                label="emu_multi_caid", status="CARDOK", protocol="emu",
                ip="", enabled=True,
                stats={"ecmsok": 98211, "ecmsnok": 1211, "ecmstout": 302,
                       "emmok": 214, "emmnok": 12, "lbweight": 150},
            ),
            ReaderInfo(
                label="constcw_local", status="CARDOK", protocol="constcw",
                ip="", enabled=True,
                stats={"ecmsok": 24110, "ecmsnok": 402, "ecmstout": 41,
                       "emmok": 0, "emmnok": 0, "lbweight": 100},
            ),
            ReaderInfo(
                label="sky_irdeto", status="CARDOK", protocol="internal",
                ip="/dev/ttyUSB0", enabled=True,
                stats={"ecmsok": 18422, "ecmsnok": 913, "ecmstout": 288,
                       "emmok": 0, "emmnok": 0, "lbweight": 90},
            ),
            ReaderInfo(
                label="viaccess_card", status="ERROR", protocol="viaccess",
                ip="/dev/ttyUSB1", enabled=True,
                stats={"ecmsok": 4101, "ecmsnok": 1400, "ecmstout": 160,
                       "emmok": 0, "emmnok": 0, "lbweight": 30},
            ),
            ReaderInfo(
                label="newcamd_remote", status="OFF", protocol="newcamd",
                ip="127.0.0.1:15000", enabled=True,
                stats={"ecmsok": 0, "ecmsnok": 0, "ecmstout": 0,
                       "emmok": 0, "emmnok": 0, "lbweight": 0},
            ),
        ]

    def _base_users(self) -> list[UserInfo]:
        return [
            UserInfo(usermd5="id_a2f1c9d0e4b7", name="demo1", status="active",
                     protocol="newcamd", ip="192.168.1.50", port=41000,
                     stats={"cwok": 48211, "cwnok": 310, "cwcache": 31204,
                            "cwtimeout": 88, "idle": 4}),
            UserInfo(usermd5="id_77be10aa931c", name="demo2", status="active",
                     protocol="cccam", ip="192.168.1.60", port=41022,
                     stats={"cwok": 41120, "cwnok": 402, "cwcache": 27118,
                            "cwtimeout": 61, "idle": 2}),
            UserInfo(usermd5="id_c31d9f2b18ee", name="demo3", status="active",
                     protocol="newcamd", ip="192.168.1.70", port=41088,
                     stats={"cwok": 12901, "cwnok": 288, "cwcache": 8001,
                            "cwtimeout": 44, "idle": 12}),
            UserInfo(usermd5="id_0bad1dea55e1", name="guest", status="disabled",
                     protocol="cccam", ip="", port=None,
                     stats={"cwok": 0, "cwnok": 0, "cwcache": 0, "cwtimeout": 0, "idle": 0}),
            UserInfo(usermd5="id_9e8d7c6b5a49", name="expired1", status="expired",
                     protocol="newcamd", ip="", port=None,
                     stats={"cwok": 991, "cwnok": 12, "cwcache": 441, "cwtimeout": 3, "idle": 0}),
            UserInfo(usermd5="id_d41d8cd98f00", name="", status="active",
                     protocol="http", ip="127.0.0.1", port=8888,
                     stats={"cwok": 0, "cwnok": 0, "cwcache": 0, "cwtimeout": 0, "idle": 1}),
        ]

    async def users(self) -> list[UserInfo]:
        out: list[UserInfo] = []
        for u in self._base_users():
            if u.name and u.name in self._deleted:
                continue
            ov = self._updated.get(u.name)
            if ov is not None and "disabled" in ov:
                u = UserInfo(
                    usermd5=u.usermd5,
                    name=u.name,
                    status="disabled" if ov["disabled"] else "active",
                    protocol=u.protocol,
                    ip=u.ip,
                    port=u.port,
                    stats=u.stats,
                )
            out.append(u)
        for name, acc in self._created.items():
            out.append(
                UserInfo(
                    usermd5=f"id_mock_{name}",
                    name=name,
                    status="disabled" if acc.get("disabled") else "active",
                    protocol="newcamd",
                    ip="",
                    port=None,
                    stats={"cwok": 0, "cwnok": 0, "cwcache": 0,
                           "cwtimeout": 0, "idle": 0},
                )
            )
        return out

    # ------------------------------------------------ gestión de usuarios ---

    def _account_names(self) -> set[str]:
        names = {u.name for u in self._base_users() if u.name}
        names |= set(self._created)
        names -= self._deleted
        return names

    async def create_user(
        self, username: str, password: str, group: str = "1", caids: str = ""
    ) -> None:
        if username in self._account_names():
            raise BackendError(f"el usuario ya existe: {username}")
        self._deleted.discard(username)
        self._updated.pop(username, None)
        self._created[username] = {
            "password": password,
            "group": group or "1",
            "caids": caids,
            "disabled": False,
        }

    async def update_user(
        self,
        username: str,
        password: str | None = None,
        group: str | None = None,
        caids: str | None = None,
    ) -> None:
        if username not in self._account_names():
            raise UserNotFoundError(f"usuario no existe: {username}")
        if username in self._created:
            acc = self._created[username]
            if password:
                acc["password"] = password
            if group:
                acc["group"] = group
            if caids is not None:
                acc["caids"] = caids
            return
        ov = self._updated.setdefault(username, {})
        if password:
            ov["password"] = password
        if group:
            ov["group"] = group
        if caids is not None:
            ov["caids"] = caids

    async def delete_user(self, username: str) -> None:
        if username not in self._account_names():
            raise UserNotFoundError(f"usuario no existe: {username}")
        if username in self._created:
            del self._created[username]
        else:
            self._deleted.add(username)
        self._updated.pop(username, None)

    async def set_user_enabled(self, username: str, enabled: bool) -> None:
        if username not in self._account_names():
            raise UserNotFoundError(f"usuario no existe: {username}")
        if username in self._created:
            self._created[username]["disabled"] = not enabled
        else:
            self._updated.setdefault(username, {})["disabled"] = not enabled

    async def entitlements(self, label: str) -> list[Entitlement]:
        # Como en NCam real: el emulador no publica sus claves en este
        # endpoint (rama isKey). Los lectores físicos sí devuelven filas.
        if label == "constcw_local":
            return [
                Entitlement(type="entitlement", caid=0x0D00, provid=0x000000,
                            id="000000", name="ConstantCW", start="2026-01-01",
                            expire="2027-01-01", reader=label),
                Entitlement(type="entitlement", caid=0x0001, provid=0x000000,
                            id="000001", name="BISS prueba", start="2026-01-01",
                            expire="2027-01-01", reader=label),
            ]
        if label == "sky_irdeto":
            return [
                Entitlement(type="entitlement", caid=0x0604, provid=0x000001,
                            id="000001", name="Sky DE", start="2026-03-01",
                            expire="2026-12-31", reader=label),
            ]
        return []

    async def reader_stats(self, label: str) -> ReaderStats:
        table: dict[str, ReaderStats] = {
            "emu_multi_caid": ReaderStats(
                label=label, status="CARDOK", caid=0x0000,
                ecm_count=5, ecm_total=99724,
                emm={"written": 214, "skipped": 0, "blocked": 12, "error": 0, "rows": []},
                ecm_rows=[
                    _ecm(0x0500, 0x000000, 0x1F3D, "Canal+ Cinema", 238, 41211),
                    _ecm(0x1810, 0x000000, 0x0546, "Canal Deportes HD", 185, 31002),
                    _ecm(0x0604, 0x000001, 0x0023, "Sky Sport1", 311, 12044),
                    _ecm(0x0B00, 0x000000, 0x07E2, "TVN Factual", 204, 9102),
                    _ecm(0x0100, 0x000000, 0x0087, "M6 Sat", 409, 6365, rc=4),
                ],
            ),
            "constcw_local": ReaderStats(
                label=label, status="CARDOK", caid=0x0D00,
                ecm_count=2, ecm_total=24512,
                emm={"written": 0, "skipped": 0, "blocked": 0, "error": 0, "rows": []},
                ecm_rows=[
                    _ecm(0x0D00, 0x000000, 0x0001, "Prueba ConstantCW", 96, 21011),
                    _ecm(0x0001, 0x000000, 0x0002, "BISS Abierta", 41, 3501),
                ],
            ),
            "sky_irdeto": ReaderStats(
                label=label, status="CARDOK", caid=0x0604,
                ecm_count=3, ecm_total=19623,
                emm={"written": 0, "skipped": 14, "blocked": 0, "error": 0, "rows": []},
                ecm_rows=[
                    _ecm(0x0604, 0x000001, 0x0023, "Sky Sport1", 302, 14111),
                    _ecm(0x0604, 0x000001, 0x0024, "Sky Cinema", 298, 4312),
                    _ecm(0x0604, 0x000002, 0x0031, "Sky Bundesliga", 640, 1200, rc=5),
                ],
            ),
            "viaccess_card": ReaderStats(
                label=label, status="ERROR", caid=0x0500,
                ecm_count=1, ecm_total=5613,
                emm={"written": 0, "skipped": 0, "blocked": 0, "error": 41, "rows": []},
                ecm_rows=[
                    _ecm(0x0500, 0x000000, 0x1F3D, "Canal+ Cinema", 1180, 5613, rc=4),
                ],
            ),
            "newcamd_remote": ReaderStats(
                label=label, status="OFF", caid=0x1810,
                ecm_count=0, ecm_total=0,
                emm={"written": 0, "skipped": 0, "blocked": 0, "error": 0, "rows": []},
                ecm_rows=[],
            ),
        }
        return table.get(
            label,
            ReaderStats(label=label, status="UNKNOWN", caid=None,
                        emm={"written": 0, "skipped": 0, "blocked": 0, "error": 0, "rows": []}),
        )

    async def log(self, lastid: int) -> list[LogLine]:
        return [ln for ln in self._log if ln.id > lastid]

    async def port_map(self) -> list[PortEntry]:
        return [
            # ¡Tres CAIDs servidos desde UN SOLO puerto 15000!
            PortEntry(protocol="newcamd", port=15000, des_key=None, filters=[
                PortFilter(caid=0x0500, providers=[0x000000]),
                PortFilter(caid=0x1810, providers=[0x000000]),
                PortFilter(caid=0x0604, providers=[0x000001]),
            ]),
            PortEntry(protocol="newcamd", port=15001, des_key=None, filters=[
                PortFilter(caid=0x0100, providers=[0x000000]),
            ]),
            PortEntry(protocol="cccam", port=12000, des_key=None, filters=[]),
        ]

    async def reader_configs(self) -> list[ReaderConfig]:
        return [
            ReaderConfig(label="emu_multi_caid", caids=[0x0500, 0x0604, 0x0B00, 0x1810, 0x0100],
                         protocol="emu", device="", group="1", enabled=True),
            ReaderConfig(label="constcw_local", caids=[0x0D00, 0x0001],
                         protocol="constcw", device="constant.cw", group="1", enabled=True),
            ReaderConfig(label="sky_irdeto", caids=[0x0604],
                         protocol="internal", device="/dev/ttyUSB0", group="1,2", enabled=True),
            ReaderConfig(label="viaccess_card", caids=[0x0500],
                         protocol="viaccess", device="/dev/ttyUSB1", group="2", enabled=True),
            ReaderConfig(label="newcamd_remote", caids=[0x1810],
                         protocol="newcamd", device="127.0.0.1:15000", group="3", enabled=True),
        ]

    async def user_accounts(self) -> list[dict]:
        base = [
            {"username": "demo1", "password": "demo1", "group": "1", "disabled": False},
            {"username": "demo2", "password": "demo2", "group": "1", "disabled": False},
            {"username": "demo3", "password": "demo3", "group": "1", "disabled": False},
            {"username": "guest", "password": "guest", "group": "2", "disabled": True},
        ]
        out: list[dict] = []
        for acc in base:
            name = acc["username"]
            if name in self._deleted:
                continue
            ov = self._updated.get(name)
            if ov:
                acc = {**acc, **ov}
            out.append(acc)
        for name, acc in self._created.items():
            entry = {
                "username": name,
                "password": acc["password"],
                "group": acc["group"],
                "disabled": acc["disabled"],
            }
            if acc.get("caids"):
                entry["caids"] = acc["caids"]
            out.append(entry)
        return out

    async def aclose(self) -> None:
        return None
