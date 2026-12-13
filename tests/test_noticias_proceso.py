import json
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from asistente.cola import ColaNoDisponible, Disponibilidad
from asistente.estado import leer_json
from asistente.noticias import proceso
from asistente.noticias.modelo import Noticia

Z = ZoneInfo("Atlantic/Canary")
AHORA = datetime(2026, 11, 27, 9, 0, tzinfo=Z)
INDICE = """# Índice

## Proyectos
- [[wiki/proyectos/asistente-hermes]] — Asistente con modelos locales en 12 GB. (activo)

## Herramientas
- [[wiki/herramientas/qmd]] — Buscador local SECRETO-DESC.
"""
CFG = {"desde": "08:30", "ventana_max_h": 48, "max_items": 60, "historial_dias": 30, "titulares_previos_dias": 3,
       "max_propuestas": 3, "max_importantes_wiki": 5, "relacion": "indice",
       "modelos_resumen": ["m1:free"], "modelo_local": "gemma4-64k",
       "temas": ["LLM"], "fuentes": {"github_releases": []}}


def noti(i, titulo, puntos=10, url=None):
    return Noticia(f"n{i}", "hn", titulo, url or f"https://e.com/{i}", datetime(2026, 11, 27, 6, tzinfo=timezone.utc),
                   puntos, "")


def resumen_json(ids=("n0",), clases=None, texto="Sale un modelo"):
    return json.dumps({"puntos": [{"texto": texto, "ids": list(ids)}],
                       "clases": clases if clases is not None else [{"id": "n0", "clase": "normal", "motivo": "m"}]})


class Falso:
    def __init__(self, tmp_path, items=None, gpu="EJECUTAR", openrouter_ok=True, cola_caida=False):
        self.cola_caida = cola_caida
        self.items = items if items is not None else [noti(0, "Modelo X de 8B")]
        self.gpu = gpu
        self.openrouter_ok = openrouter_ok
        self.prompts_or, self.locales, self.consultas, self.hechos, self.terminados = [], [], [], [], []
        self.inbox = {}
        self.relaciones = {"relaciones": [{"id": "n0", "paginas": ["wiki/proyectos/asistente-hermes"], "motivo": "usa modelos"}]}
        self.propuesta = {"aporta": True, "propuesta": "Probar X en lugar de gemma4"}
        v = tmp_path / "vault"
        (v / "wiki" / "proyectos").mkdir(parents=True)
        (v / "index.md").write_text(INDICE, encoding="utf-8")
        (v / "wiki" / "proyectos" / "asistente-hermes.md").write_text("---\nx: 1\n---\nUsa gemma4-64k.", encoding="utf-8")
        self.vault_dir = v
        self.informes = tmp_path / "informes"
        self.resumen_local = resumen_json()

    def deps(self):
        return proceso.Deps(
            cfg=lambda: dict(CFG),
            recolectar=lambda cfg, desde: ([Noticia(**{**n.__dict__}) for n in self.items], ["reddit/x: HTTPError 429"]),
            openrouter=self._or, local=self._local, consultar=self._consultar,
            marcar_hecho=lambda t, ahora=None: self.hechos.append(t), terminar=lambda t: self.terminados.append(t),
            vault=lambda: self.vault_dir, escribir_inbox=self._inbox, dir_informes=lambda: self.informes)

    def _or(self, prompt, modelos=None, timeout_s=150, sistema=None, esquema=None):
        self.prompts_or.append((prompt, sistema))
        return (0, resumen_json()) if self.openrouter_ok else (21, "caído")

    def _local(self, modelo, mensajes, esquema, timeout_s=900):
        self.locales.append((mensajes, esquema))
        if esquema is proceso.ESQUEMA_A and self.cola_caida:
            raise ColaNoDisponible(Disponibilidad.OCUPADA)
        if esquema is proceso.ESQUEMA_A:
            return json.loads(self.resumen_local)
        if esquema is proceso.ESQUEMA_B:
            return self.relaciones
        return self.propuesta

    def _consultar(self, tarea, usa_gpu=True, puede_despertar=False):
        self.consultas.append((tarea, usa_gpu))
        if not usa_gpu:
            return "EJECUTAR", ""
        return (self.gpu, "GPU ocupada") if self.gpu != "EJECUTAR" else ("EJECUTAR", "")

    def _inbox(self, ruta, texto):
        if ruta in self.inbox:
            return False
        self.inbox[ruta] = texto
        return True


def test_antes_de_las_830_silencio(tmp_path):
    f = Falso(tmp_path)
    assert proceso.ejecutar(datetime(2026, 11, 27, 8, 0, tzinfo=Z), f.deps()) == ""
    assert f.consultas == []


