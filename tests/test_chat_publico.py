from datetime import datetime, timedelta, timezone

import pytest

from asistente import chat_publico

AHORA = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


@pytest.fixture
def publico(monkeypatch):
    llamadas = []

    def proveedor(texto, *, modelos, sistema):
        llamadas.append((texto, modelos, sistema))
        return 0, "Respuesta de prueba"

    monkeypatch.setattr(chat_publico.openrouter, "modelos_configurados",
                        lambda: ["prueba/pago", "prueba/modelo:free"])
    monkeypatch.setattr(chat_publico.openrouter, "preguntar", proveedor)
    return chat_publico.ChatPublico(), llamadas


def test_solo_texto_nuevo_confirmado_por_su_autor(publico):
    chat, llamadas = publico
    texto = "¿Cuánto es 17 × 23?"
    propuesta = chat.proponer("persona", texto, AHORA)
    assert propuesta is not None and propuesta.texto == texto
    assert llamadas == []
    assert chat.confirmar("otra", propuesta.id, AHORA) is None
    assert chat.confirmar("persona", propuesta.id, AHORA) == (0, "Respuesta de prueba")
    assert chat.confirmar("persona", propuesta.id, AHORA) is None
    assert llamadas == [(texto, ["prueba/modelo:free"], chat_publico.INSTRUCCION)]


def test_editar_cancelar_y_caducar_invalidan_la_confirmacion(publico):
    chat, llamadas = publico
    original = chat.proponer("persona", "Primera pregunta", AHORA)
    editada = chat.proponer("persona", "Otra pregunta", AHORA)
    assert chat.confirmar("persona", original.id, AHORA) is None
    chat.cancelar("persona")
    assert chat.confirmar("persona", editada.id, AHORA) is None
    pendiente = chat.proponer("persona", "Tercera pregunta", AHORA)
    assert chat.confirmar("persona", pendiente.id, AHORA + timedelta(minutes=6)) is None
    assert llamadas == []


@pytest.mark.parametrize(("texto", "adjuntos"), [
    ("Persona <persona@ejemplo.invalid>", False),
    ("Authorization: Bearer credencial-sintetica", False),
    ("Mira este fichero", True),
    ("   ", False),
])
def test_rechaza_datos_sensibles_y_adjuntos(publico, texto, adjuntos):
    chat, llamadas = publico
    assert chat.proponer("persona", texto, AHORA, adjuntos=adjuntos) is None
    assert llamadas == []
