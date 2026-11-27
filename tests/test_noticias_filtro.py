from datetime import date, datetime, timezone

from asistente.noticias import filtro
from asistente.noticias.modelo import Noticia

HOY = date(2026, 11, 27)
REPOS = ["ollama/ollama", "ggml-org/llama.cpp", "anthropics/claude-code"]


def n(titulo, url="https://x/a", puntos=10, texto="", i="n0"):
    return Noticia(i, "hn", titulo, url, datetime(2026, 11, 27, tzinfo=timezone.utc), puntos, texto)


def test_clave_url_normaliza():
    a = filtro.clave_url("https://www.Example.com/post/?utm_source=x&ref=hn#c")
    assert a == filtro.clave_url("https://example.com/post")
    assert filtro.clave_url("https://example.com/post?id=2") != a


def test_clave_titulo():
    assert filtro.clave_titulo("¡Nuevo  Modelo: Qwén 4!") == "nuevo modelo qwen 4"


def test_misma_historia_por_url_distinta_titulo_igual():
    r = filtro.nuevas([n("Qwen 4 released", "https://a/1", 5), n("Qwen 4 released!", "https://b/2", 50, i="n1")],
                      {}, HOY, REPOS)
    assert [x.id for x in r] == ["n1"]


def test_release_y_post_misma_version():
    rel = n("ollama/ollama v0.41.0", "https://github.com/ollama/ollama/releases/tag/v0.41.0", 0)
    post = n("Ollama v0.41.0 released with new engine", "https://news.example/o", 300, i="n1")
    assert filtro.clave_version(rel, REPOS) == filtro.clave_version(post, REPOS) == "ollama@0.41.0"
    assert len(filtro.nuevas([rel, post], {}, HOY, REPOS)) == 1


def test_build_de_llama_cpp():
    assert filtro.clave_version(n("ggml-org/llama.cpp b7123"), REPOS) == "llama.cpp@b7123"


def test_sin_version_no_hay_clave():
    assert filtro.clave_version(n("Ollama is great"), REPOS) is None


def test_utm_y_barra_final_misma_url():
    r = filtro.nuevas([n("A", "https://e.com/p/?utm_medium=s"), n("B", "https://e.com/p", i="n1")], {}, HOY, REPOS)
    assert len(r) == 1


def test_historial_bloquea_ayer_y_caduca_a_los_30():
    hist = filtro.registrar([n("Viejo titular", "https://e.com/v")], {}, date(2026, 11, 26), 30)
    assert filtro.nuevas([n("Otro", "https://e.com/v")], hist, HOY, REPOS) == []
    assert filtro.nuevas([n("Viejo titular", "https://e.com/z")], hist, HOY, REPOS) == []
    hist2 = filtro.registrar([], hist, date(2026, 12, 27), 30)
    assert hist2["urls"] == {} and hist2["titulos"] == {} and hist2["titulares"] == []


def test_titulares_previos_solo_dias_anteriores():
    hist = filtro.registrar([n("Ayer")], {}, date(2026, 11, 26), 30)
    hist = filtro.registrar([n("Hoy", "https://e.com/h")], hist, HOY, 30)
    hist = filtro.registrar([n("Hace una semana", "https://e.com/s")], hist, date(2026, 11, 20), 30)
    assert filtro.titulares_previos(hist, HOY, 3) == ["Ayer"]


def test_prefiltrar_prioriza_temas_y_respeta_tope():
    items = [n("Gatos", puntos=999, i="a"), n("Nuevo GGUF de Llama.cpp", puntos=5, i="b"),
             n("Claude Code hooks", puntos=50, texto="llama.cpp", i="c")]
    r = filtro.prefiltrar(items, ["llama.cpp", "GGUF", "Claude Code"], 2)
    assert [x.id for x in r] == ["c", "b"]


def test_prefiltrar_rellena_con_sin_temas():
    r = filtro.prefiltrar([n("Gatos", puntos=9, i="a"), n("Perros", puntos=99, i="b")], ["llm"], 5)
    assert [x.id for x in r] == ["b", "a"]
