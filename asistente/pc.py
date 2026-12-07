"""Encendido y apagado del PC: lo despierta un relé de Wake-on-LAN y lo apaga su agente local.

Solo por entorno: RELE_URL y RELE_TOKEN (relé), AGENTE_URL y AGENTE_TOKEN (agente del PC, HTTPS con la
CA de COLA_CA). Las funciones que hablan con la red reciben `http` (el de cola.py) para probarlas sin red.
El estado vive en estado/pc.json.
"""
from __future__ import annotations

import json
import os
import ssl
from datetime import datetime, timedelta, timezone
from typing import Any

from asistente import cola
from asistente.cola import Http, Respuesta, _http
from asistente.estado import escribir_json, leer_json

_TIMEOUT_S = 10
_ESPERA_AVISO = timedelta(minutes=10)
_ESPERA_REINTENTO = timedelta(minutes=60)
_INACTIVIDAD_MINIMA = timedelta(minutes=30)
AVISO_NO_ENCIENDE = "No he podido encender el PC"

_INICIAL: dict[str, Any] = {"despertado_en": None, "encendido_por_hermes": False, "arranque": None,
                            "sesion_vista": False, "aviso_no_responde": False}


def paquete_magico(mac: str) -> bytes:
    """6 bytes FF y la MAC repetida 16 veces."""
    octetos = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(octetos) != 6:
        raise ValueError("una MAC tiene 6 octetos")
    return b"\xff" * 6 + octetos * 16


def _entorno(nombre: str) -> str:
    valor = os.environ.get(nombre, "")
    if not valor:
        raise ValueError(f"falta {nombre}")
    return valor


def _llamar(metodo: str, url: str, token: str, contexto: ssl.SSLContext, http: Http) -> Respuesta:
    return http(metodo, url, {"Authorization": f"Bearer {token}"}, None, _TIMEOUT_S, contexto)


def _llamar_agente(metodo: str, ruta: str, http: Http) -> Respuesta:
    url = _entorno("AGENTE_URL").rstrip("/") + ruta
    token = _entorno("AGENTE_TOKEN")
    contexto = ssl.create_default_context(cafile=os.environ.get("COLA_CA") or None)
    return _llamar(metodo, url, token, contexto, http)


def despertar(http: Http = _http) -> bool:
    """Pide al relé que envíe el paquete mágico: True con 202."""
    url = _entorno("RELE_URL").rstrip("/") + "/despertar"
    token = _entorno("RELE_TOKEN")
    try:
        return _llamar("POST", url, token, ssl.create_default_context(), http).estado == 202
    except OSError:
        return False


def estado_agente(http: Http = _http) -> dict | None:
    """{"sesion": bool, "hubo_sesion": bool, "arranque": iso8601} del agente del PC; None si no responde o no se entiende."""
    try:
        r = _llamar_agente("GET", "/agente/v1/estado", http)
    except OSError:
        return None
    try:
        datos = json.loads(r.cuerpo) if r.estado == 200 else None
    except ValueError:
        return None
    return datos if isinstance(datos, dict) and "sesion" in datos and "arranque" in datos else None


def apagar(http: Http = _http) -> bool:
    """Pide el apagado al agente: True con 202; False con 409 (hay sesión) o cualquier otro fallo."""
    try:
        return _llamar_agente("POST", "/agente/v1/apagar", http).estado == 202
    except OSError:
        return False


def _fecha(texto: str) -> datetime:
    return datetime.fromisoformat(texto)


def _cola_responde(http: Http) -> bool:
    # Por qué: ERROR_TLS y los 503 con motivo prueban que el PC está encendido; solo APAGADO y ERROR (sin
    # respuesta) piden despertarlo.
    return cola.disponibilidad(http) not in (cola.Disponibilidad.APAGADO, cola.Disponibilidad.ERROR)


