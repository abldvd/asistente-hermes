from datetime import datetime, timedelta

from asistente import compuerta
from asistente.cola import Disponibilidad as D_
from asistente.compuerta import decidir

D = datetime(2026, 11, 16)


def h(hora, minuto=0, dia=16):
    return datetime(2026, 11, dia, hora, minuto)


def test_libre_ejecuta():
    assert decidir("t", h(8), D_.LIBRE, {})[0] == "EJECUTAR"


def test_ocupada_parada_error_esperan_y_registran_primer_intento():
    for disp in (D_.OCUPADA, D_.PARADA, D_.ERROR, D_.ERROR_TLS):
        decision, est = decidir("t", h(8), disp, {})
        assert decision == "ESPERAR"
        assert est["primer_intento"] == h(8).isoformat()


def test_juego_espera():
    assert decidir("t", h(8), D_.JUEGO, {})[0] == "ESPERAR"


def test_apagado_espera():
    assert decidir("t", h(8), D_.APAGADO, {})[0] == "ESPERAR"


def test_avisa_una_vez_a_las_24h():
    _, est = decidir("t", h(8), D_.JUEGO, {})
    decision, est = decidir("t", h(8, 1, dia=17), D_.JUEGO, est)
    assert decision == "AVISAR"
    assert decidir("t", h(8, 31, dia=17), D_.JUEGO, est)[0] == "ESPERAR"


def test_no_avisa_antes_de_las_24h():
    _, est = decidir("t", h(8), D_.JUEGO, {})
    assert decidir("t", h(7, 59, dia=17), D_.JUEGO, est)[0] == "ESPERAR"


def test_nunca_salta_pasado_el_aviso():
    _, est = decidir("t", h(8), D_.JUEGO, {})
    decisiones = []
    for dia in (18, 20, 25):
        decision, est = decidir("t", h(8, dia=dia), D_.JUEGO, est)
        decisiones.append(decision)
    assert decisiones == ["AVISAR", "ESPERAR", "ESPERAR"]


def test_hecho_hoy():
    est = {"fecha": "2026-11-16", "primer_intento": None, "hecho": True, "avisado": False}
    assert decidir("t", h(9), D_.LIBRE, est)[0] == "HECHO"


def test_hecho_ayer_no_bloquea_hoy():
    est = {"fecha": "2026-11-15", "primer_intento": None, "hecho": True, "avisado": False}
    assert decidir("t", h(8), D_.LIBRE, est)[0] == "EJECUTAR"


def test_la_espera_cruza_medianoche_y_al_quedar_libre_ejecuta():
    _, est = decidir("t", datetime(2026, 11, 15, 23, 0), D_.JUEGO, {})
    decision, est = decidir("t", h(0, 30), D_.LIBRE, est)
    assert decision == "EJECUTAR" and est["primer_intento"] is None


def test_aviso_aviso_h_configurable():
    _, est = decidir("t", h(8), D_.JUEGO, {})
    assert decidir("t", h(10, 1), D_.JUEGO, est, aviso_h=2)[0] == "AVISAR"


def test_cli_codigos_y_marcar_hecho(monkeypatch, capsys):
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.LIBRE)
    assert compuerta.main(["--tarea", "prueba"]) == 0
    assert "DECISION: EJECUTAR" in capsys.readouterr().out
    assert compuerta.main(["--tarea", "prueba", "--hecho"]) == 0
    assert compuerta.main(["--tarea", "prueba"]) == 12
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.JUEGO)
    assert compuerta.main(["--tarea", "otra"]) == 10


def test_codigo_avisar_es_13():
    assert compuerta.CODIGOS["AVISAR"] == 13 and "SALTAR" not in compuerta.CODIGOS


# ---- marca "en curso" y --hecho tras medianoche ----
import os

from asistente.estado import escribir_json, leer_json

CFG_T = {"aviso_h": 24, "en_curso_max_h": 3}


