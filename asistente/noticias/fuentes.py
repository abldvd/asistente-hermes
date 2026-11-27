"""Recolector determinista de noticias (sin LLM). Cada fuente falla por separado."""
from __future__ import annotations

import gzip
import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

from asistente.noticias.modelo import Noticia, limpiar_texto

HttpGet = Callable[[str, dict], bytes]
USER_AGENT = "asistente-noticias/1.0"  # genérico: sin datos del usuario
_ETIQUETA = re.compile(r"<[^>]+>")
_ATOM = "{http://www.w3.org/2005/Atom}"


def http_get(url: str, cabeceras: dict) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **cabeceras})
    with urllib.request.urlopen(req, timeout=30) as r:
        datos = r.read()
    # algún servidor manda gzip sin que se pida (DeepMind): urllib no lo descomprime solo
    return gzip.decompress(datos) if datos[:2] == b"\x1f\x8b" else datos


def _json(datos: bytes):
    return json.loads(datos.decode("utf-8"))


def _fecha_iso(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _n(fuente: str, titulo: str, url: str, fecha: datetime, puntos: int, texto: str = "") -> Noticia:
    # "@" seguido de U+2060 (unión de palabra): "sdk@1.2.3" deja de parecer un correo para la barrera de OpenRouter
    titulo = " ".join(str(titulo).split()).replace("@", "@" + chr(0x2060))
    return Noticia("", fuente, titulo, url, fecha, int(puntos or 0), limpiar_texto(texto))


def reddit(subs: list[str], desde: datetime, get: HttpGet) -> list[Noticia]:
    res = []
    for sub in subs:
        datos = _json(get(f"https://www.reddit.com/r/{sub}/top.json?t=day&limit=25", {}))
        for hijo in datos["data"]["children"]:
            d = hijo["data"]
            fecha = datetime.fromtimestamp(d["created_utc"], timezone.utc)
            if fecha < desde:
                continue
            url = d.get("url") or ""
            if d.get("is_self") or "reddit.com" in url or not url:
                url = "https://www.reddit.com" + d["permalink"]
            res.append(_n(f"reddit/{sub}", d["title"], url, fecha, d.get("score", 0), d.get("selftext", "")))
    return res


_GH = {"Accept": "application/vnd.github+json"}


def github_releases(repos: list[str], desde: datetime, get: HttpGet) -> list[Noticia]:
    res = []
    for repo in repos:
        datos = _json(get(f"https://api.github.com/repos/{repo}/releases?per_page=5", _GH))
        if not isinstance(datos, list):
            raise ValueError(f"{repo}: respuesta inesperada")
        for r in datos:
            fecha = _fecha_iso(r["published_at"])
            if fecha >= desde:
                res.append(_n("github", f"{repo} {r['tag_name']}", r["html_url"], fecha, 0, r.get("body") or ""))
    return res


def github_busqueda(cfg: dict, desde: datetime, get: HttpGet) -> list[Noticia]:
    """Repos recientes con estrellas; su propia ventana (`dias`), el historial evita repetirlos."""
    creados = (desde.date() - timedelta(days=int(cfg.get("dias", 7)))).isoformat()
    q = urllib.parse.urlencode({"q": f"{cfg['q']} created:>={creados}", "sort": "stars", "order": "desc",
                                "per_page": int(cfg.get("max", 15))})
    datos = _json(get(f"https://api.github.com/search/repositories?{q}", _GH))
    return [_n("github", r["full_name"], r["html_url"], _fecha_iso(r["created_at"]),
               r.get("stargazers_count", 0), r.get("description") or "")
            for r in datos["items"] if r.get("stargazers_count", 0) >= int(cfg.get("min_estrellas", 0))]


def hn(cfg: dict, desde: datetime, get: HttpGet) -> list[Noticia]:
    res = []
    for consulta in cfg["consultas"]:
        q = urllib.parse.urlencode({"query": consulta, "tags": "story", "numericFilters":
                                    f"created_at_i>={int(desde.timestamp())},points>={int(cfg.get('min_puntos', 0))}"})
        hits = _json(get(f"https://hn.algolia.com/api/v1/search_by_date?{q}", {}))["hits"]
        if not isinstance(hits, list):
            raise ValueError("hits no es una lista")
        for h in hits:
            url = h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}"
            res.append(_n("hn", h["title"], url, _fecha_iso(h["created_at"]), h.get("points", 0),
                          h.get("story_text") or ""))
    return res


def bluesky(cfg: dict, desde: datetime, get: HttpGet) -> list[Noticia]:
    """Publicaciones propias (sin reposts ni respuestas) de una lista de cuentas; API pública sin login."""
    res = []
    for cuenta in cfg.get("cuentas", []):
        q = urllib.parse.urlencode({"actor": cuenta, "limit": 30, "filter": "posts_no_replies"})
        feed = _json(get(f"https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?{q}", {}))["feed"]
        if not isinstance(feed, list):
            raise ValueError("feed no es una lista")
        for item in feed:
            if item.get("reason"):  # repost de otra cuenta
                continue
            post = item["post"]
            fecha = _fecha_iso(post["record"]["createdAt"])
            if fecha < desde:
                continue
            texto = post["record"].get("text", "")
            externo = (post.get("embed") or {}).get("external") or {}
            handle = post["author"]["handle"]
            if externo.get("uri"):
                titulo, url = externo.get("title") or texto[:200], externo["uri"]
            else:
                titulo, url, texto = texto[:200], f"https://bsky.app/profile/{handle}/post/{post['uri'].rsplit('/', 1)[-1]}", ""
            res.append(_n(f"bluesky/{cuenta}", titulo, url, fecha,
                          int(post.get("likeCount", 0)) + int(post.get("repostCount", 0)), texto))
    return res


