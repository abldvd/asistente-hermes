"""Piloto del flujo de aprobaciones con una acción exclusivamente simulada."""

import os
import time
from pathlib import Path
from threading import Thread
from wsgiref.simple_server import WSGIServer, make_server

from asistente.aprobaciones.http import crear_api, crear_web
from asistente.aprobaciones.registro import Registro
from asistente.aprobaciones.servicio import Accion, AccionNoPermitida, EjecucionRechazada, Servicio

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
) -> tuple[WSGIServer, WSGIServer]:
    registro = Registro(ruta)
    registro.recuperar_interrumpidas()
    servicio = Servicio(registro, Simulacion(), permitidos={"media"}, reloj=lambda: int(time.time()))
    api = crear_api(servicio, token=token)
    web = crear_web(servicio, origen=origen, clave_csrf=clave_csrf, grupo="aprobadores-hermes",
                    aviso="Simulación. La aprobación no modifica Kubernetes.")
    servidor_api = make_server(interfaz, puerto_api, api, server_class=_Servidor)
    try:
        servidor_web = make_server(interfaz, puerto_web, web, server_class=_Servidor)
    except OSError:
        servidor_api.server_close()
        raise
    return servidor_api, servidor_web


def main():
    api, web = crear_servidores(
        Path(os.environ["APROBACIONES_DB"]), origen=os.environ["APROBACIONES_ORIGEN"],
        token=os.environ["APROBACIONES_TOKEN"],
        clave_csrf=os.environ["APROBACIONES_CSRF"].encode(),
        interfaz="0.0.0.0", puerto_api=8081, puerto_web=8080,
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
