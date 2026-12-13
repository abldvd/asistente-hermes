import stat

import pytest

from asistente.google import cuentas
from asistente.google.cuentas import (CuentaNoAutorizada, SCOPES, cargar_correo_cfg, ruta_token,
                                      servicio, validar_cuenta)


def test_scopes_no_incluyen_envio():
    assert SCOPES == ["https://www.googleapis.com/auth/gmail.modify",
                      "https://www.googleapis.com/auth/calendar.events"]
    assert not any("gmail.send" in s or s.rstrip("/").endswith("mail.google.com") for s in SCOPES)


def test_cuenta_desconocida():
    with pytest.raises(ValueError):
        validar_cuenta("otra")
    assert validar_cuenta("seria") == "seria"


def test_ruta_token_en_secretos(monkeypatch):
    monkeypatch.delenv("ASISTENTE_SECRETOS", raising=False)
    assert ruta_token("seria").as_posix().endswith("secretos/google/token_seria.json")


def test_ruta_token_configurable(tmp_path, monkeypatch):
    monkeypatch.setenv("ASISTENTE_SECRETOS", str(tmp_path))
    assert ruta_token("personal") == tmp_path / "token_personal.json"


def test_servicio_sin_token_lanza_cuenta_no_autorizada(tmp_path, monkeypatch):
    monkeypatch.setenv("ASISTENTE_SECRETOS", str(tmp_path))
    with pytest.raises(CuentaNoAutorizada) as e:
        servicio("seria", "gmail")
    assert "autorizar --cuenta seria" in str(e.value)


def test_servicio_api_desconocida():
    with pytest.raises(ValueError):
        servicio("seria", "drive")


def test_config_correo_tiene_lista_blanca():
    cfg = cargar_correo_cfg()
    assert cfg["cuentas"]["seria"]["etiquetas_auto"] == ["Empleo", "Newsletters", "Música"]
    assert cfg["cuentas"]["personal"]["etiquetas_auto"] == [
        "GitHub", "Juegos", "Música", "Newsletters", "Redes/Facebook"]
    assert (cfg["max_correos"], cfg["max_cuerpo"], cfg["primera_ventana_h"]) == (40, 1200, 24)
    assert set(cfg["cuentas"]) == set(cuentas.CUENTAS)


def test_guardar_token_con_permisos_600_y_carpeta_700(tmp_path):
    ruta = tmp_path / "google" / "token_seria.json"
    cuentas.guardar_token(ruta, '{"token": "a"}')
    assert ruta.read_text(encoding="utf-8") == '{"token": "a"}'
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    assert stat.S_IMODE(ruta.parent.stat().st_mode) == 0o700
    assert list(ruta.parent.glob("*.tmp")) == []


def test_guardar_token_conserva_600_al_reescribir(tmp_path):
    ruta = tmp_path / "token_seria.json"
    ruta.write_text("viejo", encoding="utf-8")
    ruta.chmod(0o644)
    cuentas.guardar_token(ruta, "nuevo")
    assert ruta.read_text(encoding="utf-8") == "nuevo"
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
