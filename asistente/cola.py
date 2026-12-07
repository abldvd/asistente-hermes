"""Cliente de la cola de GPU del PC: HTTPS con token Bearer y CA privada, solo por entorno.

COLA_URL (https), COLA_TOKEN y COLA_CA (ruta del PEM). La cola habla la API de Ollama y la de OpenAI.
Sin dependencias: urllib.request, como el resto del repo. Las funciones que hablan con la red reciben
`http` para poder probarlas sin red.
"""
from __future__ import annotations

import enum
import errno
import json
import os
import ssl
import urllib.error
import urllib.request
from datetime import datetime
from typing import Callable, NamedTuple

_ESTADO = "/cola/v1/estado"
_EVENTOS = "/cola/v1/eventos"
_TIMEOUT_ESTADO_S = 10


class Disponibilidad(enum.Enum):
    LIBRE = "libre"
    OCUPADA = "ocupada"
    JUEGO = "juego"
    PARADA = "parada"
    APAGADO = "apagado"
    ERROR_TLS = "error_tls"
    ERROR = "error"


# Por qué: deteccion_caida, motor_fallido y motor_del_usuario son fallos transitorios del PC; para quien llama equivale a "ahora no".
_POR_CODIGO = {
    "ocupada": Disponibilidad.OCUPADA,
    "deteccion_caida": Disponibilidad.OCUPADA,
    "motor_fallido": Disponibilidad.OCUPADA,
    "motor_del_usuario": Disponibilidad.OCUPADA,
    "juego": Disponibilidad.JUEGO,
    "uso_externo": Disponibilidad.JUEGO,
    "parada_manual": Disponibilidad.PARADA,
}


class Respuesta(NamedTuple):
    estado: int
    cabeceras: dict[str, str]
    cuerpo: bytes


class ColaError(OSError):
    """La cola respondió con un error que no es un 503."""


class ColaNoDisponible(OSError):
    """503 de la cola; es OSError para que los llamadores que ya tratan OSError sigan funcionando."""

    def __init__(self, disp: Disponibilidad, retry_after: int | None = None, mensaje: str = ""):
        super().__init__(mensaje or f"cola no disponible: {disp.value}")
        self.disp = disp
        self.retry_after = retry_after


def _config() -> tuple[str, str, ssl.SSLContext]:
    url = os.environ.get("COLA_URL", "").rstrip("/")
    if not url.startswith("https://"):
        raise ValueError("COLA_URL debe ser una URL https://")
    token = os.environ.get("COLA_TOKEN", "")
    if not token:
        raise ValueError("falta COLA_TOKEN")
    ca = os.environ.get("COLA_CA") or None
    return url, token, ssl.create_default_context(cafile=ca)


def _http(metodo: str, url: str, cabeceras: dict[str, str], cuerpo: bytes | None, timeout_s: float,
          contexto: ssl.SSLContext) -> Respuesta:
    req = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s, context=contexto) as r:
            return Respuesta(r.status, dict(r.headers), r.read())
    except urllib.error.HTTPError as e:
        return Respuesta(e.code, dict(e.headers), e.read())
    except urllib.error.URLError as e:
        # La causa real (rechazo, tiempo, certificado) va en reason.
        raise (e.reason if isinstance(e.reason, OSError) else e) from None


Http = Callable[..., Respuesta]


def _llamar(metodo: str, ruta: str, cuerpo: dict | None, timeout_s: float, http: Http) -> Respuesta:
    url, token, contexto = _config()
    cabeceras = {"Authorization": f"Bearer {token}"}
    datos = None
    if cuerpo is not None:
        cabeceras["Content-Type"] = "application/json"
        datos = json.dumps(cuerpo).encode()
    return http(metodo, url + ruta, cabeceras, datos, timeout_s, contexto)


def _codigo_503(r: Respuesta) -> Disponibilidad:
    try:
        codigo = json.loads(r.cuerpo)["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return Disponibilidad.ERROR
    return _POR_CODIGO.get(codigo, Disponibilidad.ERROR)


def _retry_after(r: Respuesta) -> int | None:
    valor = next((v for k, v in r.cabeceras.items() if k.lower() == "retry-after"), None)
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _sin_conexion(e: OSError) -> Disponibilidad:
    if isinstance(e, ssl.SSLError):
        return Disponibilidad.ERROR_TLS
    if isinstance(e, (ConnectionError, TimeoutError)) or e.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH):
        return Disponibilidad.APAGADO
    return Disponibilidad.ERROR