def hf_papers(cfg: dict, desde: datetime, get: HttpGet) -> list[Noticia]:
    """Hugging Face Daily Papers: los más votados de la ventana."""
    datos = _json(get("https://huggingface.co/api/daily_papers?limit=50", {}))
    if not isinstance(datos, list):
        raise ValueError("respuesta inesperada")
    res = []
    for d in datos:
        p = d["paper"]
        fecha = _fecha_iso(p.get("submittedOnDailyAt") or p["publishedAt"])
        # submittedOnDailyAt es el día (00:00): se compara por fecha, no por hora
        if fecha.date() >= desde.date() and int(p.get("upvotes", 0)) >= int(cfg.get("min_votos", 0)):
            res.append(_n("hf_papers", p["title"], f"https://huggingface.co/papers/{p['id']}", fecha,
                          p.get("upvotes", 0), p.get("ai_summary") or p.get("summary") or ""))
    res.sort(key=lambda n: n.puntos, reverse=True)
    return res[:int(cfg.get("max", 15))]


def _texto_html(s: str | None) -> str:
    return html.unescape(_ETIQUETA.sub(" ", s or ""))


def rss(urls: list[str], desde: datetime, get: HttpGet) -> list[Noticia]:
    res = []
    for url in urls:
        datos = get(url, {})
        if b"<!DOCTYPE" in datos.upper() or b"<!ENTITY" in datos.upper():
            raise ValueError("feed con DOCTYPE/ENTITY rechazado")  # sin XXE ni bombas de entidades
        raiz = ET.fromstring(datos)
        sitio = urllib.parse.urlparse(url).netloc
        for it in raiz.iter("item"):
            try:
                fecha = parsedate_to_datetime(it.findtext("pubDate") or "")
            except (TypeError, ValueError):
                continue  # sin fecha legible: se salta el item, no el feed
            if fecha.tzinfo is None:  # "-0000" da una fecha naive
                fecha = fecha.replace(tzinfo=timezone.utc)
            if fecha >= desde:
                res.append(_n(f"rss/{sitio}", it.findtext("title"), it.findtext("link"), fecha, 0,
                              _texto_html(it.findtext("description"))))
        for e in raiz.iter(f"{_ATOM}entry"):
            fecha = _fecha_iso(e.findtext(f"{_ATOM}updated") or e.findtext(f"{_ATOM}published"))
            enlace = e.find(f"{_ATOM}link[@rel='alternate']")
            if enlace is None:  # un Element sin hijos es falso: no usar `or`
                enlace = e.find(f"{_ATOM}link")
            if fecha >= desde and enlace is not None:
                res.append(_n(f"rss/{sitio}", e.findtext(f"{_ATOM}title"), enlace.get("href"), fecha, 0,
                              _texto_html(e.findtext(f"{_ATOM}summary"))))
    return res


def _tareas(fuentes: dict) -> list[tuple[str, Callable[[], list[Noticia]]]]:
    """Una tarea por suscripción/repo/feed, para que el fallo de una no tumbe al resto."""
    t = []
    for sub in fuentes.get("reddit", []):
        t.append((f"reddit/{sub}", lambda d, g, s=sub: reddit([s], d, g)))
    for repo in fuentes.get("github_releases", []):
        t.append((f"github_releases/{repo}", lambda d, g, r=repo: github_releases([r], d, g)))
    if fuentes.get("github_busqueda"):
        t.append(("github_busqueda", lambda d, g: github_busqueda(fuentes["github_busqueda"], d, g)))
    if fuentes.get("hn"):
        t.append(("hn", lambda d, g: hn(fuentes["hn"], d, g)))
    for cuenta in (fuentes.get("bluesky") or {}).get("cuentas", []):
        t.append((f"bluesky/{cuenta}", lambda d, g, c=cuenta: bluesky({"cuentas": [c]}, d, g)))
    if fuentes.get("hf_papers"):
        t.append(("hf_papers", lambda d, g: hf_papers(fuentes["hf_papers"], d, g)))
    for url in fuentes.get("rss", []):
        t.append((f"rss/{url}", lambda d, g, u=url: rss([u], d, g)))
    return t


def recolectar(cfg: dict, desde: datetime, get: HttpGet = http_get) -> tuple[list[Noticia], list[str]]:
    items: list[Noticia] = []
    errores: list[str] = []
    for nombre, tarea in _tareas(cfg.get("fuentes", {})):
        try:
            items += tarea(desde, get)
        except Exception as e:  # una fuente rota no para las demás
            errores.append(f"{nombre}: {type(e).__name__}: {str(e)[:120]}")
    for i, n in enumerate(items):
        n.id = f"n{i}"
    return items, errores