def _arranque_posterior(arranque: str, despertado_en: str) -> bool:
    try:
        return _fecha(arranque) > _fecha(despertado_en)
    except (TypeError, ValueError):
        return False


def asegurar_encendido(ahora: datetime, estado: dict, http: Http = _http,
                       puede_despertar: bool = True) -> tuple[str, dict]:
    """LISTO, DESPERTANDO, NO_RESPONDE (una sola vez por espera) o APAGADO.

    Con puede_despertar=False solo sigue una espera ya iniciada y nunca llama al relé; sin espera en
    curso y con la cola muda devuelve APAGADO, sin tocar el estado.
    """
    est = {**_INICIAL, **estado}
    if _cola_responde(http):
        if est["despertado_en"] is None:
            est["encendido_por_hermes"] = est["encendido_por_hermes"] and est["arranque"] is not None
            return "LISTO", est
        agente = estado_agente(http)
        if agente is not None:
            # Por qué: un arranque anterior al despertar lo hizo el usuario, no Hermes.
            suyo = _arranque_posterior(agente["arranque"], est["despertado_en"])
            est.update(encendido_por_hermes=suyo, despertado_en=None, aviso_no_responde=False)
            if suyo:
                est.update(arranque=agente["arranque"], sesion_vista=False)
        return "LISTO", est
    if est["despertado_en"] is None:
        if not puede_despertar:
            return "APAGADO", est
        # Por qué: se marca aunque el relé falle; así el fallo sale como NO_RESPONDE.
        despertar(http)
        est.update(despertado_en=ahora.isoformat(), aviso_no_responde=False)
        return "DESPERTANDO", est
    espera = ahora - _fecha(est["despertado_en"])
    if espera >= _ESPERA_REINTENTO and puede_despertar:
        despertar(http)
        est.update(despertado_en=ahora.isoformat(), aviso_no_responde=False)
        return "DESPERTANDO", est
    if espera > _ESPERA_AVISO and not est["aviso_no_responde"]:
        est["aviso_no_responde"] = True
        return "NO_RESPONDE", est
    return "DESPERTANDO", est


def decidir_apagado(ahora: datetime, estado: dict, agente: dict, inactiva: datetime | None) -> tuple[bool, dict]:
    """Apaga solo un PC que encendió Hermes, sin sesión en todo el arranque y inactivo 30 min o más."""
    est = {**_INICIAL, **estado}
    if agente["arranque"] != est["arranque"]:
        est["encendido_por_hermes"] = False
        return False, est
    # Por qué: solo un False explícito prueba que no hubo sesión; null, ausente u otro valor no apaga.
    if agente.get("sesion") is not False or agente.get("hubo_sesion") is not False:
        est["sesion_vista"] = True
        return False, est
    apagar_ya = (est["encendido_por_hermes"] and not est["sesion_vista"] and inactiva is not None
                 and ahora - inactiva >= _INACTIVIDAD_MINIMA)
    return apagar_ya, est


def ciclo(ahora: datetime, http: Http = _http) -> str:
    """Un paso del cron: sigue la espera de un encendido, decide el apagado y devuelve el aviso (o vacío)."""
    est = {**_INICIAL, **leer_json("pc", {})}
    aviso = ""
    if est["despertado_en"]:
        resultado, est = asegurar_encendido(ahora, est, http, puede_despertar=False)
        if resultado == "NO_RESPONDE":
            aviso = AVISO_NO_ENCIENDE
    if est["encendido_por_hermes"]:
        agente = estado_agente(http)
        if agente is not None:
            apagar_ya, est = decidir_apagado(ahora, est, agente, cola.inactiva_desde(http))
            if apagar_ya:
                if apagar(http):
                    est.update(arranque=None, sesion_vista=False)
                est["encendido_por_hermes"] = False
    escribir_json("pc", est)
    return aviso


def main() -> int:
    print(ciclo(datetime.now(timezone.utc)))
    return 0
