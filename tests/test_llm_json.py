import io
import json

import pytest

from asistente import cola, llm_json


class _Resp(io.BytesIO):
    status = 200
    headers: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.mark.parametrize("texto", [
    '{"a": 1}',
    'Aquí va:\n```json\n{"a": 1}\n```\nListo.',
    'Respuesta: {"a": 1} fin',
])
def test_extraer_json_limpio_valla_y_ruido(texto):
    assert llm_json.extraer_json(texto) == {"a": 1}


@pytest.mark.parametrize("texto", ["hola", "", "[1, 2]", "{roto"])
def test_extraer_json_invalido_lanza(texto):
    with pytest.raises(ValueError):
        llm_json.extraer_json(texto)


def test_local_envia_format_y_parsea(monkeypatch):
    monkeypatch.setenv("COLA_URL", "https://cola.test")
    monkeypatch.setenv("COLA_TOKEN", "t")
    enviados = []

    def urlopen(req, timeout, context):
        enviados.append((req.full_url, json.loads(req.data), timeout))
        return _Resp(json.dumps({"message": {"content": '{"ok": true}'}}).encode())

    monkeypatch.setattr(cola.urllib.request, "urlopen", urlopen)
    esquema = {"type": "object"}
    r = llm_json.local("m", [{"role": "user", "content": "x"}], esquema, timeout_s=5)
    assert r == {"ok": True}
    url, cuerpo, t = enviados[0]
    assert url == "https://cola.test/api/chat" and t == 5
    assert cuerpo["format"] == esquema and cuerpo["stream"] is False and cuerpo["model"] == "m"
    assert "tools" not in cuerpo
