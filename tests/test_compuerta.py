from datetime import datetime

from asistente import compuerta
from asistente.compuerta import decidir

D = datetime(2026, 11, 16)


def h(hora, minuto=0, dia=16):
    return datetime(2026, 11, dia, hora, minuto)


def test_estado_vacio_sin_impedimentos_ejecuta():
    assert decidir("t", h(8), False, True, {}, 4)[0] == "EJECUTAR"


def test_juego_espera_y_registra_primer_intento():
    decision, est = decidir("t", h(8), True, True, {}, 4)
    assert decision == "ESPERAR"
    assert est["primer_intento"] == h(8).isoformat()


def test_falta_cuota_espera():
    assert decidir("t", h(8), False, False, {}, 4)[0] == "ESPERAR"


def test_pasado_el_maximo_se_salta_y_luego_ya_saltado():
    _, est = decidir("t", h(8), True, True, {}, 4)
    decision, est = decidir("t", h(12, 1), True, True, est, 4)
    assert decision == "SALTAR" and est["saltado"] is True
    assert decidir("t", h(12, 31), True, True, est, 4)[0] == "YA_SALTADO"


def test_hecho_hoy():
    est = {"fecha": "2026-11-16", "primer_intento": None, "hecho": True, "saltado": False}
    assert decidir("t", h(9), False, True, est, 4)[0] == "HECHO"


def test_saltado_ayer_no_bloquea_hoy():
    est = {"fecha": "2026-11-15", "primer_intento": "2026-11-15T08:00:00", "hecho": False, "saltado": True}
    assert decidir("t", h(8), False, True, est, 4)[0] == "EJECUTAR"


def test_retraso_que_cruza_medianoche():
    _, est = decidir("t", datetime(2026, 11, 15, 23, 0), True, True, {}, 4)
    assert decidir("t", h(0, 30), False, True, est, 4)[0] == "EJECUTAR"


def test_cli_codigos_y_marcar_hecho(monkeypatch, capsys):
    monkeypatch.setattr(compuerta, "_hay_juego_ahora", lambda cfg: False)
    assert compuerta.main(["--tarea", "prueba"]) == 0
    assert "DECISION: EJECUTAR" in capsys.readouterr().out
    assert compuerta.main(["--tarea", "prueba", "--hecho"]) == 0
    assert compuerta.main(["--tarea", "prueba"]) == 12
    monkeypatch.setattr(compuerta, "_hay_juego_ahora", lambda cfg: True)
    assert compuerta.main(["--tarea", "otra"]) == 10


def test_consultar_con_pausa_manual_espera(monkeypatch):
    from datetime import datetime as _dt
    from asistente import pausa_manual
    monkeypatch.setattr(compuerta, "cargar_config",
                        lambda: {"juegos": [], "umbral_gpu": 50, "retraso_max_h": 4})
    monkeypatch.setattr(compuerta, "_hay_juego_ahora", lambda cfg: False)
    pausa_manual.poner(_dt(2026, 11, 25, 10))
    assert compuerta.consultar("x") == ("ESPERAR", "pausa manual")


# ---- plan 3: marca "en curso", --hecho tras medianoche y pausa de la cola por proyecto ----
import os

from asistente.estado import escribir_json, leer_json

CFG_T = {"juegos": [], "umbral_gpu": 50, "retraso_max_h": 4, "en_curso_max_h": 3}


def _sin_impedimentos(monkeypatch):
    monkeypatch.setattr(compuerta, "cargar_config", lambda: dict(CFG_T))
    monkeypatch.setattr(compuerta, "_hay_juego_ahora", lambda cfg: False)


def test_en_curso_vivo_devuelve_en_curso():
    assert decidir("t", h(9), False, True, {}, 4, en_curso_vivo=True)[0] == "EN_CURSO"


def test_en_curso_no_tapa_hecho():
    est = {"fecha": "2026-11-16", "primer_intento": None, "hecho": True, "saltado": False}
    assert decidir("t", h(9), False, True, est, 4, en_curso_vivo=True)[0] == "HECHO"


def test_codigo_en_curso_es_silencio():
    assert compuerta.CODIGOS["EN_CURSO"] == 12


def test_hecho_tras_medianoche_marca_el_dia_de_inicio():
    escribir_json("compuerta_t", {"fecha": "2026-11-16", "primer_intento": None, "hecho": False,
                                  "saltado": False, "en_curso": {"pid": 1, "desde": "2026-11-16T23:50:00"}})
    compuerta.marcar_hecho("t", datetime(2026, 11, 17, 0, 20))
    est = leer_json("compuerta_t", {})
    assert est["fecha"] == "2026-11-16" and est["hecho"] is True and "en_curso" not in est


def test_hecho_sin_marca_con_estado_de_ayer_marca_hoy():
    escribir_json("compuerta_t", {"fecha": "2026-11-26", "primer_intento": "2026-11-26T08:00:00",
                                  "hecho": True, "saltado": False})
    compuerta.marcar_hecho("t", datetime(2026, 11, 27, 9, 0))
    est = leer_json("compuerta_t", {})
    assert est["fecha"] == "2026-11-27" and est["hecho"] is True


def test_ejecutar_deja_marca_en_curso(monkeypatch):
    _sin_impedimentos(monkeypatch)
    assert compuerta.consultar("t")[0] == "EJECUTAR"
    assert leer_json("compuerta_t", {})["en_curso"]["pid"] == os.getpid()


def _marca_ajena(desde: datetime):
    escribir_json("compuerta_t", {"fecha": desde.date().isoformat(), "primer_intento": None,
                                  "hecho": False, "saltado": False,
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
    from datetime import timedelta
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


def test_gpu_impedida_cuenta_proyecto_no_ollama(monkeypatch):
    from asistente import cola_gpu
    monkeypatch.setattr(compuerta, "_hay_juego_ahora", lambda cfg: False)
    monkeypatch.setattr(cola_gpu, "cargar", lambda: {"estado": "pausada", "tipo": "proyecto",
                                                     "motivo": "llama-server.exe"})
    assert compuerta.gpu_impedida(CFG_T) == ["proyecto en la GPU: llama-server.exe"]
    monkeypatch.setattr(cola_gpu, "cargar", lambda: {"estado": "pausada", "tipo": "ollama",
                                                     "motivo": "gemma4-64k"})
    assert compuerta.gpu_impedida(CFG_T) == []


def test_consultar_espera_por_proyecto(monkeypatch):
    from asistente import cola_gpu
    _sin_impedimentos(monkeypatch)
    monkeypatch.setattr(cola_gpu, "cargar", lambda: {"estado": "pausada", "tipo": "proyecto",
                                                     "motivo": "llama-server.exe"})
    assert compuerta.consultar("t") == ("ESPERAR", "proyecto en la GPU: llama-server.exe")


def test_usa_gpu_false_ignora_juego(monkeypatch):
    monkeypatch.setattr(compuerta, "cargar_config", lambda: dict(CFG_T))
    monkeypatch.setattr(compuerta, "_hay_juego_ahora", lambda cfg: True)
    assert compuerta.consultar("t", usa_gpu=False)[0] == "EJECUTAR"
