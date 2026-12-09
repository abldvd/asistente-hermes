import json
from datetime import datetime, timedelta, timezone

import pytest

from asistente import pc
from asistente.cola import Respuesta
from asistente.estado import escribir_json, leer_json

T0 = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
ARR = "2026-12-07T10:05:00+00:00"


@pytest.fixture(autouse=True)
def entorno(monkeypatch):
    monkeypatch.setenv("COLA_URL", "https://cola.test:11434")
    monkeypatch.setenv("COLA_TOKEN", "tok-cola")
    monkeypatch.setenv("RELE_URL", "https://rele.test")
    monkeypatch.setenv("RELE_TOKEN", "tok-rele")
    monkeypatch.setenv("AGENTE_URL", "https://agente.test:11438")
    monkeypatch.setenv("AGENTE_TOKEN", "tok-agente")
    monkeypatch.delenv("COLA_CA", raising=False)


def json_resp(estado, datos):
    return Respuesta(estado, {}, json.dumps(datos).encode())


def pc_apagado(*_a):
    raise ConnectionRefusedError()


def red(cola=None, rele=202, agente=None, apagar=202):
    """http falso de toda la red: cola, rele y agente. Guarda las llamadas."""
    llamadas = []

    def http(metodo, url, cabeceras, cuerpo, timeout_s, contexto):
        llamadas.append((metodo, url, cabeceras))
        if url.startswith("https://rele.test"):
            return Respuesta(rele, {}, b"")
        if url.startswith("https://agente.test"):
            if url.endswith("/estado"):
                if agente is None:
                    raise ConnectionRefusedError()
                return json_resp(200, agente)
            return json_resp(apagar, {"error": {"code": "sesion"}} if apagar == 409 else {})
        if cola is None:
            raise ConnectionRefusedError()
        return json_resp(200, {"estado": "activa", "tarea": None, "en_espera": [], "libre_desde": None})

    http.llamadas = llamadas
    http.posts_rele = lambda: [c for c in llamadas if c[0] == "POST" and "rele.test" in c[1]]
    return http


def estado_pc(**extra):
    return {"despertado_en": None, "encendido_por_hermes": False, "arranque": None,
            "sesion_vista": False, "aviso_no_responde": False, **extra}


def test_paquete_magico():
    p = pc.paquete_magico("aa:bb:cc:dd:ee:ff")
    assert len(p) == 102
    assert p[:6] == b"\xff" * 6
    assert p[6:] == bytes.fromhex("aabbccddeeff") * 16


def test_despertar_envia_bearer_y_devuelve_true_con_202():
    http = red(rele=202)
    assert pc.despertar(http) is True
    metodo, url, cab = http.llamadas[0]
    assert (metodo, url, cab["Authorization"]) == ("POST", "https://rele.test/despertar", "Bearer tok-rele")


@pytest.mark.parametrize("codigo", [401, 429, 500])
def test_despertar_false_si_no_es_202(codigo):
    assert pc.despertar(red(rele=codigo)) is False


def test_despertar_false_si_el_rele_no_responde():
    def http(*_a):
        raise ConnectionRefusedError()
    assert pc.despertar(http) is False


def test_estado_agente_devuelve_el_json():
    datos = {"sesion": False, "arranque": ARR}
    http = red(agente=datos)
    assert pc.estado_agente(http) == datos
    assert http.llamadas[0][2]["Authorization"] == "Bearer tok-agente"


def test_estado_agente_none_si_no_responde():
    assert pc.estado_agente(red(agente=None)) is None


def test_apagar_true_con_202_false_con_409():
    assert pc.apagar(red(apagar=202)) is True
    assert pc.apagar(red(apagar=409)) is False


def test_despierta_una_vez():
    http = red(cola=None)
    r1, est = pc.asegurar_encendido(T0, estado_pc(), http=http)
    r2, est = pc.asegurar_encendido(T0 + timedelta(minutes=1), est, http=http)
    assert (r1, r2) == ("DESPERTANDO", "DESPERTANDO")
    assert len(http.posts_rele()) == 1


