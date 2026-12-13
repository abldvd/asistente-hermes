"""Cliente para las APIs del clúster, limitado al origen configurado."""

import json
from collections.abc import Callable
from ssl import SSLContext
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

_RESPUESTA_MAX = 2 * 1024 * 1024


class _SinRedirecciones(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Transporte:
    def __init__(
        self, origen: str, credencial: Callable[[], str], *, tls: SSLContext | None = None
    ):
        url = urlsplit(origen)
        if (
            url.scheme not in {"http", "https"} or not url.hostname
            or url.username is not None or url.path not in {"", "/"}
            or url.query or url.fragment
        ):
            raise ValueError("Se requiere un origen HTTP o HTTPS sin ruta ni credenciales.")
        self.origen = f"{url.scheme}://{url.netloc}"
        self.credencial = credencial
        self.cliente = build_opener(ProxyHandler({}), _SinRedirecciones(), HTTPSHandler(context=tls))

    def __call__(
        self, metodo: str, ruta: str, cuerpo: dict | list | None = None,
        *, tipo: str = "application/json"
    ) -> dict:
        if not ruta.startswith("/") or ruta.startswith("//"):
            raise ValueError("Se requiere una ruta del origen configurado.")
        peticion = Request(
            self.origen + ruta, method=metodo,
            headers={"Authorization": "Bearer " + self.credencial(), "Content-Type": tipo},
            data=None if cuerpo is None else json.dumps(cuerpo).encode(),
        )
        with self.cliente.open(peticion, timeout=10) as respuesta:
            datos = respuesta.read(_RESPUESTA_MAX + 1)
        if len(datos) > _RESPUESTA_MAX:
            raise OSError("Respuesta de la API demasiado grande.")
        try:
            objeto = json.loads(datos or b"{}")
        except ValueError as error:
            raise OSError("La API devolvió una respuesta no válida.") from error
        if not isinstance(objeto, dict):
            raise OSError("La respuesta de la API no identifica un objeto.")
        return objeto
