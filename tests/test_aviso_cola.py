import json
from datetime import datetime, timedelta

from asistente import aviso_cola, bazarr, cola_gpu
from asistente.aviso_cola import avisos, resumen, texto_duracion


def P(tipo, motivo="x", cortado=None):
    return {"evento": "pausa", "tipo": tipo, "motivo": motivo, "t": "2026-11-24T10:00:00",
            "cortado": cortado or []}


def C(tipo, motivo="y"):
    return {"evento": "cambio", "tipo": tipo, "motivo": motivo, "t": "2026-11-24T10:10:00"}


def R(tipo, dur=85):
    return {"evento": "reanuda", "tipo": tipo, "motivo": "z", "t": "2026-11-24T11:25:00", "duracion_min": dur}


def test_pausa_por_juego_avisa():
    out = avisos([P("juego", "Juego.exe", ["transcripción de Whisper"])])
    assert out == ["⏸️ Cola de GPU en pausa: juego abierto (Juego.exe). Cortado: transcripción de Whisper."]
    assert "nada en curso" in avisos([P("proyecto")])[0]


def test_pausa_por_ollama_no_avisa():
    assert avisos([P("ollama")]) == []


def test_reanuda_tras_pausa_ollama_no_avisa():
    assert avisos([P("ollama"), R("ollama")]) == []


def test_reanuda_tras_ollama_que_paso_a_juego_avisa():
    out = avisos([P("ollama"), C("juego", "J.exe"), R("ollama")])
    assert len(out) == 2 and out[0].startswith("⏸️ Cola de GPU sigue en pausa, ahora por juego abierto (J.exe)")
    assert out[1].startswith("▶️ Cola de GPU reanudada tras 1 h 25 min. Relanzados Whisper")


def test_cambio_a_proyecto_avisa():
    assert avisos([C("proyecto", "llama-server.exe")]) == [
        "⏸️ Cola de GPU sigue en pausa, ahora por proyecto usando la GPU (llama-server.exe)."]


def test_resumen_vacio_si_no_paso_nada():
    assert resumen([], {"hechas": 0, "fallidas": 0}, 0, 4) == ""


def test_resumen_cuenta_pausas_de_ollama():
    out = resumen([P("ollama"), R("ollama", 6)], {"hechas": 3, "fallidas": 1}, 2, 4)
    assert out == ("📋 Cola de GPU, últimas 4 h: 2 subtítulos de Whisper, 3 traducciones hechas, "
                   "1 fallidas; 1 pausas (ollama 1× 6 min).")


def test_resumen_con_errores_y_bazarr_caido():
    ev = [{"evento": "error", "paso": "a", "detalle": "d", "t": "2026-11-24T10:00:00"}] * 2
    out = resumen(ev, {"hechas": 0, "fallidas": 0}, None, 4)
    assert "? subtítulos de Whisper" in out and out.endswith("sin pausas; 2 errores.")


def test_texto_duracion():
    assert texto_duracion(85) == "1 h 25 min"
    assert texto_duracion(6) == "6 min"
    assert texto_duracion(120) == "2 h"


def _cfg(monkeypatch, tmp_path):
    monkeypatch.setattr(aviso_cola, "cargar_config", lambda: {"cola_gpu": {
        "resumen_h": 4, "whisper_dir": str(tmp_path / "w")}})


def test_primer_uso_no_avisa_del_pasado(tmp_path, monkeypatch, capsys):
    _cfg(monkeypatch, tmp_path)
    cola_gpu.registrar([P("juego", "Viejo.exe")])
    assert aviso_cola.main() == 0
    assert capsys.readouterr().out == ""
    cur = json.loads((tmp_path / "cola_gpu_aviso.json").read_text(encoding="utf-8"))
    assert cur["offset"] == (tmp_path / "cola_gpu_eventos.jsonl").stat().st_size
    cola_gpu.registrar([P("juego", "Nuevo.exe")])
    aviso_cola.main()
    assert "Nuevo.exe" in capsys.readouterr().out
    aviso_cola.main()  # sin eventos nuevos: silencio
    assert capsys.readouterr().out == ""


