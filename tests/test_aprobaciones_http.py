import base64
import hashlib
import io
import json
import re
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

import pytest

from asistente.aprobaciones.http import crear_api, crear_web
from asistente.aprobaciones.registro import Registro
from asistente.aprobaciones.servicio import Servicio

ORIGEN = "https://aprobar.prueba.invalid"
PETICION = {"verbo": "reiniciar", "namespace": "media", "tipo": "deployment", "nombre": "demo"}


class OperacionesPrueba:
    ejecutadas = 0

    def resolver(self, accion):
        return {"uid": "objeto-prueba"}

    def ejecutar(self, accion, identidad):
        assert identidad == {"uid": "objeto-prueba"}
        self.ejecutadas += 1


@pytest.fixture
def entorno(tmp_path):
    operaciones = OperacionesPrueba()
    servicio = Servicio(Registro(tmp_path / "solicitudes.sqlite3"), operaciones,
                        permitidos={"media"}, reloj=lambda: 100)
    api = crear_api(servicio, token="fixture-token")
    web = crear_web(servicio, origen=ORIGEN, clave_csrf=b"fixture-clave",
                    grupo="aprobadores-hermes")
    return servicio, operaciones, api, web


def pedir(app, metodo, ruta, *, contenido="", headers=None, **cabeceras):
    entorno = {}
    setup_testing_defaults(entorno)
    datos = contenido.encode()
    entorno.update(REQUEST_METHOD=metodo, PATH_INFO=ruta, CONTENT_LENGTH=str(len(datos)),
                   **{"wsgi.input": io.BytesIO(datos)}, **cabeceras)
    respuesta = []
    def iniciar(estado, cabeceras_respuesta):
        respuesta.append(estado)
        if headers is not None:
            headers.update(cabeceras_respuesta)

    cuerpo = b"".join(app(entorno, iniciar))
    return int(respuesta[0].split()[0]), cuerpo.decode()


def test_api_crea_solicitudes_y_no_expone_aprobaciones(entorno):
    _, operaciones, api, _ = entorno
    cuerpo = json.dumps(PETICION)
    assert pedir(api, "POST", "/solicitudes", contenido=cuerpo,
                 CONTENT_TYPE="application/json")[0] == 401
    estado, respuesta = pedir(api, "POST", "/solicitudes", contenido=cuerpo,
                              HTTP_AUTHORIZATION="Bearer fixture-token",
                              CONTENT_TYPE="application/json")
    assert estado == 201
    ruta = "/solicitudes/" + json.loads(respuesta)["id"]
    assert pedir(api, "POST", ruta, HTTP_AUTHORIZATION="Bearer fixture-token")[0] == 404
    assert operaciones.ejecutadas == 0


def test_web_exige_identidad_y_un_post_del_mismo_origen(entorno):
    servicio, operaciones, _, web = entorno
    solicitud = servicio.solicitar("hermes", PETICION)
    ruta = "/solicitudes/" + solicitud.id
    usuario = {"HTTP_REMOTE_USER": "persona", "HTTP_REMOTE_GROUPS": "aprobadores-hermes",
               "HTTP_COOKIE": "authelia_hermes=sesion-uno"}
    assert pedir(web, "GET", ruta)[0] == 403
    assert pedir(web, "GET", ruta, HTTP_REMOTE_USER="persona", HTTP_REMOTE_GROUPS="otro")[0] == 403
    headers = {}
    estado, formulario = pedir(web, "GET", ruta, headers=headers, **usuario)
    assert headers["Referrer-Policy"] == "same-origin"
    assert estado == 200 and "deployment/demo" in formulario
    assert '<time datetime="' in formulario
    css = re.search(r"<style>(.*?)</style>", formulario, re.DOTALL)[1]
    hash_css = base64.b64encode(hashlib.sha256(css.encode()).digest()).decode()
    assert f"style-src 'sha256-{hash_css}'" in headers["Content-Security-Policy"]
    assert operaciones.ejecutadas == 0
    csrf = re.search(r'name="csrf" value="([^"]+)"', formulario)[1]
    cuerpo = urlencode({"csrf": csrf})
    cabeceras = {**usuario, "CONTENT_TYPE": "application/x-www-form-urlencoded"}
    assert pedir(web, "POST", ruta, contenido=cuerpo, **cabeceras)[0] == 403
    for origen in ("null", "https://otro.prueba.invalid"):
        assert pedir(web, "POST", ruta, contenido=cuerpo, HTTP_ORIGIN=origen, **cabeceras)[0] == 403
    assert pedir(web, "POST", ruta, contenido="csrf=falso", HTTP_ORIGIN=ORIGEN, **cabeceras)[0] == 403
    assert pedir(web, "POST", ruta, contenido=cuerpo, HTTP_ORIGIN=ORIGEN,
                 **{**cabeceras, "HTTP_REMOTE_USER": "otra"})[0] == 403
    assert pedir(web, "POST", ruta, contenido=cuerpo, HTTP_ORIGIN=ORIGEN,
                 **{**cabeceras, "HTTP_COOKIE": "authelia_hermes=sesion-dos"})[0] == 403
    assert operaciones.ejecutadas == 0
    estado, resultado = pedir(web, "POST", ruta, contenido=cuerpo, HTTP_ORIGIN=ORIGEN, **cabeceras)
    assert estado == 200
    assert "Acción completada" in resultado
    assert "<form" not in resultado
    assert pedir(web, "POST", ruta, contenido=cuerpo, HTTP_ORIGIN=ORIGEN, **cabeceras)[0] == 409
    assert operaciones.ejecutadas == 1
