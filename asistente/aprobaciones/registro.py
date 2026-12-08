"""Registro persistente de solicitudes y decisiones del ejecutor."""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


class SolicitudNoDisponible(Exception):
    """La solicitud no admite esta transición."""


@dataclass(frozen=True)
class Solicitud:
    id: str
    solicitante: str
    objetivo: dict
    accion: str
    creada: int
    caduca: int
    estado: str
    aprobador: str | None
    aprobada: int | None


def _serializar(objetivo: dict) -> str:
    return json.dumps(objetivo, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _solicitud(fila: sqlite3.Row | None) -> Solicitud:
    if fila is None:
        raise SolicitudNoDisponible("La solicitud no está disponible.")
    datos = dict(fila)
    datos["objetivo"] = json.loads(datos["objetivo"])
    return Solicitud(**datos)


class Registro:
    def __init__(self, ruta: Path):
        self.ruta = ruta
        with self._conexion() as conexion:
            conexion.execute("""
                CREATE TABLE IF NOT EXISTS solicitudes (
                    id TEXT PRIMARY KEY,
                    solicitante TEXT NOT NULL,
                    objetivo TEXT NOT NULL,
                    accion TEXT NOT NULL,
                    creada INTEGER NOT NULL,
                    caduca INTEGER NOT NULL CHECK (caduca > creada),
                    estado TEXT NOT NULL CHECK (estado IN
                        ('pendiente', 'ejecutando', 'ejecutada', 'fallida', 'incierta')),
                    aprobador TEXT,
                    aprobada INTEGER
                )
            """)
            conexion.execute("CREATE INDEX IF NOT EXISTS solicitudes_accion ON solicitudes (accion, estado)")

    @contextmanager
    def _conexion(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.ruta)) as conexion, conexion:
            conexion.row_factory = sqlite3.Row
            yield conexion

    def crear(self, solicitante: str, objetivo: dict, *, ahora: int, caduca: int) -> Solicitud:
        with self._conexion() as conexion:
            fila = conexion.execute("""
                INSERT INTO solicitudes (id, solicitante, objetivo, accion, creada, caduca, estado)
                VALUES (?, ?, ?, ?, ?, ?, 'pendiente') RETURNING *
            """, (uuid4().hex, solicitante, _serializar(objetivo),
                  _serializar(objetivo["accion"]), ahora, caduca)).fetchone()
        return _solicitud(fila)

    def obtener(self, id_solicitud: str) -> Solicitud:
        with self._conexion() as conexion:
            fila = conexion.execute(
                "SELECT * FROM solicitudes WHERE id = ?", (id_solicitud,)
            ).fetchone()
        return _solicitud(fila)

    def aprobar(
        self, id_solicitud: str, aprobador: str, objetivo: dict, *, reloj: Callable[[], int]
    ) -> Solicitud:
        with self._conexion() as conexion:
            conexion.execute("BEGIN IMMEDIATE")
            ahora = reloj()
            fila = conexion.execute("""
                UPDATE solicitudes SET estado = 'ejecutando', aprobador = ?, aprobada = ?
                WHERE id = ? AND estado = 'pendiente' AND objetivo = ?
                  AND creada <= ? AND caduca > ?
                  AND NOT EXISTS (
                    SELECT 1 FROM solicitudes AS anterior
                    WHERE anterior.accion = solicitudes.accion
                      AND anterior.estado IN ('ejecutando', 'incierta')
                  )
                RETURNING *
            """, (aprobador, ahora, id_solicitud, _serializar(objetivo), ahora, ahora)).fetchone()
        return _solicitud(fila)

    def finalizar(self, id_solicitud: str, estado: str) -> None:
        if estado not in {"ejecutada", "fallida", "incierta"}:
            raise ValueError("El estado no es un resultado de ejecución.")
        with self._conexion() as conexion:
            cambio = conexion.execute("""
                UPDATE solicitudes SET estado = ?
                WHERE id = ? AND estado = 'ejecutando'
            """, (estado, id_solicitud))
            if cambio.rowcount != 1:
                raise SolicitudNoDisponible("No hay una ejecución abierta para esta solicitud.")

    def recuperar_interrumpidas(self) -> int:
        with self._conexion() as conexion:
            return conexion.execute("""
                UPDATE solicitudes SET estado = 'incierta' WHERE estado = 'ejecutando'
            """).rowcount
