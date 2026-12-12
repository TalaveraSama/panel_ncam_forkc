"""Puerto (interfaz) hexagonal: lo que el panel necesita de un backend NCam.

Cualquier implementación (cliente HTTP real, demostración, doble de pruebas)
debe cumplir este contrato. El resto del panel solo conoce esta interfaz.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..domain.models import (
    Entitlement,
    LogLine,
    PortEntry,
    ReaderConfig,
    ReaderInfo,
    ReaderStats,
    UserInfo,
)


class BackendError(Exception):
    """Error al hablar con el backend NCam (red, auth, respuesta inválida)."""


@runtime_checkable
class NcamBackend(Protocol):
    id: str
    name: str
    demo: bool

    async def health(self) -> dict:
        """{ok, version, revision, uptime, error} sin lanzar excepciones."""
        ...

    async def status(self) -> dict:
        """Estado general: versión, uptime, totals, sysinfo, clientes activos."""
        ...

    async def readers(self) -> list[ReaderInfo]:
        ...

    async def users(self) -> list[UserInfo]:
        ...

    async def entitlements(self, label: str) -> list[Entitlement]:
        ...

    async def reader_stats(self, label: str) -> ReaderStats:
        ...

    async def log(self, lastid: int) -> list[LogLine]:
        ...

    async def port_map(self) -> list[PortEntry]:
        """Tabla de puertos NCam (multi-CAID por puerto)."""
        ...

    async def reader_configs(self) -> list[ReaderConfig]:
        """Bloques [reader] de ncam.server."""
        ...

    async def user_accounts(self) -> list[dict]:
        """Bloques [user] de ncam.user: {username, password, group, disabled}."""
        ...

    async def aclose(self) -> None:
        ...
