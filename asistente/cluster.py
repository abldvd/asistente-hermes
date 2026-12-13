"""Diagnóstico del clúster k3s y solicitudes de aprobación web.

Códigos: 0 ok, 20 denegado, 21 error.
Entorno de solicitudes: APROBACIONES_URL, APROBACIONES_TOKEN y APROBACIONES_ORIGEN.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import unicodedata
import urllib.error
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import urlsplit

from asistente.aprobaciones.transporte import Transporte
from asistente.estado import cargar_config

MODULO = "asistente.cluster"
_NOMBRE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
TIPOS = ("pod", "deployment", "statefulset")
TIPOS_REINICIO = ("deployment", "statefulset")
MAX_LINEAS_LOGS = 500
MAX_LINEAS_SALIDA = 300
MAX_LINEAS_RESUMEN = 40
MAX_LINEAS_EVENTOS = 50
TIMEOUT_S = 30
VENTANA_REINICIOS = timedelta(hours=1)

Ejecutar = Callable[[list[str]], tuple[int, str]]


class Denegado(Exception):
    pass


class Fallo(Exception):
    pass


def namespaces_acciones() -> list[str]:
    return list(cargar_config()["cluster"]["namespaces_acciones"])


def ejecutar_kubectl(args: list[str]) -> tuple[int, str]:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"{type(e).__name__}: {e}"
    return r.returncode, (r.stdout if r.returncode == 0 else (r.stderr or r.stdout))


def _nombre(valor: str, que: str) -> str:
    if not _NOMBRE.match(valor or ""):
        raise Fallo(f"{que} '{valor}' no válido: solo minúsculas, números y guiones")
    return valor


def _ns_accion(ns: str) -> str:
    if ns not in namespaces_acciones():
        raise Denegado(f"el namespace '{ns}' no admite acciones desde el asistente")
    return ns


def _limpio(texto: str) -> str:
    """El texto del clúster no puede abrir ni cerrar delimitadores: NFKC, sin invisibles, sin < >."""
    t = unicodedata.normalize("NFKC", texto)
    t = "".join(ch for ch in t if ch in "\n\t" or unicodedata.category(ch) not in ("Cf", "Cc"))
    return t.replace("<", "‹").replace(">", "›")


def _marcado(titulo: str, texto: str, tope: int = MAX_LINEAS_SALIDA) -> str:
    """Cada bloque de logs o describe va entre <<<CLUSTER-marca ...>>> y <<<FIN-CLUSTER-marca>>>."""
    marca = secrets.token_hex(6)
    lineas = _limpio(texto).splitlines()[-tope:]
    return "\n".join([f"<<<CLUSTER-{marca} {titulo}>>>", *lineas, f"<<<FIN-CLUSTER-{marca}>>>"])


def _kubectl(ejecutar: Ejecutar, *args: str) -> str:
    codigo, salida = ejecutar(["kubectl", *args])
    if codigo != 0:
        raise Fallo(f"kubectl falló: {salida.strip()[:300]}")
    return salida


def _kubectl_json(ejecutar: Ejecutar, *args: str) -> dict:
    try:
        return json.loads(_kubectl(ejecutar, *args, "-o", "json"))
    except ValueError as e:
        raise Fallo("kubectl devolvió una salida que no es JSON") from e


def _apps(ejecutar: Ejecutar) -> list[dict]:
    items = _kubectl_json(ejecutar, "get", "applications.argoproj.io", "-n", "argocd").get("items") or []
    return [{"nombre": i.get("metadata", {}).get("name", "?"),
             "sync": i.get("status", {}).get("sync", {}).get("status", "?"),
             "salud": i.get("status", {}).get("health", {}).get("status", "?")} for i in items]


def _reinicio_reciente(pod: dict, ahora: datetime) -> bool:
    for c in pod.get("status", {}).get("containerStatuses") or []:
        fin = (c.get("lastState") or {}).get("terminated", {}).get("finishedAt")
        try:
            if fin and ahora - datetime.fromisoformat(fin.replace("Z", "+00:00")) <= VENTANA_REINICIOS:
                return True
        except ValueError:
            continue
    return False


def _motivo_pod(pod: dict) -> str:
    for c in pod.get("status", {}).get("containerStatuses") or []:
        espera = (c.get("state") or {}).get("waiting", {}).get("reason")
        if espera:
            return espera
    return pod.get("status", {}).get("phase", "?")


def _nodos(ejecutar: Ejecutar) -> list[str]:
    consumo = {}
    codigo, top = ejecutar(["kubectl", "top", "nodes", "--no-headers"])
    if codigo == 0:
        for linea in top.splitlines():
            c = linea.split()
            if len(c) >= 5:
                consumo[c[0]] = f"CPU {c[2]}, RAM {c[4]}"
    lineas = []
    for n in _kubectl_json(ejecutar, "get", "nodes")["items"]:
        listo = any(c.get("type") == "Ready" and c.get("status") == "True" for c in n["status"].get("conditions", []))
        nombre = n["metadata"]["name"]
        lineas.append(f"{nombre}: {'Ready' if listo else 'NO Ready'}, {consumo.get(nombre, 'consumo no disponible')}")
    return lineas


def _pods_con_problemas(ejecutar: Ejecutar, ahora: datetime) -> list[str]:
    lineas = []
    for p in _kubectl_json(ejecutar, "get", "pods", "-A")["items"]:
        fase = p.get("status", {}).get("phase")
        reinicio = _reinicio_reciente(p, ahora)
        if fase in ("Running", "Succeeded") and not reinicio and _motivo_pod(p) == fase:
            continue
        meta = p["metadata"]
        lineas.append(f"{meta['namespace']}/{meta['name']}: {_motivo_pod(p)}" + (" (reinicio en la última hora)" if reinicio else ""))
    return lineas


def resumen(ejecutar: Ejecutar, ahora: datetime) -> str:
    secciones = []
    for titulo, obtener in (("Nodos", lambda: _nodos(ejecutar)),
                            ("Pods con problemas", lambda: _pods_con_problemas(ejecutar, ahora)),
                            ("Apps de Argo CD sin Synced/Healthy",
                             lambda: [f"{a['nombre']}: {a['sync']}/{a['salud']}" for a in _apps(ejecutar)
                                      if (a["sync"], a["salud"]) != ("Synced", "Healthy")])):
        try:
            cuerpo = obtener() or ["ninguno"]
        except Fallo as e:
            cuerpo = [f"(no se pudo leer: {e})"]
        secciones.append((titulo, cuerpo))
    salida = []
    cupo = MAX_LINEAS_RESUMEN - len(secciones)
    por_seccion = max(1, cupo // len(secciones))
    for titulo, cuerpo in secciones:
        salida.append(f"{titulo}:")
        # Por qué: el marcador "(y N más)" ocupa una de las líneas de la sección, así que nunca se recorta
        visibles = cuerpo if len(cuerpo) <= por_seccion else cuerpo[:por_seccion - 1]
        salida += [_limpio(x)[:200] for x in visibles]
        if len(visibles) < len(cuerpo):
            salida.append(f"(y {len(cuerpo) - len(visibles)} más)")
    return "\n".join(salida)


def logs(ejecutar: Ejecutar, ns: str, pod: str, minutos: int, lineas: int) -> str:
    n = max(1, min(lineas, MAX_LINEAS_LOGS))
    texto = _kubectl(ejecutar, "-n", ns, "logs", pod, f"--since={max(1, minutos)}m", f"--tail={n}", "--all-containers=true")
    return _marcado(f"logs {ns}/{pod}", texto, MAX_LINEAS_LOGS)


def _solicitar(a: argparse.Namespace) -> str:
    origen_api = os.environ.get("APROBACIONES_URL", "")
    token = os.environ.get("APROBACIONES_TOKEN", "")
    origen_web = os.environ.get("APROBACIONES_ORIGEN", "").rstrip("/")
    try:
        web = urlsplit(origen_web)
        if (web.scheme != "https" or not web.hostname or web.username is not None
                or web.path or web.query or web.fragment):
            raise ValueError("Origen web inválido.")
        if not token:
            raise ValueError("Falta la credencial.")
        api = Transporte(origen_api, lambda: token)
    except ValueError as error:
        raise Fallo("El canal de aprobación no está configurado correctamente.") from error
    peticion = {"verbo": a.cmd, "namespace": a.ns, "nombre": a.nombre,
                "tipo": a.tipo if a.cmd == "reiniciar" else "pod"}
    try:
        respuesta = api("POST", "/solicitudes", peticion)
    except urllib.error.HTTPError as error:
        if error.code == 403:
            raise Denegado("El ejecutor no permite esa acción u objetivo.") from error
        raise Fallo(f"El canal de aprobación respondió {error.code}.") from error
    except OSError as error:
        raise Fallo("No se pudo contactar con el canal de aprobación.") from error
    id_solicitud = respuesta.get("id")
    if not isinstance(id_solicitud, str) or not re.fullmatch(r"[a-f0-9]{32}", id_solicitud):
        raise Fallo("El ejecutor devolvió un identificador de solicitud inválido.")
    return f"Pendiente de aprobación web: {origen_web}/solicitudes/{id_solicitud}"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=MODULO, allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True)

    def nuevo(nombre: str, *posicionales: str, confirmado: bool = False):
        s = sub.add_parser(nombre, allow_abbrev=False)
        for x in posicionales:
            s.add_argument(x)
        if confirmado:
            s.add_argument("--confirmado", action="store_true")
        return s

    nuevo("resumen")
    nuevo("apps")
    nuevo("pods", "ns")
    nuevo("eventos", "ns")
    d = nuevo("describe", "ns")
    d.add_argument("tipo", choices=TIPOS)
    d.add_argument("nombre")
    lg = nuevo("logs", "ns", "pod")
    lg.add_argument("--min", type=int, default=15)
    lg.add_argument("--lineas", type=int, default=200)
    r = nuevo("reiniciar", "ns", confirmado=True)
    r.add_argument("tipo", choices=TIPOS_REINICIO)
    r.add_argument("nombre")
    nuevo("borrar-pod", "ns", "nombre", confirmado=True)
    nuevo("sincronizar", "app", confirmado=True)
    nuevo("refrescar", "app")
    return p


def _ejecutar_comando(a: argparse.Namespace, ejecutar: Ejecutar, ahora: datetime) -> str:
    for campo in ("ns", "pod", "nombre", "app"):
        if hasattr(a, campo):
            _nombre(getattr(a, campo), "el nombre" if campo != "ns" else "el namespace")
    if a.cmd == "resumen":
        return resumen(ejecutar, ahora)
    if a.cmd == "apps":
        return _limpio("\n".join(f"{x['nombre']}: {x['sync']}/{x['salud']}" for x in _apps(ejecutar))) or "sin apps"
    if a.cmd == "pods":
        return _marcado(f"pods {a.ns}", _kubectl(ejecutar, "-n", a.ns, "get", "pods", "-o", "wide"))
    if a.cmd == "eventos":
        salida = _kubectl(ejecutar, "-n", a.ns, "get", "events", "--sort-by=.lastTimestamp")
        return _marcado(f"eventos {a.ns}", "\n".join(salida.splitlines()[-MAX_LINEAS_EVENTOS:]))
    if a.cmd == "describe":
        return _marcado(f"describe {a.ns}/{a.tipo}/{a.nombre}", _kubectl(ejecutar, "-n", a.ns, "describe", f"{a.tipo}/{a.nombre}"))
    if a.cmd == "logs":
        return logs(ejecutar, a.ns, a.pod, a.min, a.lineas)
    if a.cmd in {"sincronizar", "refrescar"}:
        raise Denegado("Las acciones de Argo CD están deshabilitadas en Hermes.")
    _ns_accion(a.ns)
    if a.confirmado:
        raise Denegado("La aprobación se realiza en la web. Solicita el enlace sin --confirmado.")
    return _solicitar(a)


def main(argv: list[str] | None = None, ejecutar: Ejecutar = ejecutar_kubectl,
         ahora: datetime | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else list(argv)
    a = _parser().parse_args(argv)
    try:
        texto = _ejecutar_comando(a, ejecutar, ahora or datetime.now(timezone.utc))
    except Denegado as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 20
    except Fallo as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 21
    print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
