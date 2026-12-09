from datetime import datetime, timezone

from asistente import chat_publico
from asistente.chat_publico_telegram import responder

AHORA = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
GRUPO, TEMA, BOT = -10012345, 99, 123


def mensaje(texto, *, usuario=7, grupo=GRUPO, tema=TEMA, chat="supergroup", tipo="message", **extra):
    return {tipo: {"chat": {"type": chat, "id": grupo}, "from": {"id": usuario},
                   "is_topic_message": True, "message_thread_id": tema,
                   "date": int(AHORA.timestamp()), "text": texto, **extra}}


def callback(dato, *, tema=TEMA, usuario=7):
    original = mensaje("pregunta", tema=tema, usuario=BOT)["message"]
    return {"callback_query": {"id": "test", "from": {"id": usuario}, "message": original, "data": dato}}


def test_receptor_acepta_respuesta_sin_comando_y_confirma_con_boton(monkeypatch):
    chat = chat_publico.ChatPublico()
    enviados = []
    monkeypatch.setattr(chat_publico.openrouter, "preguntar",
                        lambda texto, **_: (enviados.append(texto) or 0, "respuesta"))

    def entrada(update):
        return responder(update, chat, {"7"}, AHORA, grupo=GRUPO, tema=TEMA,
                         bot="hermes_publico_bot", bot_id=BOT)

    peticion = "/publico@hermes_publico_bot ¿Cuánto es 17 × 23?"
    assert entrada(mensaje(peticion, usuario=8)) is None
    assert entrada(mensaje(peticion, chat="private")) is None
    assert entrada(mensaje(peticion, grupo=-10012346)) is None
    assert entrada(mensaje(peticion, tema=55)) is None
    assert entrada(mensaje("/publico@hermes_privado_bot texto")) is None
    assert entrada(mensaje("texto suelto")) is None

    inicio = entrada(mensaje("/publico@hermes_publico_bot"))
    assert inicio["reply_markup"]["force_reply"] is True
    texto = "¿Cuánto es 19 × 27?"
    preview = entrada(mensaje(texto, reply_to_message={"from": {"id": BOT}}))
    assert preview["chat_id"] == GRUPO and preview["message_thread_id"] == TEMA
    assert texto in preview["text"]
    confirmar, cancelar = preview["reply_markup"]["inline_keyboard"][0]
    dato = confirmar["callback_data"]
    assert entrada(callback(dato, tema=55)) is None
    assert entrada(callback(dato, usuario=9)) is None
    assert entrada(mensaje("texto editado", tema=55, tipo="edited_message")) is None
    assert enviados == []
    assert entrada(callback(dato))["text"] == "respuesta"
    assert enviados == [texto]
    assert "caducó" in entrada(callback(dato))["text"]

    preview = entrada(mensaje(peticion))
    confirmar, cancelar = preview["reply_markup"]["inline_keyboard"][0]
    assert "cancelada" in entrada(callback(cancelar["callback_data"]))["text"]
    assert "caducó" in entrada(callback(confirmar["callback_data"]))["text"]
    assert enviados == [texto]
