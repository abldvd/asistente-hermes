import io
import json

import pytest

from asistente import openrouter


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def clave(monkeypatch):
    monkeypatch.setattr(openrouter, "_clave", lambda: "sk-test")


def test_pregunta_devuelve_el_texto_y_usa_el_modelo_configurado(monkeypatch, clave):
    enviados = []
    def urlopen(req, timeout):
        enviados.append(json.loads(req.data))
        return _Resp(json.dumps({"choices": [{"message": {"content": "4"}}]}).encode())
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    assert openrouter.preguntar("2+2", modelos=["m1"]) == (0, "4")
    assert enviados[0]["model"] == "m1" and enviados[0]["messages"][-1]["content"] == "2+2"
    assert enviados[0]["provider"] == {"zdr": True, "data_collection": "deny"}


def test_si_el_primero_falla_prueba_el_siguiente(monkeypatch, clave):
    usados = []
    def urlopen(req, timeout):
        m = json.loads(req.data)["model"]
        usados.append(m)
        if m == "m1":
            raise OSError("429")
        return _Resp(json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode())
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    assert openrouter.preguntar("x", modelos=["m1", "m2"]) == (0, "ok") and usados == ["m1", "m2"]


def test_todos_fallan_da_error_legible(monkeypatch, clave):
    def urlopen(req, timeout):
        raise OSError("429 rate limit")
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    codigo, msg = openrouter.preguntar("x", modelos=["m1"])
    assert codigo == 21 and "429" in msg and "sk-test" not in msg


def test_no_envia_secretos(monkeypatch, clave):
    monkeypatch.setattr(openrouter, "contiene_secreto", lambda p: True)
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", lambda *a, **k: pytest.fail("no debe llamar"))
    assert openrouter.preguntar("x", modelos=["m1"])[0] == 20


def test_la_clave_solo_sale_del_entorno(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-env")
    assert openrouter._clave() == "sk-env"
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert openrouter._clave() is None


def test_sin_clave(monkeypatch):
    monkeypatch.setattr(openrouter, "_clave", lambda: None)
    assert openrouter.preguntar("x", modelos=["m1"])[0] == 20


@pytest.mark.parametrize("texto", [
    "resume: hola, escribe a ana.perez@empresa.com",
    "From: Ana <ana@x.es>\nSubject: entrevista",
    "De: RRHH\nAsunto: oferta",
])
def test_rechaza_lo_que_parece_correo(monkeypatch, clave, texto):
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", lambda *a, **k: pytest.fail("no debe llamar"))
    codigo, msg = openrouter.preguntar(texto, modelos=["m1"])
    assert codigo == 20 and "privad" in msg


def test_prompt_file_solo_desde_su_carpeta(monkeypatch, capsys):
    from asistente.estado import estado_dir
    d = estado_dir() / "claude_cwd"
    d.mkdir(parents=True, exist_ok=True)
    (d / "p.txt").write_text("hola", encoding="utf-8")
    monkeypatch.setattr(openrouter, "preguntar", lambda p: pytest.fail("no debe llamar"))
    assert openrouter.main(["--prompt-file", str(d / "p.txt")]) == 20
    assert "openrouter" in capsys.readouterr().out



def _ok(contenido):
    return _Resp(json.dumps({"choices": [{"message": {"content": contenido}}]}).encode())


def test_esquema_envia_response_format_y_sistema(monkeypatch, clave):
    enviados = []
    def urlopen(req, timeout):
        enviados.append(json.loads(req.data))
        return _ok('{"a": 1}')
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    esquema = {"type": "object"}
    assert openrouter.preguntar("x", modelos=["m1"], sistema="S", esquema=esquema) == (0, '{"a": 1}')
    c = enviados[0]
    assert c["response_format"]["json_schema"]["schema"] == esquema
    assert c["messages"][0] == {"role": "system", "content": "S"}


def test_respuesta_no_json_pasa_al_siguiente_modelo(monkeypatch, clave):
    def urlopen(req, timeout):
        return _ok("hola" if json.loads(req.data)["model"] == "m1" else '{"a":1}')
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    assert openrouter.preguntar("x", modelos=["m1", "m2"], esquema={"type": "object"}) == (0, '{"a":1}')


def test_400_por_response_format_reintenta_sin_el(monkeypatch, clave):
    import urllib.error
    vistos = []
    def urlopen(req, timeout):
        c = json.loads(req.data)
        vistos.append("response_format" in c)
        if "response_format" in c:
            raise urllib.error.HTTPError(req.full_url, 400, "bad request", {}, None)
        return _ok('{"a": 1}')
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    assert openrouter.preguntar("x", modelos=["m1"], esquema={"type": "object"}) == (0, '{"a": 1}')
    assert vistos == [True, False]


def test_sin_esquema_no_manda_response_format(monkeypatch, clave):
    enviados = []
    def urlopen(req, timeout):
        enviados.append(json.loads(req.data))
        return _ok("texto libre")
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    assert openrouter.preguntar("x", modelos=["m1"]) == (0, "texto libre")
    assert "response_format" not in enviados[0]


def test_sistema_tambien_pasa_las_barreras(monkeypatch, clave):
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", lambda *a, **k: pytest.fail("no debe llamar"))
    assert openrouter.preguntar("x", modelos=["m1"], sistema="De: a@b.com")[0] == 20



def test_429_reintenta_tras_esperar(monkeypatch, clave):
    import urllib.error
    esperas, vistos = [], []
    def urlopen(req, timeout):
        vistos.append(1)
        if len(vistos) == 1:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
        return _ok('{"a": 1}')
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(openrouter.time, "sleep", lambda s: esperas.append(s))
    assert openrouter.preguntar("x", modelos=["m1"], esquema={"type": "object"}) == (0, '{"a": 1}')
    assert len(vistos) == 2 and esperas == [openrouter.ESPERA_429_S]


def test_429_persistente_pasa_al_siguiente(monkeypatch, clave):
    import urllib.error
    usados = []
    def urlopen(req, timeout):
        m = json.loads(req.data)["model"]
        usados.append(m)
        if m == "m1":
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
        return _ok("ok")
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(openrouter.time, "sleep", lambda s: None)
    assert openrouter.preguntar("x", modelos=["m1", "m2"]) == (0, "ok")
    assert usados == ["m1", "m1", "m2"]
