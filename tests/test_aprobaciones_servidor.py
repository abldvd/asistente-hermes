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


def test_ejecutor_kubernetes_solo_escribe_tras_aprobar(tmp_path):
    llamadas = []

    def kubernetes(metodo, ruta, cuerpo=None, *, tipo="application/json"):
        llamadas.append((metodo, ruta, cuerpo))
        return {"metadata": {"uid": "uid-prueba", "resourceVersion": "23"},
                "spec": {"template": {"metadata": {"annotations": {"previa": "valor"}}}}}

    api, web = crear_servidores(
        tmp_path / "registro.sqlite3", origen="https://aprobacion.test",
        token="sintetico", clave_csrf=b"clave-sintetica", interfaz="127.0.0.1",
        puerto_api=0, puerto_web=0, api_kubernetes=kubernetes, namespaces={"media"},
    )
    hilos = [Thread(target=servidor.serve_forever) for servidor in (api, web)]
    for hilo in hilos:
        hilo.start()
    try:
        accion = {"verbo": "reiniciar", "namespace": "media", "tipo": "deployment",
                  "nombre": "demo-hermes"}
        alta = {"Authorization": "Bearer sintetico", "Content-Type": "application/json"}
        for excluida in ({**accion, "namespace": "kube-system"},
                         {"verbo": "sincronizar", "app": "media"}):
            assert pedir(api, "POST", "/solicitudes", json.dumps(excluida), alta)[0] == 403
        assert llamadas == []
        estado, respuesta = pedir(api, "POST", "/solicitudes", json.dumps(accion), alta)
        assert estado == 201
        ruta = "/solicitudes/" + json.loads(respuesta)["id"]
        identidad = {"Remote-User": "fixture", "Remote-Groups": "aprobadores-hermes",
                     "Cookie": "authelia_hermes=sesion-sintetica"}
        estado, formulario = pedir(web, "GET", ruta, headers=identidad)
        assert estado == 200 and "Simulación" not in formulario
        assert [metodo for metodo, _, _ in llamadas] == ["GET"]
        csrf = re.search(r'name="csrf" value="([^"]+)"', formulario)[1]
        estado, resultado = pedir(web, "POST", ruta, urlencode({"csrf": csrf}), {
            **identidad, "Origin": "https://aprobacion.test",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        assert estado == 200 and "Acción completada" in resultado
        escrituras = [(ruta, cuerpo) for metodo, ruta, cuerpo in llamadas if metodo != "GET"]
        [(ruta, parche)] = escrituras
        assert ruta == "/apis/apps/v1/namespaces/media/deployments/demo-hermes"
        assert parche[:2] == [
            {"op": "test", "path": "/metadata/uid", "value": "uid-prueba"},
            {"op": "test", "path": "/metadata/resourceVersion", "value": "23"},
        ]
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