def _leer_estado(http: Http) -> dict:
    r = _llamar("GET", _ESTADO, None, _TIMEOUT_ESTADO_S, http)
    if r.estado != 200:
        raise ColaError(f"estado de la cola: HTTP {r.estado}")
    datos = json.loads(r.cuerpo)
    if not isinstance(datos, dict):
        raise ValueError("estado de la cola no válido")
    return datos


def eventos(desde: int, http: Http = _http) -> tuple[list[dict], int]:
    """Eventos con número mayor que `desde` (como mucho 500) y `ultimo`, desde donde seguir leyendo.

    Con un `desde` por encima del último evento, `ultimo` es el último que existe.
    """
    r = _llamar("GET", f"{_EVENTOS}?desde={int(desde)}", None, _TIMEOUT_ESTADO_S, http)
    if r.estado != 200:
        raise ColaError(f"eventos de la cola: HTTP {r.estado}")
    datos = json.loads(r.cuerpo)
    if not isinstance(datos, dict):
        raise ValueError("eventos de la cola no válidos")
    lista, ultimo = datos.get("eventos"), datos.get("ultimo")
    if (not isinstance(lista, list) or type(ultimo) is not int
            or not all(isinstance(e, dict) and type(e.get("n")) is int for e in lista)):
        raise ValueError("eventos de la cola no válidos")
    return lista, ultimo


def disponibilidad(http: Http = _http) -> Disponibilidad:
    """Qué puede esperar ahora quien quiera usar la GPU, según /cola/v1/estado."""
    try:
        r = _llamar("GET", _ESTADO, None, _TIMEOUT_ESTADO_S, http)
    except OSError as e:  # antes que ValueError: SSLCertVerificationError es de las dos
        return _sin_conexion(e)
    if r.estado == 503:
        return _codigo_503(r)
    if r.estado != 200:
        return Disponibilidad.ERROR
    try:
        estado = json.loads(r.cuerpo)
        codigo = estado["estado"]
        if codigo == "parada_manual":
            return Disponibilidad.PARADA
        if codigo == "pausa_auto":
            return _POR_CODIGO.get(estado["pausa_auto"]["tipo"], Disponibilidad.ERROR)
        if codigo != "activa":
            return Disponibilidad.ERROR
        return Disponibilidad.OCUPADA if estado["tarea"] or estado["en_espera"] else Disponibilidad.LIBRE
    except (ValueError, KeyError, TypeError):
        return Disponibilidad.ERROR


def peticion(ruta: str, cuerpo: dict, timeout_s: int = 900, http: Http = _http) -> dict:
    """POST JSON a la cola; un 503 lanza ColaNoDisponible y otro error HTTP, ColaError."""
    r = _llamar("POST", ruta, cuerpo, timeout_s, http)
    if r.estado == 503:
        raise ColaNoDisponible(_codigo_503(r), _retry_after(r))
    if not 200 <= r.estado < 300:
        raise ColaError(f"la cola respondió HTTP {r.estado}")
    return json.loads(r.cuerpo)


def inactiva_desde(http: Http = _http) -> datetime | None:
    """Desde cuándo no hay trabajo en curso ni en espera de ningún cliente, según `libre_desde` del estado.

    None si hay trabajo, si el campo falta, es null o no se entiende, o si la cola no responde (error de
    red, TLS o HTTP): ante la duda no se afirma inactividad. Solo una configuración inválida (ValueError)
    se propaga, y se valida antes de hablar con la cola.
    """
    _config()  # una configuración inválida se propaga; lo demás cuenta como no inactiva
    try:
        estado = _leer_estado(http)
        if estado.get("tarea") or estado.get("en_espera"):
            return None
        desde = datetime.fromisoformat(estado["libre_desde"])
    except (OSError, KeyError, TypeError, ValueError):  # ValueError incluye JSON y UTF-8 malos
        return None
    return desde if desde.tzinfo is not None else None
