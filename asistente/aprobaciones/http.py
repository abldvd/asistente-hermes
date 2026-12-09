"""Interfaces HTTP separadas para crear solicitudes y aprobarlas."""

import base64
import hashlib
import hmac
import json
import re
from datetime import datetime, timezone
from html import escape
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

from asistente.aprobaciones.registro import Solicitud, SolicitudNoDisponible
from asistente.aprobaciones.servicio import AccionNoPermitida, Servicio

_RUTA = re.compile(r"/solicitudes/([a-f0-9]{32})")
_CUERPO_MAX = 4096


_ESTILOS = """
:root {
    color-scheme: dark;
    font: 1rem/1.5 Roboto, system-ui, sans-serif;
    color: #eee5d9;
    background: #141210;
}
* { box-sizing: border-box; }
body {
    min-block-size: 100svh;
    display: grid;
    place-items: center;
    margin: 0;
    padding: clamp(1rem, 5vw, 3rem);
}
main {
    inline-size: min(100%, 34rem);
    padding: clamp(1.25rem, 5vw, 2rem);
    border: 1px solid #554b3b;
    border-radius: 1.75rem;
    background: #211e19;
    box-shadow: 0 1rem 3rem #0005;
}
header p, dt { color: #cbbfae; font-size: .875rem; }
h1 { margin: .25rem 0 1rem; font-size: clamp(1.65rem, 6vw, 2.4rem); line-height: 1.15; }
header p, dd { margin: 0; }
.aviso, .resultado { padding: .8rem 1rem; border-radius: 1rem; }
.aviso { background: #463719; color: #ffe2a1; }
.resultado { background: #352e24; margin-block-end: 0; font-weight: 650; }
dl { display: grid; gap: .75rem; background: #2b261f; padding: 1rem; border-radius: 1rem; }
dd { overflow-wrap: anywhere; }
button {
    inline-size: 100%;
    min-block-size: 3rem;
    padding: .7rem 1.25rem;
    border: 0;
    border-radius: 100vmax;
    background: #ebc46f;
    color: #2a1c00;
    font: inherit;
    font-weight: 650;
    cursor: pointer;
}
button:hover { background: #ffda8b; }
button:focus-visible { outline: 2px solid #ffda8b; outline-offset: 4px; }
"""
_HASH_ESTILOS = base64.b64encode(hashlib.sha256(_ESTILOS.encode()).digest()).decode()
_ESTADOS = {
    "pendiente": "Pendiente de aprobación",
    "caducada": "Solicitud caducada",
    "ejecutando": "Acción en curso",
    "ejecutada": "Acción completada",
    "fallida": "La acción ha fallado",
    "incierta": "Resultado sin confirmar",
}


def _respuesta(iniciar, codigo: int, texto: str, tipo: str = "text/plain") -> list[bytes]:
    datos = texto.encode()
    politica = "default-src 'none'; form-action 'self'; frame-ancestors 'none'"
    if tipo == "text/html":
        politica += f"; style-src 'sha256-{_HASH_ESTILOS}'"
    iniciar(f"{codigo} {HTTPStatus(codigo).phrase}", [
        ("Content-Type", f"{tipo}; charset=utf-8"),
        ("Content-Length", str(len(datos))),
        ("Cache-Control", "no-store"),
        ("Content-Security-Policy", politica),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "same-origin"),
    ])
    return [datos]


def _cuerpo(entorno, tipo: str) -> str:
    if entorno.get("CONTENT_TYPE", "").split(";", 1)[0] != tipo:
        raise ValueError("Tipo de contenido incorrecto.")
    longitud = int(entorno.get("CONTENT_LENGTH") or "0")
    if not 0 < longitud <= _CUERPO_MAX:
        raise ValueError("Tamaño de cuerpo incorrecto.")
    return entorno["wsgi.input"].read(longitud).decode()


def crear_api(servicio: Servicio, *, token: str):
    if not token:
        raise ValueError("Falta el token del solicitante.")
    autorizacion = ("Bearer " + token).encode()

    def api(entorno, iniciar):
        if entorno["PATH_INFO"] != "/solicitudes" or entorno["REQUEST_METHOD"] != "POST":
            return _respuesta(iniciar, 404, "Ruta desconocida.")
        recibido = entorno.get("HTTP_AUTHORIZATION", "").encode()
        if not hmac.compare_digest(recibido, autorizacion):
            return _respuesta(iniciar, 401, "Se requiere autorización.")
        try:
            peticion = json.loads(_cuerpo(entorno, "application/json"))
            if not isinstance(peticion, dict):
                raise ValueError("Se requiere un objeto.")
            solicitud = servicio.solicitar("hermes", peticion)
        except AccionNoPermitida:
            return _respuesta(iniciar, 403, "Acción u objetivo fuera del alcance autorizado.")
        except ValueError:
            return _respuesta(iniciar, 400, "Solicitud no válida.")
        except OSError:
            return _respuesta(iniciar, 503, "No se puede comprobar el objetivo.")
        return _respuesta(iniciar, 201, json.dumps({
            "id": solicitud.id, "caduca": solicitud.caduca,
        }), "application/json")

    return api


