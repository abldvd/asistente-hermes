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


def test_el_tema_envia_directamente_y_recuerda_el_modelo(monkeypatch, tmp_path):
    llamadas = []

    def proveedor(texto, *, modelos, **opciones):
        llamadas.append((texto, modelos))
        return 0, "513"

    monkeypatch.setattr(chat_publico.openrouter, "preguntar", proveedor)
    ruta = tmp_path / "historial.sqlite3"
    chat = chat_publico.ChatPublico(ruta)
    autor = {"autor": "7"}
    menu = responder(chat, {**autor, "accion": "modelos"})["texto"]
    assert menu.startswith("Modelo activo: google/gemma-4-31b-it:free (gratis)")
    assert "deepseek/deepseek-v4.1-flash-1017 (de pago)" in menu
    assert {line.split()[1] for line in menu.splitlines() if line.startswith("/modelo ")} == {
        "gemma", "mistral", "inkling", "qwen", "deepseek",
    }
    assert "Modelo no disponible" in responder(chat, {**autor, "accion": "elegir", "modelo": "otro"})["texto"]
    responder(chat, {**autor, "accion": "elegir", "modelo": "deepseek"})
    chat = chat_publico.ChatPublico(ruta)
    peticion = {**autor, "accion": "enviar", "texto": "¿Cuánto es 19 × 27?", "mensaje": 13}
    assert "deepseek/deepseek-v4.1-flash-1017 (de pago)" in responder(chat, peticion)["texto"]
    assert responder(chat, peticion) == {}
    assert llamadas == [("¿Cuánto es 19 × 27?", ["deepseek/deepseek-v4.1-flash-1017"])]
    rechazo = responder(chat, {**peticion, "mensaje": 14, "texto": "persona@ejemplo.invalid"})
    assert "sin credenciales" in rechazo["texto"]
    assert len(llamadas) == 1
