import pytest

from asistente.noticias import wiki
from asistente.noticias.wiki import Pagina

INDICE = """# Índice

Generado por código.

## Proyectos
- [[wiki/proyectos/asistente-hermes]] — Asistente personal con Hermes. (activo)
- [[wiki/proyectos/home-server]] — Servidor doméstico Debian. (activo)

## Decisiones
- [[wiki/decisiones/algo]] — Una decisión.

## Herramientas
- [[wiki/herramientas/qmd]] — Buscador local de markdown.
"""


@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    (v / "wiki" / "proyectos").mkdir(parents=True)
    (v / "index.md").write_text(INDICE, encoding="utf-8")
    (v / "wiki" / "proyectos" / "asistente-hermes.md").write_text(
        "---\ntipo: proyecto\nprivado: true\n---\n# Asistente\n" + "x" * 9000, encoding="utf-8")
    return v


def test_leer_indice_solo_secciones_utiles(vault):
    p = wiki.leer_indice(vault)
    assert [x.ruta for x in p] == ["wiki/proyectos/asistente-hermes", "wiki/proyectos/home-server",
                                   "wiki/herramientas/qmd"]
    assert p[0] == Pagina("wiki/proyectos/asistente-hermes", "asistente hermes",
                          "Asistente personal con Hermes.", "Proyectos")


def test_contexto_indice(vault):
    assert len(wiki.contexto_wiki([], {"relacion": "indice"}, vault)) == 3


def test_qmd_no_disponible(vault):
    with pytest.raises(wiki.NoDisponible):
        wiki.contexto_wiki([], {"relacion": "qmd"}, vault)


def test_relacion_desconocida(vault):
    with pytest.raises(ValueError):
        wiki.contexto_wiki([], {"relacion": "otra"}, vault)


def test_leer_pagina_quita_frontmatter_y_recorta(vault):
    t = wiki.leer_pagina(vault, "wiki/proyectos/asistente-hermes", 100)
    assert t.startswith("# Asistente") and len(t) == 100 and "privado" not in t


@pytest.mark.parametrize("ruta", ["wiki/../index", "../fuera", "C:/x", "/etc/passwd", "inbox/x"])
def test_leer_pagina_rechaza_salir_de_wiki(vault, ruta):
    with pytest.raises(ValueError):
        wiki.leer_pagina(vault, ruta)


def test_validas_descarta_inventadas(vault):
    p = wiki.leer_indice(vault)
    assert wiki.validas(["wiki/herramientas/qmd", "wiki/inventada", "wiki/herramientas/qmd",
                         "[[wiki/proyectos/home-server]]"], p) == ["wiki/herramientas/qmd", "wiki/proyectos/home-server"]


def test_palabras_wiki(vault):
    assert wiki.palabras_wiki(wiki.leer_indice(vault)) == ["asistente hermes", "home server", "qmd"]


def test_ruta_vault_env(vault, monkeypatch):
    monkeypatch.setenv("SECOND_BRAIN_VAULT", str(vault))
    assert wiki.ruta_vault() == vault


def test_ruta_vault_sin_indice(tmp_path, monkeypatch):
    monkeypatch.setenv("SECOND_BRAIN_VAULT", str(tmp_path))
    assert wiki.ruta_vault() is None
