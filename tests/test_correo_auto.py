import json
from datetime import datetime

import pytest

from asistente import cola, correo_auto, openrouter
from asistente.estado import leer_json
from asistente.google.gmail import ZONA

AHORA = datetime(2026, 11, 17, 8, 0, tzinfo=ZONA)
LOTES = [{"cuenta": "seria", "correos": [{"id": "m1", "de": "a", "asunto": "x", "fecha": "f", "etiquetas": [], "cuerpo": "c"}],
          "omitidos": 0, "hasta_ts": 10},
         {"cuenta": "personal", "correos": [{"id": "p1", "de": "b", "asunto": "y", "fecha": "f", "etiquetas": [], "cuerpo": "c"}],
          "omitidos": 0, "hasta_ts": 20}]


@pytest.fixture
def entorno(monkeypatch):
    reg = {"etiquetas": [], "sugerencias": [], "cerrado": False}
    monkeypatch.setattr(correo_auto, "_compuerta", lambda *a: ("EJECUTAR", ""))
    monkeypatch.setattr(correo_auto, "recolectar_todo", lambda ahora: (LOTES, {"seria": 10, "personal": 20}))
    monkeypatch.setattr(correo_auto, "servicio", lambda c, a: c)
    def etiquetar(svc, cuenta, ids, poner, quitar, confirmado):
        assert confirmado is False and quitar == []
        reg["etiquetas"].append((cuenta, tuple(ids), tuple(poner)))
        return len(ids)
    monkeypatch.setattr(correo_auto, "etiquetar", etiquetar)
    def agregar(items, ahora):
        reg["sugerencias"] += items
        return [{**it, "n": i + 1, "inicio": "2026-11-19T10:00:00+00:00"} for i, it in enumerate(items)]
    monkeypatch.setattr(correo_auto, "agregar", agregar)
    monkeypatch.setattr(correo_auto, "cerrar_lote", lambda: reg.__setitem__("cerrado", True))
    return reg


def _modelo(respuesta):
    return lambda mensajes: json.dumps(respuesta)


def test_aplica_solo_etiquetas_de_la_lista_blanca_e_ids_del_lote(entorno):
    r = {"resumen": "Hola", "etiquetas": [
        {"cuenta": "seria", "id": "m1", "etiqueta": "Empleo"},
        {"cuenta": "seria", "id": "m1", "etiqueta": "TRASH"},          # fuera de lista
        {"cuenta": "seria", "id": "otro", "etiqueta": "Empleo"},       # id ajeno al lote
        {"cuenta": "personal", "id": "m1", "etiqueta": "Juegos"},      # id de otra cuenta
        {"cuenta": "personal", "id": "p1", "etiqueta": "Juegos"}], "eventos": []}
    correo_auto.ejecutar(AHORA, _modelo(r))
    assert sorted(entorno["etiquetas"]) == [("personal", ("p1",), ("Juegos",)), ("seria", ("m1",), ("Empleo",))]


def test_sugerencias_solo_de_correos_del_lote_y_mensaje_con_numeros(entorno):
    r = {"resumen": "Resumen del día", "etiquetas": [], "eventos": [
        {"cuenta": "seria", "titulo": "Entrevista", "inicio": "2026-11-19T10:00", "origen_id": "m1"},
        {"cuenta": "seria", "titulo": "Falsa", "inicio": "2026-11-19T10:00", "origen_id": "zzz"}]}
    msg = correo_auto.ejecutar(AHORA, _modelo(r))
    assert [s["titulo"] for s in entorno["sugerencias"]] == ["Entrevista"]
    assert "Resumen del día" in msg and "1. Entrevista" in msg and "añade 1" in msg
    assert entorno["cerrado"] is True


def test_el_modelo_no_recibe_herramientas(entorno):
    vistos = []
    def modelo(mensajes):
        vistos.append(mensajes)
        return json.dumps({"resumen": "r", "etiquetas": [], "eventos": []})
    correo_auto.ejecutar(AHORA, modelo)
    assert all(set(m) <= {"role", "content"} for m in vistos[0])


def test_json_invalido_no_cierra_y_avisa_una_vez(entorno):
    m1 = correo_auto.ejecutar(AHORA, lambda m: "no es json")
    m2 = correo_auto.ejecutar(AHORA, lambda m: "no es json")
    assert "no pude" in m1.lower() and m2 == "" and entorno["cerrado"] is False


def test_esperar_es_silencioso(monkeypatch):
    monkeypatch.setattr(correo_auto, "_compuerta", lambda *a: ("ESPERAR", "GPU ocupada"))
    assert correo_auto.ejecutar(AHORA, lambda m: pytest.fail("no")) == ""


