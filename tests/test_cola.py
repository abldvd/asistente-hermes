import json
import ssl

import pytest

from asistente import cola
from asistente.cola import Disponibilidad as D, Respuesta


@pytest.fixture(autouse=True)
def entorno(monkeypatch):
    monkeypatch.setenv("COLA_URL", "https://cola.test:11434")
    monkeypatch.setenv("COLA_TOKEN", "tok-secreto")
    monkeypatch.delenv("COLA_CA", raising=False)


def r503(codigo, retry=None):
    cab = {"Retry-After": str(retry)} if retry is not None else {}
    return Respuesta(503, cab, json.dumps({"error": {"code": codigo, "message": "m"}}).encode())


def ok(datos):
    return Respuesta(200, {}, json.dumps(datos).encode())


def estado(**extra):
    return {"version": 1, "t": "2026-12-07T10:00:00+00:00", "estado": "activa", "tarea": None,
            "en_espera": [], "pausa_auto": None, **extra}


def falso(*respuestas):
    """http falso: devuelve o lanza las respuestas en orden y guarda las llamadas."""
    llamadas = []
    pendientes = list(respuestas)

    def http(metodo, url, cabeceras, cuerpo, timeout_s, contexto):
        llamadas.append((metodo, url, cabeceras, cuerpo, timeout_s))
        x = pendientes.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    http.llamadas = llamadas
    return http


@pytest.mark.parametrize("codigo, esperado", [
    ("juego", D.JUEGO), ("uso_externo", D.JUEGO), ("parada_manual", D.PARADA), ("ocupada", D.OCUPADA),
    ("deteccion_caida", D.OCUPADA), ("motor_fallido", D.OCUPADA), ("motor_del_usuario", D.OCUPADA),
    ("inventado", D.ERROR)])
def test_503_se_traduce(codigo, esperado):
    assert cola.disponibilidad(falso(r503(codigo))) is esperado


def test_503_juego():
    assert cola.disponibilidad(falso(r503("juego"))) is D.JUEGO


def test_503_parada():
    assert cola.disponibilidad(falso(r503("parada_manual"))) is D.PARADA


def test_503_sin_json_es_error():
    assert cola.disponibilidad(falso(Respuesta(503, {}, b"<html>"))) is D.ERROR


def test_estado_activa_libre_y_con_tarea_ocupada():
    assert cola.disponibilidad(falso(ok(estado()))) is D.LIBRE
    assert cola.disponibilidad(falso(ok(estado(tarea={"id": "1"})))) is D.OCUPADA
    assert cola.disponibilidad(falso(ok(estado(en_espera=[{"id": "2"}])))) is D.OCUPADA


def test_estado_parada_y_pausa():
    assert cola.disponibilidad(falso(ok(estado(estado="parada_manual")))) is D.PARADA
    pausa = estado(estado="pausa_auto", pausa_auto={"tipo": "uso_externo"})
    assert cola.disponibilidad(falso(ok(pausa))) is D.JUEGO


@pytest.mark.parametrize("fallo", [ConnectionRefusedError(), TimeoutError()])
def test_conexion_rechazada_o_tiempo_agotado(fallo):
    assert cola.disponibilidad(falso(fallo)) is D.APAGADO


def test_otro_error_de_red_es_error():
    assert cola.disponibilidad(falso(OSError("raro"))) is D.ERROR


def test_certificado_invalido_no_reintenta_con_http():
    http = falso(ssl.SSLCertVerificationError("autofirmado"))
    assert cola.disponibilidad(http) is D.ERROR_TLS
    assert len(http.llamadas) == 1 and http.llamadas[0][1].startswith("https://")


def test_estado_http_inesperado_es_error():
    assert cola.disponibilidad(falso(Respuesta(401, {}, b"{}"))) is D.ERROR


def test_peticion_lleva_bearer_ruta_y_cuerpo():
    http = falso(ok({"message": {"content": "hola"}}))
    res = cola.peticion("/api/chat", {"model": "m"}, timeout_s=7, http=http)
    assert res == {"message": {"content": "hola"}}
    metodo, url, cab, cuerpo, t = http.llamadas[0]
    assert (metodo, url, t) == ("POST", "https://cola.test:11434/api/chat", 7)
    assert cab["Authorization"] == "Bearer tok-secreto"
    assert json.loads(cuerpo) == {"model": "m"}


def test_peticion_503_lanza_con_retry_after():
    with pytest.raises(cola.ColaNoDisponible) as e:
        cola.peticion("/api/chat", {}, http=falso(r503("juego", retry=42)))
    assert e.value.disp is D.JUEGO and e.value.retry_after == 42


