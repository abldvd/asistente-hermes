"""Repetidos por historia (URL, título, repo+versión), historial de 30 días y prefiltrado por temas."""
from __future__ import annotations

import re
import unicodedata
import urllib.parse
from datetime import date, timedelta

from asistente.noticias.modelo import Noticia

NOMBRE = "noticias_historial"
_VERSION = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+)+|b\d{3,})(?![\w.])", re.IGNORECASE)


def _plano(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def clave_url(url: str) -> str:
    p = urllib.parse.urlsplit((url or "").strip())
    host = p.netloc.lower().removeprefix("www.")
    query = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() != "ref"]
    ruta = p.path.rstrip("/")
    q = urllib.parse.urlencode(query)
    return f"{host}{ruta}" + (f"?{q}" if q else "")


def clave_titulo(titulo: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", _plano(titulo)).split())


def _nombres(repo: str) -> list[str]:
    corto = repo.split("/")[-1].lower()
    return [repo.lower(), corto, corto.replace("-", " ")]


def clave_version(n: Noticia, repos=()) -> str | None:
    """'<repo>@<versión>' si la noticia habla de un repo seguido y lleva versión (release, post o hilo)."""
    titulo, url = (n.titulo or "").lower(), (n.url or "").lower()
    m = _VERSION.search(n.titulo or "")
    if not m:
        return None
    version = m.group(1).lower()
    for repo in repos:
        completo, corto, espaciado = _nombres(repo)
        if completo in titulo or completo in url or any(
                re.search(rf"(?<![\w.-]){re.escape(x)}(?![\w-])", titulo) for x in (corto, espaciado)):
            return f"{corto}@{version}"
    return None


def _claves(n: Noticia, repos) -> dict[str, str | None]:
    return {"urls": clave_url(n.url), "titulos": clave_titulo(n.titulo), "versiones": clave_version(n, repos)}


def nuevas(items: list[Noticia], historial: dict, hoy: date, repos=()) -> list[Noticia]:
    """Sin lo ya visto (historial) ni repetidas en el lote; entre repetidas gana la de más puntos."""
    vistas = {k: set((historial or {}).get(k, {})) for k in ("urls", "titulos", "versiones")}
    quedan = set()
    for n in sorted(items, key=lambda x: x.puntos, reverse=True):
        claves = _claves(n, repos)
        if any(v and v in vistas[k] for k, v in claves.items()):
            continue
        for k, v in claves.items():
            if v:
                vistas[k].add(v)
        quedan.add(n.id)
    return [n for n in items if n.id in quedan]


def registrar(items: list[Noticia], historial: dict, hoy: date, dias: int, repos=()) -> dict:
    h = {k: dict((historial or {}).get(k, {})) for k in ("urls", "titulos", "versiones")}
    titulares = list((historial or {}).get("titulares", []))
    for n in items:
        for k, v in _claves(n, repos).items():
            if v:
                h[k][v] = hoy.isoformat()
        titulares.append({"fecha": hoy.isoformat(), "titulo": n.titulo})
    corte = (hoy - timedelta(days=dias)).isoformat()
    h = {k: {c: f for c, f in d.items() if f >= corte} for k, d in h.items()}
    h["titulares"] = [t for t in titulares if t.get("fecha", "") >= corte]
    return h


def titulares_previos(historial: dict, hoy: date, dias: int) -> list[str]:
    desde = (hoy - timedelta(days=dias)).isoformat()
    return [t["titulo"] for t in (historial or {}).get("titulares", [])
            if desde <= t.get("fecha", "") < hoy.isoformat()]


def prefiltrar(items: list[Noticia], palabras: list[str], max_items: int) -> list[Noticia]:
    claves = [" " + clave_titulo(p) + " " for p in palabras if clave_titulo(p)]

    def nota(n: Noticia) -> int:
        texto = " " + clave_titulo(f"{n.titulo} {n.texto}") + " "
        return sum(1 for c in claves if c in texto) * 1000 + min(max(n.puntos, 0), 999)

    return sorted(items, key=nota, reverse=True)[:max_items]