def test_avisar_avisa(monkeypatch):
    monkeypatch.setattr(correo_auto, "_compuerta", lambda *a: ("AVISAR", "Llevo 24 h sin poder hacer correo: GPU ocupada"))
    assert "GPU ocupada" in correo_auto.ejecutar(AHORA, lambda m: pytest.fail("no"))


def test_sin_correos_cierra_en_silencio(monkeypatch, entorno):
    monkeypatch.setattr(correo_auto, "recolectar_todo", lambda ahora: (
        [{"cuenta": "seria", "correos": [], "omitidos": 0, "hasta_ts": 1}], {"seria": 1}))
    assert correo_auto.ejecutar(AHORA, lambda m: pytest.fail("no")) == "" and entorno["cerrado"]


def test_error_de_cuenta_aparece_en_el_mensaje(monkeypatch, entorno):
    monkeypatch.setattr(correo_auto, "recolectar_todo", lambda ahora: (
        [LOTES[0], {"cuenta": "personal", "error": "hay que volver a autorizarla"}], {"seria": 10}))
    msg = correo_auto.ejecutar(AHORA, _modelo({"resumen": "r", "etiquetas": [], "eventos": []}))
    assert "personal" in msg and "autorizarla" in msg


def test_error_inesperado_avisa_una_vez_al_dia(monkeypatch):
    monkeypatch.setattr(correo_auto, "_compuerta", lambda *a: (_ for _ in ()).throw(AttributeError("x")))
    assert "no pude" in correo_auto.ejecutar_seguro(AHORA).lower()
    assert correo_auto.ejecutar_seguro(AHORA) == ""


def test_resumen_vacio_no_cierra(entorno):
    msg = correo_auto.ejecutar(AHORA, _modelo({"resumen": "  ", "etiquetas": [], "eventos": []}))
    assert entorno["cerrado"] is False and "no pude" in msg.lower()


def test_la_cuenta_de_la_sugerencia_es_la_del_correo(entorno):
    r = {"resumen": "r", "etiquetas": [], "eventos": [
        {"cuenta": "personal", "titulo": "Cita", "inicio": "2026-11-19T10:00", "origen_id": "m1"}]}  # m1 es de seria
    correo_auto.ejecutar(AHORA, _modelo(r))
    assert entorno["sugerencias"][0]["cuenta"] == "seria"


def test_correo_diario_ya_no_tiene_cli():
    from asistente import correo_diario
    assert not hasattr(correo_diario, "main")


def test_correo_no_deja_en_curso(monkeypatch):
    from asistente import compuerta
    from asistente.correo_diario import TAREA
    monkeypatch.setattr(compuerta, "cargar_config", lambda: {"aviso_h": 24})
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: compuerta.Disponibilidad.LIBRE)
    monkeypatch.setattr(correo_auto, "recolectar_todo", lambda ahora: ([], None))
    monkeypatch.setattr(correo_auto, "cerrar_lote", lambda: None)
    correo_auto.ejecutar_seguro(datetime(2026, 11, 27, 9, 0))
    assert "en_curso" not in correo_auto.leer_json(f"compuerta_{TAREA}", {})


def _compuerta_espiada(monkeypatch, decision_sin_permiso, decision_con_permiso):
    llamadas = []

    def compuerta(puede_despertar=False):
        llamadas.append(puede_despertar)
        return (decision_con_permiso if puede_despertar else decision_sin_permiso), ""

    monkeypatch.setattr(correo_auto, "_compuerta", compuerta)
    return llamadas


def test_pc_apagado_y_sin_correo_no_despierta_el_pc(monkeypatch, entorno):
    llamadas = _compuerta_espiada(monkeypatch, "ESPERAR", "ESPERAR")
    monkeypatch.setattr(correo_auto, "recolectar_todo", lambda ahora: (
        [{"cuenta": "seria", "correos": [], "omitidos": 0, "hasta_ts": 1}], {"seria": 1}))
    assert correo_auto.ejecutar(AHORA, lambda m: pytest.fail("no")) == ""
    assert llamadas == [False] and entorno["cerrado"]


def test_pc_apagado_con_correo_pide_despertarlo_una_vez(monkeypatch, entorno):
    llamadas = _compuerta_espiada(monkeypatch, "ESPERAR", "ESPERAR")
    assert correo_auto.ejecutar(AHORA, lambda m: pytest.fail("no")) == ""
    assert llamadas == [False, True]


def test_correo_nunca_llama_a_openrouter(entorno, monkeypatch):
    def sin_cola(*a, **k):
        raise cola.ColaNoDisponible(cola.Disponibilidad.OCUPADA)
    monkeypatch.setattr(cola, "peticion", sin_cola)
    monkeypatch.setattr(openrouter, "preguntar", lambda *a, **k: pytest.fail("el correo no sale a OpenRouter"))
    r = correo_auto.ejecutar(AHORA)
    assert "No pude resumir el correo" in r and entorno["cerrado"] is False
