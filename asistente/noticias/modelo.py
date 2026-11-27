"""Noticia recogida y configuración del módulo (config/noticias.json)."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime

from asistente.estado import RAIZ

_CORREO = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
MAX_TEXTO = 500


def limpiar_texto(s: str) -> str:
    """Sin direcciones de correo (la barrera de OpenRouter rechazaría el lote) y recortado."""
    s = _CORREO.sub("[correo]", s or "")
    return " ".join(s.split())[:MAX_TEXTO]


@dataclass
class Noticia:
    id: str
    fuente: str
    titulo: str
    url: str
    fecha: datetime
    puntos: int
    texto: str

    def a_dict(self) -> dict:
        d = asdict(self)
        d["fecha"] = self.fecha.isoformat()
        return d

    @classmethod
    def de_dict(cls, d: dict) -> "Noticia":
        return cls(**{**d, "fecha": datetime.fromisoformat(d["fecha"])})


def cargar_cfg() -> dict:
    return json.loads((RAIZ / "config" / "noticias.json").read_text(encoding="utf-8"))