def test_pausa_avisada_persiste_entre_ejecuciones(tmp_path, monkeypatch, capsys):
    _cfg(monkeypatch, tmp_path)
    aviso_cola.main()
    cola_gpu.registrar([P("ollama"), C("juego")])
    aviso_cola.main()
    capsys.readouterr()
    cola_gpu.registrar([R("ollama")])
    aviso_cola.main()
    assert "reanudada" in capsys.readouterr().out


def test_resumen_periodico_con_logs_de_dos_meses(tmp_path, monkeypatch):
    _cfg(monkeypatch, tmp_path)
    ahora = datetime(2026, 12, 1, 2, 0)
    desde = datetime(2026, 11, 30, 21, 0)
    logs = tmp_path / "w" / "logs"
    logs.mkdir(parents=True)
    (logs / "subs-202611.log").write_text(
        "2026-11-30T20:00:00   terminada en 3 min\n"
        "2026-11-30T22:00:00   terminada en 3 min\n"
        "2026-11-30T23:00:00   FALLO en 1 min: x\n", encoding="utf-8")
    (logs / "subs-202612.log").write_text("2026-12-01T01:00:00   terminada en 3 min\n", encoding="utf-8")
    (tmp_path / "cola_gpu_aviso.json").write_text(json.dumps(
        {"offset": 0, "ultimo_resumen": desde.isoformat(), "pausa_avisada": False}), encoding="utf-8")

    def sin_url(d):
        raise RuntimeError("sin url")
    monkeypatch.setattr(bazarr, "historial_whisper", sin_url)
    assert aviso_cola.ejecutar(ahora) == [
        "📋 Cola de GPU, últimas 5 h: ? subtítulos de Whisper, 2 traducciones hechas, 1 fallidas; sin pausas."]


def _ev(kind, hora, tipo="juego", dur=0):
    return {"evento": kind, "tipo": tipo, "motivo": "m", "t": f"2026-11-24T{hora}:00", "duracion_min": dur}


NADA = {"hechas": 0, "fallidas": 0}


def test_pausa_a_caballo_de_dos_resumenes_cuenta_en_ambos():
    pausa, reanuda = _ev("pausa", "09:00"), _ev("reanuda", "11:00", dur=120)
    d = lambda h: datetime(2026, 11, 24, h)  # noqa: E731
    # Ventana 1 (08-10): la pausa sigue abierta -> hasta 'ahora' (1 h)
    assert "1 pausas (juego 1× 1 h)" in resumen([pausa], NADA, 0, 2, d(8), d(10))
    # Ventana 2 (10-14): la reanudación cae dentro; solo cuenta de 10 a 11 (1 h)
    assert "1 pausas (juego 1× 1 h)" in resumen([pausa, reanuda], NADA, 0, 4, d(10), d(14))
    # Ventana 3 (11-15): la pausa ya terminó, no cuenta
    assert resumen([pausa, reanuda], NADA, 0, 4, d(11), d(15)) == ""


def test_pausa_en_curso_cuenta_hasta_ahora():
    d = lambda h, m=0: datetime(2026, 11, 24, h, m)  # noqa: E731
    out = resumen([_ev("pausa", "12:00", "proyecto")], NADA, 0, 4, d(8), d(13, 25))
    assert "1 pausas (proyecto 1× 1 h 25 min)" in out


def _err(hora):
    return {"evento": "error", "paso": "whisper", "detalle": "d", "t": f"2026-11-24T{hora}:00.123456"}


_BASE_REANUDA = ("▶️ Cola de GPU reanudada tras 1 h 25 min. "
                 "Relanzados Whisper y las búsquedas pendientes de Bazarr.")


def test_reanuda_con_errores_posteriores_lo_dice():
    out = avisos([P("juego"), R("juego"), _err("11:25")])
    assert out[1] == _BASE_REANUDA + " (con errores)"


def test_reanuda_sin_errores_o_con_errores_ajenos_texto_exacto():
    assert avisos([P("juego"), R("juego")])[1] == _BASE_REANUDA
    assert avisos([P("juego"), _err("10:30"), R("juego")])[1] == _BASE_REANUDA  # error anterior
    out = avisos([P("juego"), R("juego"), {**P("ollama"), "t": "2026-11-24T11:30:00"}, _err("11:31")])
    assert out[1] == _BASE_REANUDA  # error tras la siguiente pausa


def test_pausa_manual_no_avisa():
    assert avisos([P("manual", "pausa manual")]) == []
