"""Contexto de la wiki second-brain para relacionar noticias (solo lectura y solo en local).

`contexto_wiki` es el punto de extensión: hoy usa el índice; con embeddings en qmd, `relacion: "qmd"`
buscará por significado las páginas de cada noticia sin tocar nada más.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from asistente.estado import RAIZ
from asistente.noticias.modelo import Noticia

SECCIONES = ("Proyectos", "Herramientas", "Temas", "Conceptos")
_ENTRADA = re.compile(r"^- \[\[([^\]|]+)(?:\|[^\]]*)?\]\]\s*[—-]\s*(.*)$")


@dataclass
class Pagina:
    ruta: str
    titulo: str
    descripcion: str
    seccion: str


class NoDisponible(Exception):
    pass


def ruta_vault() -> Path | None:
    if os.environ.get("SECOND_BRAIN_VAULT"):
        v = Path(os.environ["SECOND_BRAIN_VAULT"])
    elif os.environ.get("SECOND_BRAIN_REPO"):
        v = Path(os.environ["SECOND_BRAIN_REPO"]) / "vault"
    else:
        v = RAIZ.parent / "second-brain" / "vault"
    v = v.expanduser()
    return v if (v / "index.md").is_file() else None


def leer_indice(vault: Path) -> list[Pagina]:
    paginas, seccion = [], None
    for linea in (vault / "index.md").read_text(encoding="utf-8").splitlines():
        if linea.startswith("## "):
            seccion = linea[3:].strip()
            continue
        m = _ENTRADA.match(linea.strip())
        if m and seccion in SECCIONES:
            ruta = m.group(1).strip()
            desc = re.sub(r"\s*\((activo|pausado|terminado|archivado)\)\s*$", "", m.group(2).strip())
            paginas.append(Pagina(ruta, ruta.rsplit("/", 1)[-1].replace("-", " "), desc, seccion))
    return paginas


def contexto_wiki(noticias: list[Noticia], cfg: dict, vault: Path) -> list[Pagina]:
    relacion = cfg.get("relacion", "indice")
    if relacion == "indice":
        return leer_indice(vault)
    if relacion == "qmd":
        raise NoDisponible("búsqueda semántica de qmd aún no disponible")
    raise ValueError(f"relacion desconocida: {relacion}")


def leer_pagina(vault: Path, ruta: str, max_chars: int = 8000) -> str:
    p = PurePosixPath(ruta.replace("\\", "/"))
    if p.is_absolute() or ":" in ruta or ".." in p.parts or not p.parts or p.parts[0] != "wiki":
        raise ValueError(f"ruta fuera de wiki/: {ruta}")
    texto = (vault / Path(*p.parts)).with_suffix(".md").read_text(encoding="utf-8")
    if texto.startswith("---"):
        fin = texto.find("\n---", 3)
        if fin != -1:
            texto = texto[fin + 4:]
    return texto.lstrip("\n")[:max_chars]


def palabras_wiki(paginas: list[Pagina]) -> list[str]:
    return [p.titulo for p in paginas]


def validas(rutas: list[str], paginas: list[Pagina]) -> list[str]:
    conocidas = {p.ruta for p in paginas}
    res = []
    for r in rutas or []:
        r = str(r).strip().strip("[]").strip()
        if r in conocidas and r not in res:
            res.append(r)
    return res
