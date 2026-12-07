from pathlib import Path

from asistente import rutas


def test_python_de_venv_es_el_de_bin(tmp_path):
    assert rutas.python_de_venv(tmp_path) == tmp_path / ".venv" / "bin" / "python"


def test_ruta_env_gana(monkeypatch, tmp_path):
    monkeypatch.setenv("PRUEBA_RUTA", str(tmp_path))
    assert rutas.ruta("/otra", "PRUEBA_RUTA") == tmp_path


def test_ruta_expande_usuario(monkeypatch):
    monkeypatch.delenv("PRUEBA_RUTA", raising=False)
    assert rutas.ruta("~/x", "PRUEBA_RUTA") == Path.home() / "x"
