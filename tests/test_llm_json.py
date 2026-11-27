import io
import json

import pytest

from asistente import llm_json


class _Resp(io.BytesIO):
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
    enviados = []

    def urlopen(req, timeout):
        enviados.append((req.full_url, json.loads(req.data), timeout))
        return _Resp(json.dumps({"message": {"content": '{"ok": true}'}}).encode())

    monkeypatch.setattr(llm_json.urllib.request, "urlopen", urlopen)
    esquema = {"type": "object"}
    r = llm_json.local("http://h/api/chat", "m", [{"role": "user", "content": "x"}], esquema, timeout_s=5)
    assert r == {"ok": True}
    url, cuerpo, t = enviados[0]
    assert url == "http://h/api/chat" and t == 5
    assert cuerpo["format"] == esquema and cuerpo["stream"] is False and cuerpo["model"] == "m"
    assert "tools" not in cuerpo
