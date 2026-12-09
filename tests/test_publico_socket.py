from asistente import chat_publico
from asistente.publico_socket import responder


def test_vista_previa_y_confirmacion_del_contexto_publico(monkeypatch, tmp_path):
    llamadas = []

    def proveedor(texto, *, contexto, **opciones):
        llamadas.append((texto, contexto, opciones["zdr"]))
        return 0, "513"

    monkeypatch.setattr(chat_publico.openrouter, "preguntar", proveedor)
    chat = chat_publico.ChatPublico(tmp_path / "historial.sqlite3")
    autor = {"autor": "7"}
    primera = responder(chat, {**autor, "accion": "proponer", "texto": "¿Cuánto es 19 × 27?"})
    assert llamadas == []
    confirmar = {**autor, "accion": "confirmar", "propuesta": primera["propuesta"]}
    assert responder(chat, confirmar) == {"texto": "513"}
    assert "caducó" in responder(chat, confirmar)["texto"]

    segunda = responder(chat, {**autor, "accion": "proponer", "texto": "¿Y el doble?"})
    assert "Pregunta anterior: ¿Cuánto es 19 × 27?\nRespuesta anterior: 513" in segunda["texto"]
    responder(chat, {**autor, "accion": "confirmar", "propuesta": segunda["propuesta"]})
    assert llamadas == [
        ("¿Cuánto es 19 × 27?", (), False),
        ("¿Y el doble?", (("¿Cuánto es 19 × 27?", "513"),), False),
    ]
