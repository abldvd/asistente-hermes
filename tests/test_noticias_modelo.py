from datetime import datetime

from asistente.noticias import modelo
from asistente.noticias.modelo import Noticia


def test_ida_y_vuelta_dict():
    n = Noticia("n0", "hn", "Título", "https://x", datetime(2026, 11, 27, 8, 0), 120, "texto")
    assert Noticia.de_dict(n.a_dict()) == n


def test_limpiar_texto_redacta_correo_y_recorta():
    t = modelo.limpiar_texto("Escribe a ana.perez+ai@ejemplo.com ya " + "x" * 600)
    assert "@" not in t and "[correo]" in t and len(t) <= 500


def test_limpiar_texto_quita_espacios_de_mas():
    assert modelo.limpiar_texto("  a\n\n  b\t c ") == "a b c"


def test_cfg_tiene_claves():
    c = modelo.cargar_cfg()
    for k in ("desde", "ventana_max_h", "max_items", "historial_dias", "titulares_previos_dias",
              "max_propuestas", "max_importantes_wiki", "relacion", "modelos_resumen", "modelo_local",
              "ollama_url", "temas", "fuentes"):
        assert k in c, k
    # decisión del usuario (27-nov): gemma de pago primero (céntimos al mes), gratis de reserva
    assert c["modelos_resumen"][0] == "google/gemma-4-31b-it"
    assert all(m.startswith("google/gemma-") for m in c["modelos_resumen"])
    assert set(c["fuentes"]) == {"reddit", "github_releases", "github_busqueda", "hn", "rss", "bluesky", "hf_papers"}
    assert "https://simonwillison.net/atom/everything/" in c["fuentes"]["rss"]
    assert "https://lobste.rs/t/ai.rss" in c["fuentes"]["rss"]
