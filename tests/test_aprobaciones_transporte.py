import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError

import pytest

from asistente.aprobaciones.transporte import Transporte


@pytest.fixture
def api():
    recibidas = []

    class Servidor(BaseHTTPRequestHandler):
        def do_GET(self):
            recibidas.append((self.path, self.headers.get("Authorization")))
            if self.path == "/redireccion":
                self.send_response(302)
                self.send_header("Location", "/destino-no-autorizado")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True}).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Servidor) as servidor:
        hilo = Thread(target=servidor.serve_forever)
        hilo.start()
        try:
            yield f"http://127.0.0.1:{servidor.server_port}", recibidas
        finally:
            servidor.shutdown()
            hilo.join()


def test_transporte_recarga_credencial_y_solo_usa_origen_configurado(api):
    url, recibidas = api
    credenciales = iter(("sintetica-inicial", "sintetica-rotada"))
    transporte = Transporte(url, lambda: next(credenciales))

    assert transporte("GET", "/recurso") == {"ok": True}
    assert transporte("GET", "/recurso") == {"ok": True}
    with pytest.raises(ValueError):
        transporte("GET", "//otro-host.invalid/recurso")

    assert recibidas == [("/recurso", "Bearer sintetica-inicial"),
                         ("/recurso", "Bearer sintetica-rotada")]


def test_transporte_no_sigue_redirecciones_con_credenciales(api):
    url, recibidas = api
    transporte = Transporte(url, lambda: "sintetica")

    with pytest.raises(HTTPError, match="302"):
        transporte("GET", "/redireccion")

    assert recibidas == [("/redireccion", "Bearer sintetica")]
