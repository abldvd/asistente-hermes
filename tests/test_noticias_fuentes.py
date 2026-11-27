import json
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

from asistente.noticias import fuentes

DATOS = Path(__file__).parent / "datos" / "noticias"
DESDE = datetime(2026, 11, 26, 8, 30, tzinfo=timezone.utc)


def leer(nombre):
    return (DATOS / nombre).read_bytes()


def get_fijo(nombre):
    return lambda url, cab: leer(nombre)


def test_reddit_usa_enlace_externo_y_descarta_viejos():
    r = fuentes.reddit(["LocalLLaMA"], DESDE, get_fijo("reddit.json"))
    assert [n.titulo for n in r] == ["New 8B model beats 70B", "Self post question"]
    assert r[0].url == "https://example.org/modelo-8b" and r[0].puntos == 900 and r[0].fuente == "reddit/LocalLLaMA"
    assert r[1].url == "https://www.reddit.com/r/LocalLLaMA/comments/def/y/"
    assert "@" not in r[1].texto


def test_reddit_url_de_la_api():
    vistas = []
    fuentes.reddit(["ClaudeAI"], DESDE, lambda u, c: vistas.append(u) or leer("reddit.json"))
    assert vistas == ["https://www.reddit.com/r/ClaudeAI/top.json?t=day&limit=25"]


def test_github_releases():
    r = fuentes.github_releases(["anthropics/claude-code"], DESDE, get_fijo("releases.json"))
    assert len(r) == 1 and r[0].titulo == "anthropics/claude-code v2.3.0" and r[0].texto == "Hooks nuevos"


def test_github_busqueda_filtra_estrellas():
    cfg = {"q": "llm", "dias": 7, "min_estrellas": 200, "max": 15}
    vistas = []
    r = fuentes.github_busqueda(cfg, DESDE, lambda u, c: vistas.append(u) or leer("busqueda.json"))
    assert [n.titulo for n in r] == ["acme/agente"] and r[0].puntos == 900
    assert "sort=stars" in vistas[0] and "created%3A%3E%3D2026-11-19" in vistas[0]


def test_hn_sin_url_usa_el_hilo():
    r = fuentes.hn({"consultas": ["LLM"], "min_puntos": 50}, DESDE, get_fijo("hn.json"))
    assert r[0].url == "https://example.com/cc23"
    assert r[1].url == "https://news.ycombinator.com/item?id=2"


def test_rss_y_atom():
    r = fuentes.rss(["https://blog.example/feed"], DESDE, get_fijo("feed_rss.xml"))
    assert [n.titulo for n in r] == ["Nuevo modelo abierto"] and r[0].texto == "Descripción"
    a = fuentes.rss(["https://atom.example/feed"], DESDE, get_fijo("feed_atom.xml"))
    assert a[0].url == "https://atom.example/e1" and a[0].fecha.tzinfo is not None


def test_fuente_que_falla_no_para_las_demas():
    def get(url, cab):
        if "reddit" in url:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
        if "algolia" in url:
            return leer("hn.json")
        return b"{}"
    cfg = {"fuentes": {"reddit": ["LocalLLaMA"], "hn": {"consultas": ["LLM"], "min_puntos": 50}}}
    items, errores = fuentes.recolectar(cfg, DESDE, get)
    assert {n.fuente for n in items} == {"hn"}
    assert any(e.startswith("reddit") and "429" in e for e in errores)
    assert [n.id for n in items] == [f"n{i}" for i in range(len(items))]


def test_html_en_vez_de_json_es_error_de_fuente():
    cfg = {"fuentes": {"github_releases": ["a/b"]}}
    items, errores = fuentes.recolectar(cfg, DESDE, lambda u, c: b"<html>bloqueado</html>")
    assert items == [] and errores and errores[0].startswith("github_releases")


def test_formato_raro_es_error_de_fuente():
    cfg = {"fuentes": {"hn": {"consultas": ["x"], "min_puntos": 1}}}
    items, errores = fuentes.recolectar(cfg, DESDE, lambda u, c: json.dumps({"hits": "no"}).encode())
    assert items == [] and errores[0].startswith("hn")


