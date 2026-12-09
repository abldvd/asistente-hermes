from datetime import datetime, timezone

from asistente import chat_publico
from asistente.chat_publico_telegram import responder

AHORA = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
GRUPO, TEMA = -10012345, 99


def mensaje(texto, *, usuario=7, grupo=GRUPO, tema=TEMA, chat="supergroup", tipo="message"):
    return {tipo: {"chat": {"type": chat, "id": grupo}, "from": {"id": usuario},
                   "is_topic_message": True, "message_thread_id": tema,
                   "date": int(AHORA.timestamp()), "text": texto}}


def test_receptor_acepta_solo_comandos_del_grupo_tema_y_autor_configurados(monkeypatch):
    chat = chat_publico.ChatPublico()
    enviados = []
    monkeypatch.setattr(chat_publico.openrouter, "preguntar",
                        lambda texto, **_: (enviados.append(texto) or 0, "respuesta"))

    def entrada(update):
        return responder(update, chat, {"7"}, AHORA, grupo=GRUPO, tema=TEMA, bot="hermes_publico_bot")

    peticion = "/publico@hermes_publico_bot ¿Cuánto es 17 × 23?"
    assert entrada(mensaje(peticion, usuario=8)) is None
    assert entrada(mensaje(peticion, chat="private")) is None
    assert entrada(mensaje(peticion, grupo=-10012346)) is None
    assert entrada(mensaje(peticion, tema=55)) is None
    assert entrada(mensaje("/publico@hermes_privado_bot texto")) is None
    assert entrada(mensaje("texto suelto")) is None

    grupo, tema, preview = entrada(mensaje(peticion))
    assert (grupo, tema) == (GRUPO, TEMA)
    comando = preview.splitlines()[-1]
    assert comando.startswith("/confirmar@hermes_publico_bot ")
    assert entrada(mensaje(comando, tema=55)) is None
    assert entrada(mensaje("texto editado", tema=55, tipo="edited_message")) is None
    assert enviados == []
    assert entrada(mensaje("texto editado", tipo="edited_message")) is None
    assert "caducó" in entrada(mensaje(comando))[2]
    assert enviados == []
    preview = entrada(mensaje("/publico ¿Cuánto es 19 × 27?"))[2]
    assert entrada(mensaje(preview.splitlines()[-1])) == (GRUPO, TEMA, "respuesta")
    assert enviados == ["¿Cuánto es 19 × 27?"]
