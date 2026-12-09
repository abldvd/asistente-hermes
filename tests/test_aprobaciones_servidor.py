import http.client
import json
import re
from threading import Thread
from urllib.parse import urlencode

from asistente.aprobaciones.servidor import crear_servidores


def test_piloto_separa_canales_y_solo_simula_la_accion(tmp_path):
    api, web = crear_servidores(
        tmp_path / "registro.sqlite3", origen="https://aprobacion.test",
        token="sintetico", clave_csrf=b"clave-sintetica", interfaz="127.0.0.1",
        puerto_api=0, puerto_web=0,
    )
    hilos = [Thread(target=servidor.serve_forever) for servidor in (api, web)]
    for hilo in hilos:
        hilo.start()
    try:
        peticion = json.dumps({
            "verbo": "reiniciar", "namespace": "media", "tipo": "deployment",
            "nombre": "demo-hermes",
        })
        cabeceras = {"Authorization": "Bearer sintetico", "Content-Type": "application/json"}
        assert pedir(web, "POST", "/solicitudes", peticion, cabeceras)[0] == 404
        assert pedir(api, "POST", "/solicitudes", peticion.replace("demo-hermes", "otra"), cabeceras)[0] == 403
        estado, alta = pedir(api, "POST", "/solicitudes", peticion, cabeceras)
        assert estado == 201
        ruta = "/solicitudes/" + json.loads(alta)["id"]
        assert pedir(api, "GET", ruta)[0] == 404
        assert pedir(web, "GET", ruta)[0] == 403
        identidad = {"Remote-User": "fixture", "Remote-Groups": "aprobadores-hermes",
                     "Cookie": "authelia_hermes=sesion-sintetica"}
        estado, formulario = pedir(web, "GET", ruta, headers=identidad)
        assert estado == 200 and "Simulación" in formulario and "demo-hermes" in formulario
        csrf = re.search(r'name="csrf" value="([^"]+)"', formulario)[1]
        estado, resultado = pedir(web, "POST", ruta, urlencode({"csrf": csrf}), {
            **identidad, "Origin": "https://aprobacion.test",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        assert estado == 200 and "Acción completada" in resultado and "Simulación" in resultado
    finally:
        for servidor, hilo in zip((api, web), hilos, strict=True):
            servidor.shutdown()
            servidor.server_close()
            hilo.join()


def pedir(servidor, metodo, ruta, cuerpo=None, headers=None):
    conexion = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=3)
    try:
        conexion.request(metodo, ruta, body=cuerpo, headers=headers or {})
        respuesta = conexion.getresponse()
        return respuesta.status, respuesta.read().decode()
    finally:
        conexion.close()
