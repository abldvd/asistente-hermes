"""Confirmación de texto para un receptor público independiente."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from secrets import token_urlsafe
from threading import Lock

from asistente import openrouter
from asistente.secretos import contiene_secreto

INSTRUCCION = "Responde en español a la pregunta. Usa únicamente el texto recibido."
_CADUCIDAD = timedelta(minutes=5)
_MAX_TEXTO = 2000
_CREDENCIAL = re.compile(
    r"\b(?:bearer\s+\S+|sk-(?:or-v1-)?[\w-]{8,}|gh[pousr]_[\w]+)"
    r"|-----BEGIN [^-]+PRIVATE KEY-----",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Propuesta:
    id: str
    texto: str
    caduca: datetime


class ChatPublico:
    def __init__(self):
        self._pendientes: dict[str, Propuesta] = {}
        self._cerrojo = Lock()

    def proponer(self, autor: str, texto: str, ahora: datetime, *, adjuntos: bool = False) -> Propuesta | None:
        with self._cerrojo:
            self._pendientes = {
                clave: propuesta for clave, propuesta in self._pendientes.items()
                if propuesta.caduca > ahora and clave != autor
            }
            if (adjuntos or not texto.strip() or len(texto) > _MAX_TEXTO
                    or _CREDENCIAL.search(texto) or openrouter.parece_correo(texto)
                    or contiene_secreto(texto)):
                return None
            propuesta = Propuesta(token_urlsafe(18), texto, ahora + _CADUCIDAD)
            self._pendientes[autor] = propuesta
            return propuesta

    def cancelar(self, autor: str, id_propuesta: str | None = None) -> bool:
        with self._cerrojo:
            propuesta = self._pendientes.get(autor)
            if propuesta is None or (id_propuesta is not None and propuesta.id != id_propuesta):
                return False
            del self._pendientes[autor]
            return True

    def confirmar(self, autor: str, id_propuesta: str, ahora: datetime) -> tuple[int, str] | None:
        with self._cerrojo:
            propuesta = self._pendientes.get(autor)
            if propuesta is None or propuesta.id != id_propuesta:
                return None
            del self._pendientes[autor]
            if propuesta.caduca <= ahora:
                return None
        modelos = [modelo for modelo in openrouter.modelos_configurados() if modelo.endswith(":free")]
        if not modelos:
            return 21, "No hay modelos gratuitos configurados."
        return openrouter.preguntar(propuesta.texto, modelos=modelos, sistema=INSTRUCCION)
