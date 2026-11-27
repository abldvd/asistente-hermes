from pathlib import Path

from asistente import rutas


def test_python_de_venv_windows(tmp_path):
    exe = tmp_path / ".venv" / "Scripts" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert rutas.python_de_venv(tmp_path) == exe


def test_python_de_venv_posix(tmp_path):
    exe = tmp_path / ".venv" / "bin" / "python"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert rutas.python_de_venv(tmp_path) == exe


def test_python_de_venv_sin_venv_devuelve_posix(tmp_path):
    assert rutas.python_de_venv(tmp_path) == tmp_path / ".venv" / "bin" / "python"


def test_ruta_env_gana(monkeypatch, tmp_path):
    monkeypatch.setenv("PRUEBA_RUTA", str(tmp_path))
    assert rutas.ruta("/otra", "PRUEBA_RUTA") == tmp_path


def test_ruta_expande_usuario(monkeypatch):
    monkeypatch.delenv("PRUEBA_RUTA", raising=False)
    assert rutas.ruta("~/x", "PRUEBA_RUTA") == Path.home() / "x"