def _sin_impedimentos(monkeypatch):
    monkeypatch.setattr(compuerta, "cargar_config", lambda: dict(CFG_T))
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.LIBRE)


def test_en_curso_vivo_devuelve_en_curso():
    assert decidir("t", h(9), D_.LIBRE, {}, en_curso_vivo=True)[0] == "EN_CURSO"


def test_en_curso_no_tapa_hecho():
    est = {"fecha": "2026-11-16", "primer_intento": None, "hecho": True, "avisado": False}
    assert decidir("t", h(9), D_.LIBRE, est, en_curso_vivo=True)[0] == "HECHO"


def test_codigo_en_curso_es_silencio():
    assert compuerta.CODIGOS["EN_CURSO"] == 12


def test_hecho_tras_medianoche_marca_el_dia_de_inicio():
    escribir_json("compuerta_t", {"fecha": "2026-11-16", "primer_intento": None, "hecho": False,
                                  "avisado": False, "en_curso": {"pid": 1, "desde": "2026-11-16T23:50:00"}})
    compuerta.marcar_hecho("t", datetime(2026, 11, 17, 0, 20))
    est = leer_json("compuerta_t", {})
    assert est["fecha"] == "2026-11-16" and est["hecho"] is True and "en_curso" not in est


def test_hecho_sin_marca_con_estado_de_ayer_marca_hoy():
    escribir_json("compuerta_t", {"fecha": "2026-11-26", "primer_intento": "2026-11-26T08:00:00",
                                  "hecho": True, "avisado": False})
    compuerta.marcar_hecho("t", datetime(2026, 11, 27, 9, 0))
    est = leer_json("compuerta_t", {})
    assert est["fecha"] == "2026-11-27" and est["hecho"] is True


def test_ejecutar_deja_marca_en_curso(monkeypatch):
    _sin_impedimentos(monkeypatch)
    assert compuerta.consultar("t")[0] == "EJECUTAR"
    assert leer_json("compuerta_t", {})["en_curso"]["pid"] == os.getpid()


def _marca_ajena(desde: datetime):
    escribir_json("compuerta_t", {"fecha": desde.date().isoformat(), "primer_intento": None,
                                  "hecho": False, "avisado": False,
                                  "en_curso": {"pid": os.getpid() + 100000, "desde": desde.isoformat()}})


def test_marca_viva_de_otro_proceso_bloquea(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta, "_pid_vivo", lambda pid: True)
    _marca_ajena(datetime.now())
    assert compuerta.consultar("t")[0] == "EN_CURSO"


def test_marca_huerfana_no_bloquea(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta, "_pid_vivo", lambda pid: False)
    _marca_ajena(datetime.now())
    assert compuerta.consultar("t")[0] == "EJECUTAR"


def test_marca_caducada_no_bloquea(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta, "_pid_vivo", lambda pid: True)
    _marca_ajena(datetime.now() - timedelta(hours=4))
    assert compuerta.consultar("t")[0] == "EJECUTAR"


def test_mismo_proceso_no_se_bloquea(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta, "_pid_vivo", lambda pid: True)
    assert compuerta.consultar("t")[0] == "EJECUTAR"
    assert compuerta.consultar("t")[0] == "EJECUTAR"


def test_terminar_borra_marca_sin_hecho(monkeypatch):
    _sin_impedimentos(monkeypatch)
    compuerta.consultar("t")
    compuerta.terminar("t")
    est = leer_json("compuerta_t", {})
    assert "en_curso" not in est and est["hecho"] is False


def test_pid_vivo_propio():
    assert compuerta._pid_vivo(os.getpid()) is True


def test_consultar_espera_si_la_cola_esta_ocupada(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.OCUPADA)
    assert compuerta.consultar("t") == ("ESPERAR", "la cola de IA está ocupada")


def test_usa_gpu_false_ignora_la_cola(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.JUEGO)
    assert compuerta.consultar("t", usa_gpu=False)[0] == "EJECUTAR"


