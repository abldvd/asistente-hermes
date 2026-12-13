"""Operaciones aprobadas con precondiciones en la API de Kubernetes."""

from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from urllib.error import HTTPError

from asistente.aprobaciones.servicio import Accion, AccionNoPermitida, EjecucionRechazada

_RECURSOS = {
    "deployment": ("/apis/apps/v1", "deployments"),
    "statefulset": ("/apis/apps/v1", "statefulsets"),
    "pod": ("/api/v1", "pods"),
}
_RECHAZOS = {400, 401, 403, 404, 409, 422}


class API(Protocol):
    def __call__(
        self, metodo: str, ruta: str, cuerpo: dict | list | None = None,
        *, tipo: str = "application/json"
    ) -> dict: ...


def _ruta(accion: Accion) -> str:
    if accion.app or accion.tipo not in _RECURSOS:
        raise AccionNoPermitida("El ejecutor Kubernetes no admite esa operación.")
    prefijo, recurso = _RECURSOS[accion.tipo]
    return f"{prefijo}/namespaces/{accion.namespace}/{recurso}/{accion.nombre}"


def _reinicio(objeto: dict, uid: str, momento: str) -> list[dict]:
    plantilla = objeto["spec"]["template"]
    metadata = plantilla.get("metadata") or {}
    anotaciones = metadata.get("annotations")
    clave = "kubectl.kubernetes.io/restartedAt"
    if not plantilla.get("metadata"):
        cambio = {"op": "add", "path": "/spec/template/metadata",
                  "value": {"annotations": {clave: momento}}}
    elif not anotaciones:
        cambio = {"op": "add", "path": "/spec/template/metadata/annotations",
                  "value": {clave: momento}}
    else:
        cambio = {"op": "add", "path": "/spec/template/metadata/annotations/" + clave.replace("/", "~1"),
                  "value": momento}
    return [
        {"op": "test", "path": "/metadata/uid", "value": uid},
        {"op": "test", "path": "/metadata/resourceVersion",
         "value": objeto["metadata"]["resourceVersion"]},
        cambio,
    ]


class Kubernetes:
    def __init__(self, api: API, reloj: Callable[[], datetime]):
        self.api = api
        self.reloj = reloj

    def resolver(self, accion: Accion) -> dict:
        objeto = self.api("GET", _ruta(accion))
        return {"uid": objeto["metadata"]["uid"]}

    def ejecutar(self, accion: Accion, identidad: dict) -> None:
        ruta = _ruta(accion)
        uid = identidad["uid"]
        try:
            if accion.verbo == "reiniciar":
                objeto = self.api("GET", ruta)
                if objeto["metadata"]["uid"] != uid:
                    raise EjecucionRechazada("El objeto fue reemplazado.")
                self.api("PATCH", ruta, _reinicio(objeto, uid, self.reloj().isoformat()),
                         tipo="application/json-patch+json")
            elif accion.verbo == "borrar-pod":
                self.api("DELETE", ruta, {
                    "apiVersion": "v1", "kind": "DeleteOptions", "preconditions": {"uid": uid},
                })
            else:
                raise EjecucionRechazada("La acción no está implementada en Kubernetes.")
        except HTTPError as error:
            if error.code in _RECHAZOS:
                raise EjecucionRechazada("La API de Kubernetes rechazó la operación.") from error
            raise