def test_rss_con_entidades_se_rechaza():
    bomba = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title></item></channel></rss>'
    items, errores = fuentes.recolectar({"fuentes": {"rss": ["https://x/feed"]}}, DESDE, lambda u, c: bomba)
    assert items == [] and "DOCTYPE" in errores[0]



def test_atom_prefiere_alternate_aunque_self_vaya_primero():
    xml = b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title>' \
          b'<link rel="self" href="https://e.com/self.xml"/><link rel="alternate" href="https://e.com/post"/>' \
          b'<updated>2026-11-27T02:00:00Z</updated></entry></feed>'
    assert fuentes.rss(["https://e.com/f"], DESDE, lambda u, c: xml)[0].url == "https://e.com/post"


def test_rss_fecha_menos_cero_y_sin_fecha():
    xml = b'<?xml version="1.0"?><rss><channel>' \
          b'<item><title>A</title><link>https://e.com/a</link><pubDate>Fri, 27 Nov 2026 07:00:00 -0000</pubDate></item>' \
          b'<item><title>B</title><link>https://e.com/b</link></item></channel></rss>'
    r = fuentes.rss(["https://e.com/f"], DESDE, lambda u, c: xml)
    assert [n.titulo for n in r] == ["A"] and r[0].fecha.tzinfo is not None


def test_titulo_con_version_npm_no_parece_correo():
    from asistente.openrouter import _PARECE_CORREO
    r = fuentes.hn({"consultas": ["x"], "min_puntos": 0}, DESDE, lambda u, c: json.dumps({"hits": [
        {"title": "Released @scope/sdk@1.2.3", "url": "https://e.com/x", "points": 9,
         "created_at": "2026-11-27T03:00:00Z", "objectID": "9"}]}).encode())
    assert not _PARECE_CORREO.search(r[0].titulo)



def test_bluesky_enlace_externo_sin_reposts_ni_viejos():
    vistas = []
    r = fuentes.bluesky({"cuentas": ["simonwillison.net"]}, DESDE,
                        lambda u, c: vistas.append(u) or leer("bluesky.json"))
    assert vistas == ["https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed"
                      "?actor=simonwillison.net&limit=30&filter=posts_no_replies"]
    assert [n.titulo for n in r] == ["Local LLMs in 2026", "Un post sin enlace con dos líneas"]
    assert r[0].url == "https://simonwillison.net/2026/Nov/27/local-llms/" and r[0].puntos == 150
    assert r[0].fuente == "bluesky/simonwillison.net"
    assert r[1].url == "https://bsky.app/profile/simonwillison.net/post/3bbb"


def test_hf_papers_votos_ventana_y_orden():
    vistas = []
    r = fuentes.hf_papers({"min_votos": 10, "max": 15}, DESDE, lambda u, c: vistas.append(u) or leer("hf_papers.json"))
    assert vistas == ["https://huggingface.co/api/daily_papers?limit=50"]
    assert [n.titulo for n in r] == ["Tiny Model Beats Big", "Sin resumen IA"]
    assert r[0].url == "https://huggingface.co/papers/2611.00001" and r[0].texto == "Resumen IA"
    assert r[1].texto == "Solo summary" and r[0].fuente == "hf_papers"


def test_hf_papers_respeta_max():
    r = fuentes.hf_papers({"min_votos": 0, "max": 1}, DESDE, get_fijo("hf_papers.json"))
    assert len(r) == 1 and r[0].puntos == 40


def test_recolectar_incluye_bluesky_y_hf():
    def get(url, cab):
        return leer("bluesky.json") if "bsky" in url else leer("hf_papers.json")
    cfg = {"fuentes": {"bluesky": {"cuentas": ["simonwillison.net"]}, "hf_papers": {"min_votos": 10, "max": 15}}}
    items, errores = fuentes.recolectar(cfg, DESDE, get)
    assert errores == [] and {n.fuente for n in items} == {"bluesky/simonwillison.net", "hf_papers"}



def test_http_get_descomprime_gzip(monkeypatch):
    import gzip
    import io

    class Resp(io.BytesIO):
        headers = {"Content-Encoding": "gzip"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(fuentes.urllib.request, "urlopen", lambda req, timeout: Resp(gzip.compress(b"<rss/>")))
    assert fuentes.http_get("https://x/feed", {}) == b"<rss/>"