def test_peticion_503_sin_retry_after():
    with pytest.raises(cola.ColaNoDisponible) as e:
        cola.peticion("/api/chat", {}, http=falso(r503("ocupada")))
    assert e.value.disp is D.OCUPADA and e.value.retry_after is None


def test_peticion_otro_error_http_lanza_cola_error():
    with pytest.raises(cola.ColaError):
        cola.peticion("/api/chat", {}, http=falso(Respuesta(401, {}, b"{}")))


def test_eventos_pide_desde_y_devuelve_lista_y_ultimo():
    http = falso(ok({"eventos": [{"n": 4, "t": "x", "tipo": "parada"}], "ultimo": 4}))
    assert cola.eventos(3, http) == ([{"n": 4, "t": "x", "tipo": "parada"}], 4)
    metodo, url, cab, _, _ = http.llamadas[0]
    assert (metodo, url) == ("GET", "https://cola.test:11434/cola/v1/eventos?desde=3")
    assert cab["Authorization"] == "Bearer tok-secreto"


def test_eventos_error_http_o_formato_invalido():
    with pytest.raises(cola.ColaError):
        cola.eventos(0, falso(Respuesta(500, {}, b"")))
    for malo in ({"eventos": [{"sin": "n"}], "ultimo": 1}, {"eventos": []}, {"eventos": [], "ultimo": "1"},
                 {"eventos": {}, "ultimo": 1}, [1]):
        with pytest.raises(ValueError):
            cola.eventos(0, falso(ok(malo)))


def test_inactiva_desde_devuelve_libre_desde():
    d = cola.inactiva_desde(falso(ok(estado(libre_desde="2026-12-07T09:30:00+01:00"))))
    assert d.isoformat() == "2026-12-07T09:30:00+01:00"


def test_inactiva_desde_ausente_o_null_es_none():
    assert cola.inactiva_desde(falso(ok(estado()))) is None
    assert cola.inactiva_desde(falso(ok(estado(libre_desde=None)))) is None


def test_inactiva_desde_con_tarea_o_espera_es_none():
    libre = "2026-12-07T09:30:00+01:00"
    assert cola.inactiva_desde(falso(ok(estado(libre_desde=libre, tarea={"id": "1"})))) is None
    assert cola.inactiva_desde(falso(ok(estado(libre_desde=libre, en_espera=[{"id": "2"}])))) is None


@pytest.mark.parametrize("valor", ["ayer", 5, "2026-12-07T09:30:00"])
def test_inactiva_desde_no_parseable_o_sin_zona_es_none(valor):
    assert cola.inactiva_desde(falso(ok(estado(libre_desde=valor)))) is None


@pytest.mark.parametrize("fallo", [ConnectionRefusedError(), TimeoutError(), ssl.SSLCertVerificationError("x")])
def test_inactiva_desde_sin_conexion_es_none(fallo):
    assert cola.inactiva_desde(falso(fallo)) is None


def test_inactiva_desde_http_o_json_malos_es_none():
    assert cola.inactiva_desde(falso(Respuesta(503, {}, b"{}"))) is None
    assert cola.inactiva_desde(falso(Respuesta(200, {}, b"<html>"))) is None


@pytest.mark.parametrize("cuerpo", [b"[]", b'"x"', b"\xff\xfe", b"<html>"])
def test_inactiva_desde_estado_malformado_es_none(cuerpo):
    assert cola.inactiva_desde(falso(Respuesta(200, {}, cuerpo))) is None


def test_inactiva_desde_url_http_sigue_lanzando(monkeypatch):
    monkeypatch.setenv("COLA_URL", "http://cola.test")
    with pytest.raises(ValueError):
        cola.inactiva_desde(falso())


def test_inactiva_desde_solo_lee_el_estado():
    http = falso(ok(estado(libre_desde="2026-12-07T09:30:00+01:00")))
    cola.inactiva_desde(http)
    assert [c[1] for c in http.llamadas] == ["https://cola.test:11434/cola/v1/estado"]


@pytest.mark.parametrize("url", ["http://cola.test:11434", "", "cola.test"])
def test_url_no_https_rechazada(monkeypatch, url):
    monkeypatch.setenv("COLA_URL", url)
    http = falso()
    with pytest.raises(ValueError):
        cola.peticion("/api/chat", {}, http=http)
    with pytest.raises(ValueError):
        cola.disponibilidad(http)
    assert http.llamadas == []


def test_sin_token_rechazado(monkeypatch):
    monkeypatch.delenv("COLA_TOKEN")
    with pytest.raises(ValueError):
        cola.peticion("/api/chat", {}, http=falso())
