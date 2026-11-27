import json
from datetime import datetime
from pathlib import Path

import pytest

from asistente import empleo
from asistente.estado import leer_json

AHORA = datetime(2026, 11, 27, 9, 0)


def _of(p, t, e="Acme", u="Las Palmas"):
    return {"puntuacion": p, "titulo": t, "empresa": e, "ubicacion": u, "url": f"https://x/{p}"}


def _salida(tmp_path, puntuadas, plan_b=None):
    s = tmp_path / "jh" / "salidas" / "2026-11-27"
    s.mkdir(parents=True)
    (s / "puntuadas.json").write_text(json.dumps(puntuadas), encoding="utf-8")
    if plan_b is not None:
        (s / "plan_b.json").write_text(json.dumps(plan_b), encoding="utf-8")
    return s


@pytest.fixture
def cfg(monkeypatch, tmp_path):
    jh = tmp_path / "jh"
    jh.mkdir(exist_ok=True)
    (jh / "config.json").write_text(json.dumps({"umbral": 55}), encoding="utf-8")
    c = {"empleo": {"dir": str(jh), "desde": "08:00", "max_lineas": 5, "timeout_s": 60}}
    monkeypatch.setattr(empleo, "cargar_config", lambda: c)
    monkeypatch.delenv("JOB_HUNTER_DIR", raising=False)
    return jh


def test_resumen_cuenta_y_ordena(tmp_path):
    s = _salida(tmp_path, [_of(72, "ML Engineer"), _of(40, "Junior"), _of(60, "Data Scientist")])
    r = empleo.resumen(s, 55, 5)
    assert "3 ofertas puntuadas, 2 ≥ 55" in r
    assert r.index("72 ·") < r.index("60 ·")
    assert "Junior" not in r
    assert "https://x/72" in r
    assert str(s / "index.html") in r


def test_resumen_respeta_max_lineas(tmp_path):
    s = _salida(tmp_path, [_of(90 - i, f"O{i}") for i in range(8)])
    assert empleo.resumen(s, 55, 3).count("• ") == 3


def test_resumen_sin_plan_b(tmp_path):
    s = _salida(tmp_path, [_of(72, "ML")])
    assert "Plan B" not in empleo.resumen(s, 55, 5)


def test_resumen_con_plan_b(tmp_path):
    s = _salida(tmp_path, [_of(72, "ML")], [_of(65, "Auxiliar", "Lopesan"), _of(50, "Mozo")])
    assert "Plan B: 2 (mejor: 65 · Auxiliar — Lopesan)" in empleo.resumen(s, 55, 5)


def test_antes_de_desde_silencio(cfg, monkeypatch):
    llamado = []
    monkeypatch.setattr(empleo, "consultar", lambda *a, **k: llamado.append(1) or ("EJECUTAR", ""))
    assert empleo.ejecutar(datetime(2026, 11, 27, 7, 30)) == ""
    assert llamado == []


def test_ejecutar_espera_silencio(cfg, monkeypatch):
    monkeypatch.setattr(empleo, "consultar", lambda *a, **k: ("ESPERAR", "juego abierto"))
    assert empleo.ejecutar(AHORA, lanzar=lambda *a: pytest.fail("no debe lanzar")) == ""


def test_ejecutar_saltar_avisa(cfg, monkeypatch):
    monkeypatch.setattr(empleo, "consultar", lambda *a, **k: ("SALTAR", "juego abierto"))
    assert empleo.ejecutar(AHORA) == "⏭️ Job Hunter de hoy saltado: juego abierto"


def test_ejecutar_pide_cuota_de_claude(cfg, monkeypatch):
    vistos = []
    monkeypatch.setattr(empleo, "consultar", lambda t, **k: vistos.append((t, k)) or ("HECHO", ""))
    empleo.ejecutar(AHORA)
    assert vistos == [("empleo", {"requiere_claude": True})]


def test_ejecutar_lanza_y_marca_hecho(cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(empleo, "consultar", lambda *a, **k: ("EJECUTAR", ""))
    llamadas = []

    def lanzar(dir_jh, log, timeout_s):
        llamadas.append((dir_jh, log, timeout_s))
        _salida(tmp_path, [_of(72, "ML")])
        return 0

    r = empleo.ejecutar(AHORA, lanzar=lanzar)
    assert r.startswith("💼")
    assert llamadas == [(cfg, cfg / "logs" / "2026-11-27.log", 60)]
    assert leer_json("compuerta_empleo", {})["hecho"] is True


def test_ejecutar_fallo_informa_log(cfg, monkeypatch):
    monkeypatch.setattr(empleo, "consultar", lambda *a, **k: ("EJECUTAR", ""))
    r = empleo.ejecutar(AHORA, lanzar=lambda *a: 1)
    assert r.startswith("⚠️ Job Hunter falló (código 1)")
    assert str(cfg / "logs" / "2026-11-27.log") in r
    assert leer_json("compuerta_empleo", {})["hecho"] is True


def test_excepcion_borra_marca_y_avisa(cfg, monkeypatch):
    from asistente import compuerta
    monkeypatch.setattr(compuerta, "cargar_config",
                        lambda: {"juegos": [], "umbral_gpu": 50, "retraso_max_h": 4})
    monkeypatch.setattr(compuerta, "_hay_juego_ahora", lambda cfg: False)
    monkeypatch.setattr(compuerta, "_cuota_ok", lambda cfg: (True, ""))

    def lanzar(*a):
        raise OSError("sin disco")

    r = empleo.ejecutar_seguro(AHORA, lanzar=lanzar)
    assert r.startswith("⚠️ Job Hunter:") and "sin disco" in r
    assert "en_curso" not in leer_json("compuerta_empleo", {})


def test_lanzar_job_hunter_escribe_log(tmp_path, monkeypatch):
    import sys
    jh = tmp_path / "jh"
    (jh / "jobhunter").mkdir(parents=True)
    (jh / "jobhunter" / "__init__.py").write_text("")
    (jh / "jobhunter" / "run.py").write_text("print('hola ñ')\n", encoding="utf-8")
    monkeypatch.setattr(empleo, "python_de_venv", lambda d: Path(sys.executable))
    log = jh / "logs" / "2026-11-27.log"
    assert empleo.lanzar_job_hunter(jh, log, 60) == 0
    assert "hola ñ" in log.read_text(encoding="utf-8")
