"""Interfaces HTTP separadas para crear solicitudes y aprobarlas."""

import hmac
import json
import re
from html import escape
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

from asistente.aprobaciones.registro import Solicitud, SolicitudNoDisponible
from asistente.aprobaciones.servicio import AccionNoPermitida, Servicio

_RUTA = re.compile(r"/solicitudes/([a-f0-9]{32})")
_CUERPO_MAX = 4096


def _respuesta(iniciar, codigo: int, texto: str, tipo: str = "text/plain") -> list[bytes]:
    datos = texto.encode()
    iniciar(f"{codigo} {HTTPStatus(codigo).phrase}", [
        ("Content-Type", f"{tipo}; charset=utf-8"),
        ("Content-Length", str(len(datos))),
        ("Cache-Control", "no-store"),
        ("Content-Security-Policy", "default-src 'none'; form-action 'self'; frame-ancestors 'none'"),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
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
    detalle = [
        f"<p>Acción: <strong>{escape(accion['verbo'])}</strong></p>",
        f"<p>Objetivo: <strong>{escape(objetivo)}</strong></p>",
    ]
    if aviso:
        detalle.insert(0, f"<p><strong>{escape(aviso)}</strong></p>")
    if accion["verbo"] == "sincronizar":
        revisiones = ", ".join(identidad["revisiones"])
        destino = json.dumps(identidad["destino"], ensure_ascii=False)
        fuentes = json.dumps(identidad["fuentes"], ensure_ascii=False)
        detalle.extend([f"<p>Revisiones: {escape(revisiones)}</p>",
                        f"<p>Fuentes: {escape(fuentes)}</p>",
                        f"<p>Destino: {escape(destino)}</p>"])
    estado = solicitud.estado
    if estado == "pendiente" and solicitud.caduca <= ahora:
        estado = "caducada"
    detalle.append(f"<p>Estado: {escape(estado)}</p>")
    if estado == "pendiente":
        detalle.append('<form method="post">'
                       f'<input type="hidden" name="csrf" value="{csrf}">'
                       '<button type="submit">Aprobar esta acción</button></form>')
    return ('<!doctype html><html lang="es"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Aprobación de Hermes</title><main><h1>Aprobación de Hermes</h1>'
            + "".join(detalle) + "</main></html>")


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
