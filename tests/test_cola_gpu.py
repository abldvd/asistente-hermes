import json
from datetime import datetime, timedelta

from asistente import cola_gpu, pausa_manual
from asistente.cola_gpu import decidir
from asistente.gpu_uso import Ocupante

T0 = datetime(2026, 11, 24, 12, 0)
M = timedelta(minutes=1)
ACTIVA = {"estado": "activa", "tipo": None, "motivo": None, "desde": T0.isoformat(), "libre_desde": None}


def _pausada(tipo="juego", motivo="x.exe", libre=None):
    return {"estado": "pausada", "tipo": tipo, "motivo": motivo, "desde": T0.isoformat(),
            "libre_desde": libre.isoformat() if libre else None}


def test_juego_pausa_al_momento():
    est, ev = decidir(ACTIVA, [Ocupante("juego", "eldenring.exe")], T0, 3)
    assert est["estado"] == "pausada"
    assert len(ev) == 1
    assert ev[0]["evento"] == "pausa" and ev[0]["tipo"] == "juego" and ev[0]["motivo"] == "eldenring.exe"


def test_no_reanuda_antes_de_3_min():
    est, ev = decidir(_pausada(), [], T0, 3)
    est, ev = decidir(est, [], T0 + 2 * M, 3)
    assert est["estado"] == "pausada" and ev == []


def test_reanuda_tras_3_min_libre():
    est, _ = decidir(_pausada(), [], T0, 3)
    est, ev = decidir(est, [], T0 + 3 * M, 3)
    assert est["estado"] == "activa"
    assert len(ev) == 1 and ev[0]["evento"] == "reanuda" and ev[0]["duracion_min"] == 3


def test_oscilacion_reinicia_contador():
    est, _ = decidir(_pausada(), [], T0, 3)
    est, _ = decidir(est, [Ocupante("juego", "x.exe")], T0 + 2 * M, 3)
    est, _ = decidir(est, [], T0 + 3 * M, 3)
    est, ev = decidir(est, [], T0 + 5 * M, 3)
    assert est["estado"] == "pausada" and ev == []
    est, ev = decidir(est, [], T0 + 6 * M, 3)
    assert est["estado"] == "activa" and ev[0]["evento"] == "reanuda"


def test_ollama_a_juego_emite_cambio():
    est, _ = decidir(ACTIVA, [Ocupante("ollama", "ollama")], T0, 3)
    est, ev = decidir(est, [Ocupante("ollama", "ollama"), Ocupante("juego", "g.exe")], T0 + M, 3)
    assert [e["evento"] for e in ev] == ["cambio"] and ev[0]["tipo"] == "juego"
    est, ev = decidir(est, [Ocupante("juego", "g.exe"), Ocupante("ollama", "ollama")], T0 + 2 * M, 3)
    assert ev == []


def test_juego_domina_sobre_ollama():
    est, _ = decidir(ACTIVA, [Ocupante("ollama", "ollama"), Ocupante("juego", "g.exe")], T0, 3)
    assert est["tipo"] == "juego" and est["motivo"] == "g.exe"


def test_conserva_claves_desconocidas():
    est, _ = decidir({**ACTIVA, "cortado": ["a"]}, [Ocupante("juego", "g.exe")], T0, 3)
    assert est["cortado"] == ["a"]


def test_estado_en_disco_sobrevive_reinicio(tmp_path, monkeypatch):
    monkeypatch.setenv("ASISTENTE_ESTADO", str(tmp_path))
    cola_gpu.guardar(_pausada(libre=T0))
    est, ev = decidir(cola_gpu.cargar(), [], T0 + 3 * M, 3)
    assert est["estado"] == "activa" and ev[0]["evento"] == "reanuda"


def test_registrar_y_pausada(tmp_path, monkeypatch):
    monkeypatch.setenv("ASISTENTE_ESTADO", str(tmp_path))
    assert cola_gpu.pausada() is False
    cola_gpu.registrar([{"evento": "pausa"}, {"evento": "reanuda"}])
    assert len((tmp_path / "cola_gpu_eventos.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_cli_estado_codigos(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ASISTENTE_ESTADO", str(tmp_path))
    assert cola_gpu.main(["estado"]) == 0
    assert capsys.readouterr().out.strip() == "ACTIVA"
    cola_gpu.guardar(_pausada("juego", "g.exe"))
    assert cola_gpu.main(["estado"]) == 10
    assert capsys.readouterr().out.strip() == "PAUSADA — juego: g.exe"


def test_manual_domina_y_no_reanuda_sin_ocupantes():
    est, _ = decidir(ACTIVA, [Ocupante("juego", "g.exe"), Ocupante("manual", "pausa manual")], T0, 3)
    assert est["tipo"] == "manual"
    est, _ = decidir(est, [Ocupante("manual", "pausa manual")], T0 + 10 * M, 3)
    assert est["estado"] == "pausada"


def test_quitar_manual_reanuda_en_la_siguiente_vuelta():
    est, ev = decidir(_pausada("manual", "pausa manual"), [], T0 + M, 3)
    assert est["estado"] == "activa"
    assert [e["evento"] for e in ev] == ["reanuda"]


def test_quitar_manual_con_juego_sigue_pausada_por_juego():
    est, ev = decidir(_pausada("manual", "pausa manual"), [Ocupante("juego", "g.exe")], T0 + M, 3)
    assert est["estado"] == "pausada" and est["tipo"] == "juego"
    assert [e["evento"] for e in ev] == ["cambio"]


def test_cli_pausar_reanudar_y_json(capsys):
    assert cola_gpu.main(["pausar"]) == 0
    assert pausa_manual.activa()
    capsys.readouterr()
    codigo = cola_gpu.main(["estado", "--json"])
    datos = json.loads(capsys.readouterr().out)
    assert codigo == 0
    assert datos["manual"] is not None
    assert set(datos) == {"estado", "tipo", "motivo", "desde", "manual", "cortado"}
    assert cola_gpu.main(["reanudar"]) == 0
    assert not pausa_manual.activa()
