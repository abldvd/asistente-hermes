import json

from asistente import secretos
from asistente.secretos import contiene_secreto


def test_prompt_con_un_secreto_se_detecta(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("OPENROUTER_API_KEY=sk-or-v1-abcdef123456\nVACIA=\nCORTA=abc\n", encoding="utf-8")
    monkeypatch.setattr(secretos, "ARCHIVOS_SECRETOS", [env])
    monkeypatch.setattr(secretos, "DIRS_SECRETOS_JSON", [])
    assert contiene_secreto("mira esto: sk-or-v1-abcdef123456")
    assert not contiene_secreto("nada que ocultar")


def test_valores_cortos_no_cuentan_como_secreto(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("CORTA=abc\n", encoding="utf-8")
    monkeypatch.setattr(secretos, "ARCHIVOS_SECRETOS", [env, tmp_path / "no-existe.env"])
    monkeypatch.setattr(secretos, "DIRS_SECRETOS_JSON", [])
    assert not contiene_secreto("abc")


def test_tokens_de_google_se_detectan(tmp_path, monkeypatch):
    g = tmp_path / "google"
    g.mkdir()
    (g / "token_seria.json").write_text(json.dumps(
        {"token": "ya29.tokendeaccesolargo", "refresh_token": "1//refrescolargo123", "client_id": "x"}),
        encoding="utf-8")
    (g / "client_secret.json").write_text(json.dumps({"installed": {"client_secret": "GOCSPX-secreto99"}}),
                                          encoding="utf-8")
    monkeypatch.setattr(secretos, "ARCHIVOS_SECRETOS", [])
    monkeypatch.setattr(secretos, "DIRS_SECRETOS_JSON", [g])
    for fuga in ("1//refrescolargo123", "ya29.tokendeaccesolargo", "GOCSPX-secreto99"):
        assert contiene_secreto(f"mira {fuga}")