def test_no_responde_avisa_una_vez():
    http = red(cola=None)
    _, est = pc.asegurar_encendido(T0, estado_pc(), http=http)
    r11, est = pc.asegurar_encendido(T0 + timedelta(minutes=11), est, http=http)
    r15, est = pc.asegurar_encendido(T0 + timedelta(minutes=15), est, http=http)
    assert r11 == "NO_RESPONDE"
    assert r15 == "DESPERTANDO"
    assert len(http.posts_rele()) == 1


def test_a_los_60_min_se_permite_otro_intento():
    http = red(cola=None)
    _, est = pc.asegurar_encendido(T0, estado_pc(), http=http)
    pc.asegurar_encendido(T0 + timedelta(minutes=11), est, http=http)
    r, est = pc.asegurar_encendido(T0 + timedelta(minutes=61), est, http=http)
    assert r == "DESPERTANDO"
    assert len(http.posts_rele()) == 2
    assert est["aviso_no_responde"] is False


def test_sin_permiso_para_despertar_no_llama_al_rele():
    http = red(cola=None)
    _, est = pc.asegurar_encendido(T0, estado_pc(despertado_en=T0.isoformat()), http=http, puede_despertar=False)
    pc.asegurar_encendido(T0 + timedelta(minutes=90), est, http=http, puede_despertar=False)
    assert http.posts_rele() == []


def test_cola_viva_sin_despertar_no_es_de_hermes():
    r, est = pc.asegurar_encendido(T0, estado_pc(), http=red(cola=True))
    assert r == "LISTO"
    assert est["encendido_por_hermes"] is False


def test_cola_viva_tras_despertar_marca_hermes_y_guarda_arranque():
    http = red(cola=True, agente={"sesion": False, "arranque": ARR})
    r, est = pc.asegurar_encendido(T0 + timedelta(minutes=3), estado_pc(despertado_en=T0.isoformat()), http=http)
    assert r == "LISTO"
    assert est["encendido_por_hermes"] is True
    assert est["arranque"] == ARR
    assert est["despertado_en"] is None and est["aviso_no_responde"] is False


def test_cola_viva_con_marca_de_hermes_no_la_pierde():
    est0 = estado_pc(encendido_por_hermes=True, arranque=ARR)
    _, est = pc.asegurar_encendido(T0, est0, http=red(cola=True))
    assert est["encendido_por_hermes"] is True


AG = {"sesion": False, "hubo_sesion": False, "arranque": ARR}
ELLA = estado_pc(encendido_por_hermes=True, arranque=ARR)


def test_apaga_tras_30_min():
    ok, _ = pc.decidir_apagado(T0, ELLA, AG, T0 - timedelta(minutes=30))
    assert ok is True


def test_no_apaga_a_los_29_min():
    ok, _ = pc.decidir_apagado(T0, ELLA, AG, T0 - timedelta(minutes=29))
    assert ok is False


def test_no_apaga_si_hubo_sesion():
    _, est = pc.decidir_apagado(T0, ELLA, {"sesion": True, "arranque": ARR}, T0 - timedelta(hours=2))
    assert est["sesion_vista"] is True
    ok, _ = pc.decidir_apagado(T0, est, AG, T0 - timedelta(hours=2))
    assert ok is False


def test_no_apaga_si_hubo_sesion_ya_cerrada():
    ok, est = pc.decidir_apagado(T0, ELLA, {**AG, "hubo_sesion": True}, T0 - timedelta(hours=2))
    assert ok is False
    assert est["sesion_vista"] is True


@pytest.mark.parametrize("campo", ["sesion", "hubo_sesion"])
def test_no_apaga_si_el_indicador_de_sesion_es_null(campo):
    ok, _ = pc.decidir_apagado(T0, ELLA, {**AG, campo: None}, T0 - timedelta(hours=2))
    assert ok is False


def test_no_apaga_si_falta_hubo_sesion():
    ok, _ = pc.decidir_apagado(T0, ELLA, {"sesion": False, "arranque": ARR}, T0 - timedelta(hours=2))
    assert ok is False


