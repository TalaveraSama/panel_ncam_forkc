"""Caché TTL con revalidación bajo demanda (un solo event loop)."""
from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable, TypeVar

T = TypeVar("T")


class TTLCache:
    """Caché simple por clave con TTL y factory asíncrona.

    Si dos peticiones concurrentes piden la misma clave, solo una ejecuta
    la factory (lock por clave); el resto espera y reutiliza el resultado.
    """

    def __init__(self, ttl: float = 3.0) -> None:
        self.ttl = ttl
        self._data: dict[str, tuple[float, object]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def invalidate(self, prefix: str = "") -> None:
        if not prefix:
            self._data.clear()
            return
        for key in [k for k in self._data if k.startswith(prefix)]:
            del self._data[key]

    async def get(
        self,
        key: str,
        factory: Callable[[], Awaitable[T]],
        ttl: float | None = None,
    ) -> T:
        now = time.monotonic()
        hit = self._data.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]  # type: ignore[return-value]

        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            hit = self._data.get(key)
            if hit is not None and hit[0] > now:
                return hit[1]  # type: ignore[return-value]
            value = await factory()
            expires = time.monotonic() + (self.ttl if ttl is None else ttl)
            self._data[key] = (expires, value)
            return value
