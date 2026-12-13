"""Confirmación de texto para un receptor público independiente."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
import re
import sqlite3
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock

from asistente import openrouter
from asistente.secretos import contiene_secreto

MODELO_PUBLICO_LEGADO = "meta/muse-ember-1.1:free"
MODELO_PUBLICO = "google/gemma-4-31b-it:free"
INSTRUCCION = "Responde en español a la pregunta. Puedes razonar y usar tus conocimientos generales. Si la pregunta se refiere a un texto incluido, basa la respuesta en ese texto."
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
    contexto: tuple[tuple[str, str], ...] = ()


class ChatPublico:
    def __init__(self, historial: Path | None = None):
        self._pendientes: dict[str, Propuesta] = {}
        self._cerrojo = Lock()
        self._historial = historial
        if historial is not None:
            historial.touch(mode=0o600, exist_ok=True)
            with closing(sqlite3.connect(historial)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS historia (id INTEGER PRIMARY KEY, "
                           "autor TEXT NOT NULL, pregunta TEXT NOT NULL, respuesta TEXT NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS seleccion_modelo "
                           "(autor TEXT PRIMARY KEY, modelo TEXT NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS mensaje_publico "
                           "(autor TEXT PRIMARY KEY, ultimo INTEGER NOT NULL)")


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
            contexto = ()
            if self._historial is not None:
                with closing(sqlite3.connect(self._historial)) as db:
                    filas = db.execute(
                        "SELECT pregunta, respuesta FROM historia WHERE autor = ? ORDER BY id DESC LIMIT 1",
                        (autor,),
                    ).fetchall()
                contexto = tuple(filas)
            propuesta = Propuesta(token_urlsafe(18), texto, ahora + _CADUCIDAD, contexto)
            self._pendientes[autor] = propuesta
            return propuesta

    def cancelar(self, autor: str, id_propuesta: str | None = None) -> bool:
        with self._cerrojo:
            propuesta = self._pendientes.get(autor)
            if propuesta is None or (id_propuesta is not None and propuesta.id != id_propuesta):
                return False
            del self._pendientes[autor]
            return True

    def reiniciar(self, autor: str) -> None:
        with self._cerrojo:
            self._pendientes.pop(autor, None)
            if self._historial is not None:
                with closing(sqlite3.connect(self._historial)) as db, db:
                    db.execute("DELETE FROM historia WHERE autor = ?", (autor,))

    def modelo(self, autor: str, elegir: str | None = None) -> str:
        with closing(sqlite3.connect(self._historial)) as db, db:
            if elegir is not None:
                db.execute("INSERT OR REPLACE INTO seleccion_modelo VALUES (?, ?)", (autor, elegir))
            fila = db.execute("SELECT modelo FROM seleccion_modelo WHERE autor = ?", (autor,)).fetchone()
        return fila[0] if fila else MODELO_PUBLICO

    def admitir_mensaje(self, autor: str, mensaje: int) -> bool:
        with closing(sqlite3.connect(self._historial)) as db, db:
            cursor = db.execute(
                "INSERT INTO mensaje_publico VALUES (?, ?) ON CONFLICT(autor) DO UPDATE "
                "SET ultimo = excluded.ultimo WHERE excluded.ultimo > mensaje_publico.ultimo",
                (autor, mensaje),
            )
            return cursor.rowcount == 1

    def confirmar(self, autor: str, id_propuesta: str, ahora: datetime, *,
                  modelo: str = MODELO_PUBLICO_LEGADO) -> tuple[int, str] | None:
        with self._cerrojo:
            propuesta = self._pendientes.get(autor)
            if propuesta is None or propuesta.id != id_propuesta:
                return None
            del self._pendientes[autor]
            if propuesta.caduca <= ahora:
                return None
            opciones = {"contexto": propuesta.contexto} if self._historial is not None else {}
            resultado = openrouter.preguntar(
                propuesta.texto, modelos=[modelo],
                sistema=INSTRUCCION, zdr=False, **opciones,
            )
            if resultado[0] == 0 and self._historial is not None:
                with closing(sqlite3.connect(self._historial)) as db, db:
                    db.execute("DELETE FROM historia WHERE autor = ?", (autor,))
                    db.execute("INSERT INTO historia (autor, pregunta, respuesta) VALUES (?, ?, ?)",
                               (autor, propuesta.texto[:400], resultado[1][:400]))
            return resultado