def test_cola_viva_con_arranque_anterior_al_despertar_no_es_de_hermes():
    http = red(cola=True, agente={"sesion": True, "hubo_sesion": True, "arranque": "2026-12-07T09:00:00+00:00"})
    r, est = pc.asegurar_encendido(T0 + timedelta(minutes=3), estado_pc(despertado_en=T0.isoformat()), http=http)
    assert r == "LISTO"
    assert est["encendido_por_hermes"] is False
    assert est["despertado_en"] is None and est["sesion_vista"] is False


def test_cola_viva_con_agente_mudo_tras_despertar_conserva_la_espera():
    est0 = estado_pc(despertado_en=T0.isoformat())
    r, est = pc.asegurar_encendido(T0 + timedelta(minutes=3), est0, http=red(cola=True, agente=None))
    assert r == "LISTO"
    assert est["despertado_en"] == T0.isoformat() and est["encendido_por_hermes"] is False


def test_sin_espera_y_sin_permiso_devuelve_apagado_sin_tocar_nada():
    r, est = pc.asegurar_encendido(T0, estado_pc(), http=red(cola=None), puede_despertar=False)
    assert r == "APAGADO" and est == estado_pc()


def test_no_apaga_si_no_lo_encendio():
    ok, _ = pc.decidir_apagado(T0, estado_pc(arranque=ARR), AG, T0 - timedelta(hours=2))
    assert ok is False


def test_arranque_distinto_anula():
    ok, est = pc.decidir_apagado(T0, ELLA, {"sesion": False, "arranque": "2026-12-07T12:00:00+00:00"},
                                 T0 - timedelta(hours=2))
    assert ok is False
    assert est["encendido_por_hermes"] is False


def test_trabajo_en_espera_no_apaga():
    ok, _ = pc.decidir_apagado(T0, ELLA, AG, None)
    assert ok is False


def test_decidir_apagado_no_muta_el_estado_recibido():
    pc.decidir_apagado(T0, ELLA, {"sesion": True, "arranque": ARR}, None)
    assert ELLA["sesion_vista"] is False


def cola_libre_desde(minutos):
    desde = (T0 - timedelta(minutes=minutos)).isoformat()

    def http(metodo, url, cabeceras, cuerpo, timeout_s, contexto):
        if "agente.test" in url:
            if metodo == "POST":
                return http.apagar
            return json_resp(200, AG)
        return json_resp(200, {"estado": "activa", "tarea": None, "en_espera": [], "libre_desde": desde})

    http.apagar = json_resp(202, {})
    return http


def test_ciclo_apaga_y_limpia_la_marca():
    escribir_json("pc", ELLA)
    assert pc.ciclo(T0, cola_libre_desde(31)) == ""
    est = leer_json("pc", None)
    assert est["encendido_por_hermes"] is False and est["arranque"] is None


def test_409_borra_la_marca():
    escribir_json("pc", ELLA)
    http = cola_libre_desde(31)
    http.apagar = json_resp(409, {"error": {"code": "sesion"}})
    assert pc.ciclo(T0, http) == ""
    assert leer_json("pc", None)["encendido_por_hermes"] is False


def test_ciclo_no_despierta_un_pc_apagado():
    http = red(cola=None)
    assert pc.ciclo(T0, http) == ""
    assert http.posts_rele() == []


def test_ciclo_no_reintenta_un_encendido_antiguo():
    escribir_json("pc", {"despertado_en": T0.isoformat()})
    http = red()
    for minutos in (5, 65, 70):
        pc.ciclo(T0 + timedelta(minutes=minutos), http)
    assert http.posts_rele() == []


def test_ciclo_avisa_una_vez_si_no_enciende():
    escribir_json("pc", estado_pc(despertado_en=T0.isoformat()))
    http = red(cola=None)
    assert pc.ciclo(T0 + timedelta(minutes=11), http) == "No he podido encender el PC"
    assert pc.ciclo(T0 + timedelta(minutes=16), http) == ""