def _csrf(clave: bytes, id_solicitud: str, usuario: str, sesion: str) -> str:
    alcance = json.dumps([id_solicitud, usuario, sesion], ensure_ascii=True).encode()
    return hmac.digest(clave, alcance, "sha256").hex()


def _pagina(solicitud: Solicitud, csrf: str, ahora: int, aviso: str) -> str:
    accion = solicitud.objetivo["accion"]
    identidad = solicitud.objetivo["identidad"]
    objetivo = accion["app"] if "app" in accion else (
        f"{accion['namespace']} · {accion['tipo']}/{accion['nombre']}"
    )
    detalle = [f"<div><dt>Objetivo</dt><dd>{escape(objetivo)}</dd></div>"]
    if accion["verbo"] == "sincronizar":
        campos = {
            "Revisiones": ", ".join(identidad["revisiones"]),
            "Fuentes": json.dumps(identidad["fuentes"], ensure_ascii=False),
            "Destino": json.dumps(identidad["destino"], ensure_ascii=False),
        }
        detalle.extend(f"<div><dt>{etiqueta}</dt><dd>{escape(valor)}</dd></div>"
                       for etiqueta, valor in campos.items())
    estado = solicitud.estado
    formulario = ""
    if estado == "pendiente":
        if solicitud.caduca <= ahora:
            estado = "caducada"
        else:
            caduca = datetime.fromtimestamp(solicitud.caduca, tz=timezone.utc)
            detalle.append(
                f'<div><dt>Caduca</dt><dd><time datetime="{caduca.isoformat()}">'
                f'{caduca:%H:%M:%S} UTC</time></dd></div>'
            )
            formulario = (
                '<form method="post">'
                f'<input type="hidden" name="csrf" value="{csrf}">'
                '<button type="submit">Aprobar esta acción</button></form>'
            )
    verbo = escape(accion["verbo"].capitalize())
    banner = f'<p class="aviso">{escape(aviso)}</p>' if aviso else ""
    resultado = f'<p class="resultado" role="status">{_ESTADOS[estado]}</p>'
    return (
        '<!doctype html><html lang="es"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Aprobación de Hermes</title>'
        f'<style>{_ESTILOS}</style></head><body><main>'
        f'<header><p>Aprobación de Hermes</p><h1>{verbo}</h1></header>{banner}'
        f'<dl>{"".join(detalle)}</dl>{formulario or resultado}</main></body></html>'
    )


def crear_web(servicio: Servicio, *, origen: str, clave_csrf: bytes, grupo: str,
               cookie: str = "authelia_hermes", aviso: str = ""):
    if not clave_csrf or not grupo or not origen.startswith("https://"):
        raise ValueError("Falta configuración de aprobación HTTPS.")

    def web(entorno, iniciar):
        ruta = _RUTA.fullmatch(entorno["PATH_INFO"])
        metodo = entorno["REQUEST_METHOD"]
        if not ruta or metodo not in {"GET", "POST"}:
            return _respuesta(iniciar, 404, "Ruta desconocida.")
        usuario = entorno.get("HTTP_REMOTE_USER")
        grupos = entorno.get("HTTP_REMOTE_GROUPS", "").split(",")
        try:
            sesion = SimpleCookie(entorno.get("HTTP_COOKIE", "")).get(cookie)
        except CookieError:
            sesion = None
        if not usuario or not sesion or not sesion.value or grupo not in {entrada.strip() for entrada in grupos}:
            return _respuesta(iniciar, 403, "Se requiere la identidad de un aprobador.")
        id_solicitud = ruta.group(1)
        csrf = _csrf(clave_csrf, id_solicitud, usuario, sesion.value)
        if metodo == "GET":
            try:
                solicitud = servicio.registro.obtener(id_solicitud)
            except SolicitudNoDisponible:
                return _respuesta(iniciar, 404, "Solicitud desconocida.")
        else:
            if entorno.get("HTTP_ORIGIN") != origen:
                return _respuesta(iniciar, 403, "Origen no autorizado.")
            try:
                campos = parse_qs(_cuerpo(entorno, "application/x-www-form-urlencoded"),
                                  strict_parsing=True, max_num_fields=1)
            except ValueError:
                return _respuesta(iniciar, 400, "Formulario no válido.")
            recibido = campos.get("csrf", [""])[0].encode()
            if not hmac.compare_digest(recibido, csrf.encode()):
                return _respuesta(iniciar, 403, "Formulario no autorizado.")
            try:
                solicitud = servicio.aprobar(id_solicitud, usuario)
            except (SolicitudNoDisponible, AccionNoPermitida):
                return _respuesta(iniciar, 409, "La solicitud ya no se puede aprobar.")
            except OSError:
                return _respuesta(iniciar, 503, "No se puede comprobar el objetivo.")
        return _respuesta(iniciar, 200, _pagina(solicitud, csrf, servicio.reloj(), aviso), "text/html")

    return web
