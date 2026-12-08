"""Estado del clúster k3s y acciones con confirmación, solo con kubectl (cuenta del pod) y la API de Argo CD.

CLI: python -m asistente.cluster {resumen,pods,describe,eventos,logs,apps,reiniciar,borrar-pod,sincronizar,refrescar}
Códigos: 0 ok, 20 denegado (falta --confirmado o el namespace no admite acciones), 21 error.
No hay ningún subcomando que lea Secrets. Las acciones piden --confirmado y, como las demás CLI del
asistente, un vale de aprobación de un solo uso que emite el hook de confirmación.
Entorno: ARGOCD_URL (URL base del Service de argocd-server, sin barra final) y ARGOCD_TOKEN (Bearer).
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
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Callable

from asistente import vales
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
Http = Callable[[str, str, str], tuple[int, dict]]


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


def http_argocd(metodo: str, url: str, token: str) -> tuple[int, dict]:
    peticion = urllib.request.Request(
        url, method=metodo, data=b"{}" if metodo == "POST" else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=TIMEOUT_S) as r:
            cuerpo, estado = r.read(), r.status
    except urllib.error.HTTPError as e:
        cuerpo, estado = e.read(), e.code
    except (urllib.error.URLError, OSError) as e:
        raise Fallo(f"no se pudo contactar con Argo CD ({type(e).__name__})") from e
    try:
        return estado, json.loads(cuerpo or b"{}")
    except ValueError:
        return estado, {}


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


def _argocd(http: Http, metodo: str, ruta: str) -> dict:
    url, token = os.environ.get("ARGOCD_URL", "").rstrip("/"), os.environ.get("ARGOCD_TOKEN", "")
    if not url or not token:
        raise Fallo("faltan ARGOCD_URL o ARGOCD_TOKEN en el entorno del pod: Argo CD no está configurado")
    estado, cuerpo = http(metodo, f"{url}{ruta}", token)
    if estado >= 300:
        raise Fallo(f"Argo CD respondió {estado}: {str(cuerpo.get('message', ''))[:200]}".rstrip(": "))
    return cuerpo


def _apps(http: Http) -> list[dict]:
    items = _argocd(http, "GET", "/api/v1/applications").get("items") or []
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


def resumen(ejecutar: Ejecutar, http: Http, ahora: datetime) -> str:
    secciones = []
    for titulo, obtener in (("Nodos", lambda: _nodos(ejecutar)),
                            ("Pods con problemas", lambda: _pods_con_problemas(ejecutar, ahora)),
                            ("Apps de Argo CD sin Synced/Healthy",
                             lambda: [f"{a['nombre']}: {a['sync']}/{a['salud']}" for a in _apps(http)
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


def accion(ejecutar: Ejecutar, http: Http, a: argparse.Namespace) -> str:
    if a.cmd == "reiniciar":
        _kubectl(ejecutar, "-n", a.ns, "rollout", "restart", f"{a.tipo}/{a.nombre}")
        return f"Reinicio lanzado: {a.tipo}/{a.nombre} en {a.ns}"
    if a.cmd == "borrar-pod":
        _kubectl(ejecutar, "-n", a.ns, "delete", "pod", a.nombre)
        return f"Pod borrado: {a.ns}/{a.nombre}"
    _argocd(http, "POST", f"/api/v1/applications/{a.app}/sync")
    return f"Sincronización lanzada: {a.app}"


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


def _ejecutar_comando(a: argparse.Namespace, argv: list[str], ejecutar: Ejecutar, http: Http, ahora: datetime) -> str:
    for campo in ("ns", "pod", "nombre", "app"):
        if hasattr(a, campo):
            _nombre(getattr(a, campo), "el nombre" if campo != "ns" else "el namespace")
    if a.cmd == "resumen":
        return resumen(ejecutar, http, ahora)
    if a.cmd == "apps":
        return _limpio("\n".join(f"{x['nombre']}: {x['sync']}/{x['salud']}" for x in _apps(http))) or "sin apps"
    if a.cmd == "pods":
        return _marcado(f"pods {a.ns}", _kubectl(ejecutar, "-n", a.ns, "get", "pods", "-o", "wide"))
    if a.cmd == "eventos":
        salida = _kubectl(ejecutar, "-n", a.ns, "get", "events", "--sort-by=.lastTimestamp")
        return _marcado(f"eventos {a.ns}", "\n".join(salida.splitlines()[-MAX_LINEAS_EVENTOS:]))
    if a.cmd == "describe":
        return _marcado(f"describe {a.ns}/{a.tipo}/{a.nombre}", _kubectl(ejecutar, "-n", a.ns, "describe", f"{a.tipo}/{a.nombre}"))
    if a.cmd == "logs":
        return logs(ejecutar, a.ns, a.pod, a.min, a.lineas)
    if a.cmd == "refrescar":
        _argocd(http, "GET", f"/api/v1/applications/{a.app}?refresh=normal")
        return f"Refresco pedido: {a.app}"
    if hasattr(a, "ns"):
        _ns_accion(a.ns)
    if not a.confirmado:
        raise Denegado("Necesita confirmación: repite el comando con --confirmado tras enseñar al usuario qué vas a hacer")
    if not vales.consumir(MODULO, argv):
        raise Denegado("falta la aprobación del usuario: lanza el comando tal cual para que Hermes "
                       "se la pida (vale de un solo uso ausente o caducado)")
    return accion(ejecutar, http, a)


def main(argv: list[str] | None = None, ejecutar: Ejecutar = ejecutar_kubectl, http: Http = http_argocd,
         ahora: datetime | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else list(argv)
    a = _parser().parse_args(argv)
    try:
        texto = _ejecutar_comando(a, argv, ejecutar, http, ahora or datetime.now(timezone.utc))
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
