"""Llamadas a LLM que deben devolver JSON: extracción tolerante y modelo local de la cola con esquema."""
from __future__ import annotations

import json
import re

from asistente import cola

_VALLA = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def _objeto(texto: str) -> dict | None:
    try:
        d = json.loads(texto)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def extraer_json(texto: str) -> dict:
    """Objeto JSON de una respuesta: tal cual, dentro de ```json``` o entre el primer { y el último }."""
    texto = (texto or "").strip()
    candidatos = [texto]
    m = _VALLA.search(texto)
    if m:
        candidatos.append(m.group(1).strip())
    i, j = texto.find("{"), texto.rfind("}")
    if 0 <= i < j:
        candidatos.append(texto[i:j + 1])
    for c in candidatos:
        d = _objeto(c)
        if d is not None:
            return d
    raise ValueError("la respuesta no contiene un objeto JSON")


def local(modelo: str, mensajes: list[dict], esquema: dict, timeout_s: int = 900) -> dict:
    """Chat de la cola (API de Ollama) sin herramientas, con salida restringida al esquema."""
    respuesta = cola.peticion("/api/chat", {"model": modelo, "messages": mensajes, "format": esquema,
                                            "stream": False, "options": {"temperature": 0.2}}, timeout_s)
    return extraer_json(respuesta["message"]["content"])
