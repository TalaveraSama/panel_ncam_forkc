"""Resellers: entidad de negocio del panel (no existe en NCam).

Un reseller agrupa una o varias cuentas NCam (`[user]` de ncam.user) y
presenta una **tarjeta de conexión** (host, puerto, protocolo, CAIDs,
credenciales) lista para compartir con su cliente final.

El almacenamiento es propio del panel: `resellers.json` en la raíz
(override con PANEL_RESELLERS). El enriquecimiento en vivo viene de NCam:

- líneas ahora    -> status.client (name ∈ usernames del reseller)
- estadísticas    -> userstats, unido por usermd5 = "id_" + md5(username)
                     (NCam no publica el nombre en userstats; verificado
                     en module-webif.c: MD5((uint8_t *)account->usr))
- grupo/clave     -> ncam.user (bloques [user])
"""
from __future__ import annotations

import hashlib
import json
import re
import os
import time
import uuid
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from ..config import ROOT

DEFAULT_PATH = ROOT / "resellers.json"

STATUS_VALUES = ("activo", "suspendido")
PROTOCOL_VALUES = ("newcamd", "cccam", "radegast", "gbox", "camd35")


def usermd5(username: str) -> str:
    """usermd5 tal como lo calcula NCam para userstats: id_ + md5(usr)."""
    return "id_" + hashlib.md5(username.encode("utf-8")).hexdigest()


class Reseller(BaseModel):
    id: str
    name: str
    usernames: list[str] = Field(default_factory=list)
    password: str = ""
    protocol: str = "newcamd"
    port: int | None = None          # None = primer puerto del protocolo
    caids: list[int] = Field(default_factory=list)  # [] = todas las servidas
    status: str = "activo"
    quota_lines: int | None = None   # None = sin límite
    note: str = ""
    # Acceso al panel como usuario reseller (opcional). Vacío = sin login.
    login_username: str = ""
    login_password: str = ""
    created: str = ""


class ResellerInput(BaseModel):
    """Cuerpo de POST/PUT (id y created los genera el almacén)."""

    name: str
    usernames: list[str] = Field(default_factory=list)
    password: str = ""
    protocol: str = "newcamd"
    port: int | None = None
    caids: list[int] = Field(default_factory=list)
    status: str = "activo"
    quota_lines: int | None = None
    note: str = ""
    login_username: str = ""
    login_password: str = ""

    @field_validator("login_username")
    @classmethod
    def _login_username_valid(cls, v: str) -> str:
        v = (v or "").strip()
        if v and not re.fullmatch(r"[A-Za-z0-9._-]{3,32}", v):
            raise ValueError(
                "login_username: 3-32 caracteres (letras, números, . _ -)"
            )
        return v

    @field_validator("login_password")
    @classmethod
    def _login_password_valid(cls, v: str) -> str:
        v = v or ""
        if v and len(v) < 4:
            raise ValueError("login_password: mínimo 4 caracteres")
        return v

    @field_validator("name")
    @classmethod
    def _name_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("el nombre no puede estar vacío")
        return v

    @field_validator("status")
    @classmethod
    def _status_valid(cls, v: str) -> str:
        if v not in STATUS_VALUES:
            raise ValueError(f"status debe ser uno de {STATUS_VALUES}")
        return v

    @field_validator("protocol")
    @classmethod
    def _protocol_valid(cls, v: str) -> str:
        if v not in PROTOCOL_VALUES:
            raise ValueError(f"protocol debe ser uno de {PROTOCOL_VALUES}")
        return v

    @field_validator("usernames")
    @classmethod
    def _clean_usernames(cls, v: list[str]) -> list[str]:
        return [u.strip() for u in v if u and u.strip()]

    @field_validator("quota_lines")
    @classmethod
    def _quota_positive(cls, v: int | None) -> int | None:
        if v is not None and v <= 0:
            raise ValueError("quota_lines debe ser > 0")
        return v


class ResellerStore:
    """Almacén JSON simple (un archivo, operaciones síncronas)."""

    def __init__(self, path: str | Path | None = None) -> None:
        env = os.environ.get("PANEL_RESELLERS")
        self.path = Path(path or env or DEFAULT_PATH)

    def list(self) -> list[Reseller]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        raw = data.get("resellers", data) if isinstance(data, dict) else data
        out: list[Reseller] = []
        for item in raw if isinstance(raw, list) else []:
            try:
                out.append(Reseller(**item))
            except Exception:  # noqa: BLE001 - entrada corrupta se omite
                continue
        return out

    def get(self, reseller_id: str) -> Reseller | None:
        return next((r for r in self.list() if r.id == reseller_id), None)

    def create(self, data: ResellerInput) -> Reseller:
        items = self.list()
        reseller = Reseller(
            id=f"r{uuid.uuid4().hex[:10]}",
            created=time.strftime("%Y-%m-%d"),
            **data.model_dump(),
        )
        items.append(reseller)
        self._save(items)
        return reseller

    def update(self, reseller_id: str, data: ResellerInput) -> Reseller | None:
        items = self.list()
        for i, r in enumerate(items):
            if r.id == reseller_id:
                updated = Reseller(
                    id=r.id,
                    created=r.created or time.strftime("%Y-%m-%d"),
                    **data.model_dump(),
                )
                items[i] = updated
                self._save(items)
                return updated
        return None

    def delete(self, reseller_id: str) -> bool:
        items = self.list()
        keep = [r for r in items if r.id != reseller_id]
        if len(keep) == len(items):
            return False
        self._save(keep)
        return True

    def _save(self, items: list[Reseller]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"resellers": [r.model_dump() for r in items]}
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(self.path)
