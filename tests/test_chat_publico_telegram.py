from datetime import datetime, timezone

from asistente import chat_publico
from asistente.chat_publico_telegram import responder

AHORA = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def mensaje(texto, *, usuario=7, chat="private", tipo="message", **extra):
    return {tipo: {"chat": {"type": chat, "id": usuario}, "from": {"id": usuario},
                   "date": int(AHORA.timestamp()), "text": texto, **extra}}


def test_receptor_no_envia_ediciones_ni_confirma_mensajes_de_otro_chat(monkeypatch):
    chat = chat_publico.ChatPublico()
    enviados = []
    monkeypatch.setattr(chat_publico.openrouter, "preguntar",
                        lambda texto, **_: (enviados.append(texto) or 0, "respuesta"))

    def entrada(update):
        return responder(update, chat, {"7"}, AHORA)

    assert entrada(mensaje("texto", usuario=8)) is None
    assert entrada(mensaje("texto", chat="group")) is None
    preview = entrada(mensaje("¿Cuánto es 17 × 23?"))
    comando = preview[1].splitlines()[-1]
    assert enviados == []
    assert entrada(mensaje("texto editado", tipo="edited_message")) is None
    assert "caducó" in entrada(mensaje(comando))[1]
    assert enviados == []
    preview = entrada(mensaje("¿Cuánto es 19 × 27?"))
    assert entrada(mensaje(preview[1].splitlines()[-1])) == (7, "respuesta")
    assert enviados == ["¿Cuánto es 19 × 27?"]