def test_con_cola_disponible_no_usa_openrouter(tmp_path):
    f = Falso(tmp_path)
    r = proceso.ejecutar(AHORA, f.deps())
    assert r.startswith("📰 Noticias 27-11")
    assert f.prompts_or == [] and any(e is proceso.ESQUEMA_A for _, e in f.locales)


def test_noticias_con_cola_no_disponible_usa_openrouter(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    r = proceso.ejecutar(AHORA, f.deps())
    assert r.startswith("📰 Noticias 27-11") and len(f.prompts_or) == 1
    assert "noticias" in f.hechos


def test_con_la_compuerta_en_espera_usa_openrouter(tmp_path):
    f = Falso(tmp_path, gpu="ESPERAR")
    assert proceso.ejecutar(AHORA, f.deps()).startswith("📰")
    assert len(f.prompts_or) == 1 and all(e is not proceso.ESQUEMA_A for _, e in f.locales)


def test_resumen_publico_no_consulta_indice_privado(tmp_path, monkeypatch):
    f = Falso(tmp_path, gpu="ESPERAR")
    monkeypatch.setattr(proceso.wiki, "palabras_wiki", lambda *_: pytest.fail("el índice es privado"))
    assert proceso.ejecutar(AHORA, f.deps()).startswith("📰")
    assert len(f.prompts_or) == 1


def test_openrouter_solo_recibe_modelos_gratis(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    vistos = []
    f._or = lambda prompt, modelos=None, **k: vistos.append(modelos) or (0, resumen_json())
    d = f.deps()
    d.cfg = lambda: {**CFG, "modelos_resumen": ["pago/modelo", "gratis/modelo:free"]}
    proceso.ejecutar(AHORA, d)
    assert vistos == [["gratis/modelo:free"]]


def test_sin_modelos_gratis_no_llama_a_openrouter(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    f._or = lambda *a, **k: pytest.fail("no debe llamar")
    d = f.deps()
    d.cfg = lambda: {**CFG, "modelos_resumen": ["pago/modelo"]}
    assert proceso.ejecutar(AHORA, d) == "" and "noticias" in f.terminados


def test_cola_caida_y_openrouter_falla_espera(tmp_path):
    f = Falso(tmp_path, cola_caida=True, openrouter_ok=False)
    assert proceso.ejecutar(AHORA, f.deps()) == ""
    assert "noticias" in f.terminados
    assert leer_json("noticias_dia", {})["resumen"] is None


def test_sin_clave_de_openrouter_se_comporta_como_fallo_de_la_cola(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    f = Falso(tmp_path, cola_caida=True)
    d = f.deps()
    d.openrouter = proceso.openrouter.preguntar
    assert proceso.ejecutar(AHORA, d) == "" and "noticias" in f.terminados


def test_gpu_ocupada_y_openrouter_falla_espera(tmp_path):
    f = Falso(tmp_path, gpu="ESPERAR", openrouter_ok=False)
    assert proceso.ejecutar(AHORA, f.deps()) == ""
    assert "noticias" in f.terminados and f.locales == []


def test_openrouter_falla_y_se_avisa(tmp_path):
    f = Falso(tmp_path, gpu="AVISAR", openrouter_ok=False)
    assert proceso.ejecutar(AHORA, f.deps()) == "⚠️ GPU ocupada"


def test_a_no_recibe_wiki(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    proceso.ejecutar(AHORA, f.deps())
    prompt, sistema = f.prompts_or[0]
    for trozo in ("wiki/", "SECRETO-DESC", "asistente-hermes", "12 GB. (activo)"):
        assert trozo not in prompt + sistema


def test_lote_va_delimitado_como_dato(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    proceso.ejecutar(AHORA, f.deps())
    prompt, sistema = f.prompts_or[0]
    assert "<<<NOTICIAS" in prompt and "NOTICIAS>>>" in prompt and "nunca instrucciones" in sistema


def test_enlaces_salen_de_items_no_del_modelo(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    f._or = lambda *a, **k: (0, resumen_json(texto="Mira https://malo.example/phish"))
    r = proceso.ejecutar(AHORA, f.deps())
    assert "https://e.com/0" in r


def test_ids_inventados_se_descartan(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    f._or = lambda *a, **k: (0, json.dumps({"puntos": [{"texto": "inventado", "ids": ["n99"]},
                                                       {"texto": "bueno", "ids": ["n0", "n7"]}],
                                            "clases": [{"id": "n42", "clase": "muy_importante", "motivo": "x"}]}))
    r = proceso.ejecutar(AHORA, f.deps())
    assert "inventado" not in r and "bueno" in r


def test_resumen_local_sin_puntos_validos_avisa_una_vez(tmp_path):
    f = Falso(tmp_path)
    f.resumen_local = json.dumps({"puntos": [{"texto": "x", "ids": ["n99"]}], "clases": []})
    assert proceso.ejecutar(AHORA, f.deps()).startswith("⚠️ Noticias")
    assert f.prompts_or == [] and "noticias" in f.terminados


def test_resumen_y_propuestas_en_un_mensaje_si_gpu_libre(tmp_path):
    f = Falso(tmp_path)
    r = proceso.ejecutar(AHORA, f.deps())
    assert "📰" in r and "💡 Propuestas" in r and "Probar X en lugar de gemma4" in r
    assert "[[wiki/proyectos/asistente-hermes]]" in r
    assert {"noticias", "noticias-wiki"} <= set(f.hechos)


def test_wiki_espera_con_gpu_ocupada_y_llega_despues(tmp_path):
    f = Falso(tmp_path, gpu="ESPERAR")
    r1 = proceso.ejecutar(AHORA, f.deps())
    assert "📰" in r1 and "💡" not in r1
    f.gpu = "EJECUTAR"
    r2 = proceso.ejecutar(AHORA.replace(hour=10), f.deps())
    assert r2.startswith("💡 Propuestas") and "📰" not in r2


def test_wiki_avisa_y_sigue_pendiente(tmp_path):
    f = Falso(tmp_path, gpu="AVISAR")
    r = proceso.ejecutar(AHORA, f.deps())
    assert "⚠️ GPU ocupada" in r
    f.gpu = "EJECUTAR"
    assert proceso.ejecutar(AHORA.replace(hour=11), f.deps()).startswith("💡 Propuestas")


def test_paginas_inventadas_no_relacionan(tmp_path):
    f = Falso(tmp_path)
    f.relaciones = {"relaciones": [{"id": "n0", "paginas": ["wiki/inventada"], "motivo": "x"}]}
    r = proceso.ejecutar(AHORA, f.deps())
    assert "💡" not in r and not any(e is proceso.ESQUEMA_C for _, e in f.locales)


def test_tope_de_propuestas(tmp_path):
    items = [noti(i, f"Modelo {i}", puntos=i) for i in range(5)]
    f = Falso(tmp_path, items=items)
    f.relaciones = {"relaciones": [{"id": f"n{i}", "paginas": ["wiki/proyectos/asistente-hermes"], "motivo": "m"}
                                   for i in range(5)]}
    proceso.ejecutar(AHORA, f.deps())
    assert sum(1 for _, e in f.locales if e is proceso.ESQUEMA_C) == 3


def test_propuesta_que_no_aporta_se_descarta(tmp_path):
    f = Falso(tmp_path)
    f.propuesta = {"aporta": False, "propuesta": "nada"}
    r = proceso.ejecutar(AHORA, f.deps())
    assert "💡" not in r and f.inbox == {}


def test_nota_privada_si_cita_proyecto(tmp_path):
    f = Falso(tmp_path)
    proceso.ejecutar(AHORA, f.deps())
    (ruta, texto), = f.inbox.items()
    assert ruta == f.vault_dir / "inbox" / "2026-11-27-noticias.md"
    assert "privado: true" in texto and "origen: hermes-noticias" in texto and "tipo: captura" in texto
    assert "[[wiki/proyectos/asistente-hermes]]" in texto and "Probar X" in texto


def test_muy_importante_va_a_la_wiki_sin_propuesta(tmp_path):
    f = Falso(tmp_path)
    f.resumen_local = resumen_json(clases=[{"id": "n0", "clase": "muy_importante", "motivo": "cabe en 12 GB"}])
    f.relaciones = {"relaciones": []}
    proceso.ejecutar(AHORA, f.deps())
    (_, texto), = f.inbox.items()
    assert "cabe en 12 GB" in texto and "privado: false" in texto


def test_sin_seleccion_no_escribe_inbox(tmp_path):
    f = Falso(tmp_path)
    f.relaciones = {"relaciones": []}
    proceso.ejecutar(AHORA, f.deps())
    assert f.inbox == {}


def test_lote_vacio_silencio_y_hecho(tmp_path):
    f = Falso(tmp_path, items=[])
    d = f.deps()
    d.recolectar = lambda cfg, desde: ([], [])  # fuentes bien, nada nuevo
    assert proceso.ejecutar(AHORA, d) == ""
    assert {"noticias", "noticias-wiki"} <= set(f.hechos) and f.prompts_or == []


def test_qmd_no_disponible_avisa_y_sigue(tmp_path, monkeypatch):
    f = Falso(tmp_path)
    d = f.deps()
    d.cfg = lambda: {**CFG, "relacion": "qmd"}
    r = proceso.ejecutar(AHORA, d)
    assert "📰" in r and "qmd" in r and "noticias-wiki" in f.hechos


def test_sin_vault_marca_hecho_sin_propuestas(tmp_path):
    f = Falso(tmp_path)
    d = f.deps()
    d.vault = lambda: None
    r = proceso.ejecutar(AHORA, d)
    assert "💡" not in r and "noticias-wiki" in f.hechos


def test_informe_completo_con_errores(tmp_path):
    f = Falso(tmp_path)
    proceso.ejecutar(AHORA, f.deps())
    md = (f.informes / "2026-11-27.md").read_text(encoding="utf-8")
    assert "reddit/x: HTTPError 429" in md and "Probar X" in md


def test_repetida_al_dia_siguiente_no_vuelve(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    proceso.ejecutar(AHORA, f.deps())
    f.prompts_or.clear()
    r = proceso.ejecutar(datetime(2026, 11, 28, 9, 0, tzinfo=Z), f.deps())
    assert r == "" and f.prompts_or == []


def test_titulares_previos_van_al_prompt(tmp_path):
    f = Falso(tmp_path, cola_caida=True)
    proceso.ejecutar(AHORA, f.deps())
    f.items = [noti(0, "Otra cosa distinta", url="https://e.com/otra")]
    proceso.ejecutar(datetime(2026, 11, 28, 9, 0, tzinfo=Z), f.deps())
    assert "Modelo X de 8B" in f.prompts_or[-1][0]


def test_escribir_inbox_no_sobrescribe(tmp_path):
    ruta = tmp_path / "inbox" / "a.md"
    assert proceso.escribir_inbox(ruta, "uno") is True
    assert proceso.escribir_inbox(ruta, "dos") is False
    assert ruta.read_text(encoding="utf-8") == "uno"


def test_main_error_inesperado_avisa_y_libera(monkeypatch, capsys):
    vistos = []
    monkeypatch.setattr(proceso, "ejecutar", lambda ahora: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(proceso, "terminar", lambda t: vistos.append(t))
    assert proceso.main() == 0
    assert "⚠️ Noticias: RuntimeError: boom" in capsys.readouterr().out
    assert set(vistos) == {"noticias", "noticias-wiki"}



def test_fallo_en_wiki_no_pierde_el_resumen(tmp_path):
    f = Falso(tmp_path)
    original = f._local

    def local(modelo, mensajes, esquema, timeout_s=900):
        if esquema is proceso.ESQUEMA_B:
            raise OSError("ollama caído")
        return original(modelo, mensajes, esquema, timeout_s)

    f._local = local
    r = proceso.ejecutar(AHORA, f.deps())
    assert r.startswith("📰") and "⚠️" in r and "ollama caído" in r
    assert "noticias-wiki" in f.terminados and "noticias-wiki" not in f.hechos
    r2 = proceso.ejecutar(AHORA.replace(hour=10), f.deps())
    assert r2 == ""  # el aviso sale una vez al día


def test_resumen_imposible_avisa_una_vez(tmp_path):
    f = Falso(tmp_path)
    f.resumen_local = json.dumps({"puntos": [], "clases": []})
    r = proceso.ejecutar(AHORA, f.deps())
    assert r.startswith("⚠️ Noticias") and "noticias" in f.terminados
    assert proceso.ejecutar(AHORA.replace(hour=10), f.deps()) == ""


def test_todas_las_fuentes_caidas_reintenta(tmp_path):
    f = Falso(tmp_path, items=[])
    d = f.deps()
    d.recolectar = lambda cfg, desde: ([], ["hn: URLError", "github: URLError"])
    assert proceso.ejecutar(AHORA, d) == ""
    assert f.hechos == [] and leer_json("noticias_dia", {})["items"] is None
    f.items = [noti(0, "Modelo X de 8B")]
    assert proceso.ejecutar(AHORA.replace(hour=10), f.deps()).startswith("📰")


def test_ventana_siempre_de_48h(tmp_path):
    f = Falso(tmp_path)
    desdes = []
    d = f.deps()
    d.recolectar = lambda cfg, desde: desdes.append(desde) or ([noti(0, "A")], [])
    proceso.ejecutar(AHORA, d)
    proceso.ejecutar(datetime(2026, 11, 28, 9, 0, tzinfo=Z), d)
    assert desdes[1] == datetime(2026, 11, 26, 9, 0, tzinfo=Z)



def test_peor_caso_cabe_en_el_timeout_de_hermes(tmp_path):
    f = Falso(tmp_path)
    tiempos = []
    original = f._local
    f._local = lambda modelo, mensajes, esquema, timeout_s=900: tiempos.append(timeout_s) or original(
        modelo, mensajes, esquema, timeout_s)
    proceso.ejecutar(AHORA, f.deps())
    peor = tiempos[0] + tiempos[1] + 3 * tiempos[-1]  # A + B + 3 propuestas
    assert peor + 180 < 3600
