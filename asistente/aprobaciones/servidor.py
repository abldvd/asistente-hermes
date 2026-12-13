"""Servidores del flujo de aprobación y del piloto simulado."""

import os
import time
from collections.abc import Collection
from datetime import datetime, timezone
from pathlib import Path
from ssl import create_default_context
from threading import Thread
from wsgiref.simple_server import WSGIServer, make_server

from asistente.aprobaciones.http import crear_api, crear_web
from asistente.aprobaciones.kubernetes import API, Kubernetes
from asistente.aprobaciones.registro import Registro
from asistente.aprobaciones.servicio import Accion, AccionNoPermitida, EjecucionRechazada, Servicio
from asistente.aprobaciones.transporte import Transporte

_ACCION_PRUEBA = Accion("reiniciar", "media", "deployment", "demo-hermes")
_IDENTIDAD_PRUEBA = "objeto-simulado"


class Simulacion:
    def resolver(self, accion: Accion) -> dict:
        if accion != _ACCION_PRUEBA:
            raise AccionNoPermitida("El piloto solo acepta la acción simulada.")
        return {"uid": _IDENTIDAD_PRUEBA}

    def ejecutar(self, accion: Accion, identidad: dict) -> None:
        if accion != _ACCION_PRUEBA or identidad != {"uid": _IDENTIDAD_PRUEBA}:
            raise EjecucionRechazada("La acción simulada no coincide.")


class _Servidor(WSGIServer):
    def get_request(self):
        conexion, cliente = super().get_request()
        conexion.settimeout(10)
        return conexion, cliente


def crear_servidores(
    ruta: Path, *, origen: str, token: str, clave_csrf: bytes,
    interfaz: str, puerto_api: int, puerto_web: int,
    api_kubernetes: API | None = None, namespaces: Collection[str] = (),
) -> tuple[WSGIServer, WSGIServer]:
    if (api_kubernetes is None) != (not namespaces):
        raise ValueError("El ejecutor Kubernetes requiere una lista de namespaces.")
    registro = Registro(ruta)
    registro.recuperar_interrumpidas()
    if api_kubernetes is None:
        servicio = Servicio(registro, Simulacion(), permitidos={"media"}, reloj=lambda: int(time.time()))
        aviso = "Simulación. La aprobación no modifica Kubernetes."
    else:
        operaciones = Kubernetes(api_kubernetes, reloj=lambda: datetime.now(timezone.utc))
        servicio = Servicio(registro, operaciones, permitidos=namespaces, reloj=lambda: int(time.time()))
        aviso = ""
    api = crear_api(servicio, token=token)
    web = crear_web(servicio, origen=origen, clave_csrf=clave_csrf, grupo="aprobadores-hermes",
                    aviso=aviso)
    servidor_api = make_server(interfaz, puerto_api, api, server_class=_Servidor)
    try:
        servidor_web = make_server(interfaz, puerto_web, web, server_class=_Servidor)
    except OSError:
        servidor_api.server_close()
        raise
    return servidor_api, servidor_web


def main():
    modo = os.environ.get("APROBACIONES_MODO", "simulacion")
    api_kubernetes = None
    namespaces = frozenset()
    if modo == "kubernetes":
        namespaces = frozenset(os.environ["APROBACIONES_NAMESPACES"].split())
        cuenta = Path("/var/run/secrets/kubernetes.io/serviceaccount")
        api_kubernetes = Transporte(
            "https://kubernetes.default.svc",
            lambda: (cuenta / "token").read_text().strip(),
            tls=create_default_context(cafile=str(cuenta / "ca.crt")),
        )
    elif modo != "simulacion":
        raise ValueError("Modo de aprobación desconocido.")
    api, web = crear_servidores(
        Path(os.environ["APROBACIONES_DB"]), origen=os.environ["APROBACIONES_ORIGEN"],
        token=os.environ["APROBACIONES_TOKEN"],
        clave_csrf=os.environ["APROBACIONES_CSRF"].encode(),
        interfaz="0.0.0.0", puerto_api=8081, puerto_web=8080,
        api_kubernetes=api_kubernetes, namespaces=namespaces,
    )
    hilo = Thread(target=api.serve_forever)
    hilo.start()
    try:
        web.serve_forever()
    finally:
        api.shutdown()
        hilo.join()
        api.server_close()
        web.server_close()


if __name__ == "__main__":
    main()