def _pc_falso(monkeypatch, resultado="DESPERTANDO"):
    llamadas = []

    def asegurar(ahora, estado, puede_despertar=True):
        llamadas.append(puede_despertar)
        return resultado, {**estado, "despertado_en": ahora.isoformat()}

    monkeypatch.setattr(compuerta.pc, "asegurar_encendido", asegurar)
    return llamadas


def test_apagado_enciende_el_pc_y_espera(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.APAGADO)
    llamadas = _pc_falso(monkeypatch)
    decision, motivo = compuerta.consultar("correo", puede_despertar=True, ahora=h(7))
    assert decision == "ESPERAR" and "PC" in motivo and llamadas == [True]
    assert leer_json("pc", {})["despertado_en"]


def test_apagado_sin_permiso_espera_sin_tocar_el_pc(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.APAGADO)
    llamadas = _pc_falso(monkeypatch)
    assert compuerta.consultar("t") == ("ESPERAR", "el PC está apagado")
    assert llamadas == []


def test_apagado_que_ya_responde_ejecuta(monkeypatch):
    _sin_impedimentos(monkeypatch)
    respuestas = iter([D_.APAGADO, D_.LIBRE])
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: next(respuestas))
    monkeypatch.setattr(compuerta.pc, "asegurar_encendido", lambda ahora, estado, puede_despertar=True: ("LISTO", estado))
    assert compuerta.consultar("correo", puede_despertar=True, ahora=h(7))[0] == "EJECUTAR"


def test_no_responde_avisa_con_el_texto_del_pc(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.APAGADO)
    _pc_falso(monkeypatch, "NO_RESPONDE")
    assert compuerta.consultar("correo", puede_despertar=True, ahora=h(7)) == ("AVISAR", compuerta.pc.AVISO_NO_ENCIENDE)


def test_configuracion_incompleta_espera_y_deja_log(monkeypatch, caplog):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.APAGADO)

    def sin_entorno(*a, **k):
        raise ValueError("falta AGENTE_URL")

    monkeypatch.setattr(compuerta.pc, "asegurar_encendido", sin_entorno)
    assert compuerta.consultar("correo", puede_despertar=True, ahora=h(7))[0] == "ESPERAR"
    assert "falta AGENTE_URL" in caplog.text


def test_el_despertar_no_se_repite_ni_se_extiende_a_otros_cron(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.APAGADO)
    llamadas = _pc_falso(monkeypatch)
    for tarea, ahora in (
        ("empleo", h(8)), ("noticias-wiki", h(8)), ("pc", h(8)),
        ("correo", h(7, 30)), ("noticias", h(19)),
    ):
        assert compuerta.consultar(tarea, puede_despertar=True, ahora=ahora)[0] == "ESPERAR"
    assert llamadas == []
    for tarea, ahora in (("correo", h(7)), ("noticias", h(8, 30)), ("cerebro", h(4, 15))):
        assert compuerta.consultar(tarea, puede_despertar=True, ahora=ahora)[0] == "ESPERAR"
        assert compuerta.consultar(tarea, puede_despertar=True, ahora=ahora)[0] == "ESPERAR"
    assert llamadas == [True, True, True]
    compuerta.consultar("correo", puede_despertar=True, ahora=h(7, dia=17))
    assert llamadas == [True, True, True, True]


def test_consultar_avisa_con_texto_a_las_24h(monkeypatch):
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.JUEGO)
    desde = datetime.now() - timedelta(hours=24, minutes=1)
    escribir_json("compuerta_t", {"fecha": datetime.now().date().isoformat(), "primer_intento": desde.isoformat(),
                                  "hecho": False, "avisado": False})
    decision, texto = compuerta.consultar("t")
    assert decision == "AVISAR" and texto == "Llevo 24 h sin poder hacer t: hay un juego abierto"
    assert compuerta.consultar("t")[0] == "ESPERAR"
