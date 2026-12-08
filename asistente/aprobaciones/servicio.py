"""Valida las solicitudes y vincula la aprobación al objetivo comprobado."""

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict, dataclass
from typing import Protocol

from asistente.aprobaciones.registro import Registro, Solicitud, SolicitudNoDisponible

_CADUCIDAD_S = 300
_NOMBRE = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")
_REVISION = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?")
_TIPOS = {"reiniciar": {"deployment", "statefulset"}, "borrar-pod": {"pod"}}
_ARGO = {"refrescar", "sincronizar"}


class AccionNoPermitida(ValueError):
    """La solicitud no encaja en el alcance aprobado."""


class EjecucionRechazada(Exception):
    """La operación terminó sin efectuar cambios."""


@dataclass(frozen=True)
class Accion:
    verbo: str
    namespace: str | None = None
    tipo: str | None = None
    nombre: str | None = None
    app: str | None = None

    @classmethod
    def validar(cls, peticion: Mapping, permitidos: Collection[str]) -> "Accion":
        verbo = peticion.get("verbo")
        if not isinstance(verbo, str):
            raise AccionNoPermitida("Falta un verbo válido.")
        if verbo in _ARGO:
            campos = {"verbo", "app"}
            destino = peticion.get("app")
            tipo_valido = True
        elif verbo in _TIPOS:
            campos = {"verbo", "namespace", "tipo", "nombre"}
            destino = peticion.get("namespace")
            tipo = peticion.get("tipo")
            tipo_valido = isinstance(tipo, str) and tipo in _TIPOS[verbo]
        else:
            raise AccionNoPermitida("El verbo no está autorizado.")
        if (
            peticion.keys() != campos
            or not all(isinstance(valor, str) and _NOMBRE.fullmatch(valor)
                       for valor in peticion.values())
            or not tipo_valido
            or destino not in permitidos
        ):
            raise AccionNoPermitida("Los datos no identifican una acción autorizada.")
        return cls(**peticion)

    def peticion(self) -> dict[str, str]:
        return {campo: valor for campo, valor in asdict(self).items() if valor is not None}


class Operaciones(Protocol):
    def resolver(self, accion: Accion) -> dict: ...

    def ejecutar(self, accion: Accion, identidad: dict) -> None: ...


class Servicio:
    def __init__(
        self, registro: Registro, operaciones: Operaciones,
        permitidos: Collection[str], reloj: Callable[[], int]
    ):
        self.registro = registro
        self.operaciones = operaciones
        self.permitidos = frozenset(permitidos)
        self.reloj = reloj

    def _objetivo(self, accion: Accion) -> dict:
        identidad = self.operaciones.resolver(accion)
        if not isinstance(identidad.get("uid"), str) or not identidad["uid"]:
            raise AccionNoPermitida("No se pudo identificar el objeto.")
        if accion.verbo == "sincronizar":
            revisiones = identidad.get("revisiones")
            if (
                not isinstance(revisiones, list) or not revisiones
                or not all(isinstance(revision, str) and _REVISION.fullmatch(revision)
                           for revision in revisiones)
                or not identidad.get("destino") or not identidad.get("huella")
                or not isinstance(identidad.get("fuentes"), list)
                or len(identidad["fuentes"]) != len(revisiones)
            ):
                raise AccionNoPermitida("No se pueden fijar revisiones y destino.")
        return {"accion": accion.peticion(), "identidad": identidad}

    def solicitar(self, solicitante: str, peticion: Mapping) -> Solicitud:
        accion = Accion.validar(peticion, self.permitidos)
        objetivo = self._objetivo(accion)
        ahora = self.reloj()
        return self.registro.crear(solicitante, objetivo, ahora=ahora, caduca=ahora + _CADUCIDAD_S)

    def aprobar(self, id_solicitud: str, aprobador: str) -> Solicitud:
        solicitud = self.registro.obtener(id_solicitud)
        if solicitud.estado != "pendiente" or self.reloj() >= solicitud.caduca:
            raise SolicitudNoDisponible("La solicitud ya no se puede aprobar.")
        accion = Accion.validar(solicitud.objetivo["accion"], self.permitidos)
        objetivo = self._objetivo(accion)
        reclamada = self.registro.aprobar(id_solicitud, aprobador, objetivo, reloj=self.reloj)
        estado = "incierta"
        try:
            self.operaciones.ejecutar(accion, reclamada.objetivo["identidad"])
        except EjecucionRechazada:
            estado = "fallida"
        except OSError:
            pass
        else:
            estado = "ejecutada"
        finally:
            self.registro.finalizar(id_solicitud, estado)
        return self.registro.obtener(id_solicitud)
