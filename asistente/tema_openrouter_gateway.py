import asyncio
import os

from asistente.publico_socket import solicitar
from asistente.tema_openrouter import DestinoPublico, registrar_tema


def registrar(app):
    ruta = os.environ.get("HERMES_PUBLICO_SOCKET")
    if not ruta:
        return
    destino = DestinoPublico(
        chat=int(os.environ["HERMES_PUBLICO_CHAT"]),
        tema=int(os.environ["HERMES_PUBLICO_TEMA"]),
        usuario=int(os.environ["HERMES_PUBLICO_USUARIO"]),
    )

    from datetime import datetime, timedelta, timezone

    inicio = datetime.now(timezone.utc).replace(microsecond=0)

    async def atender(update, contexto):
        if boton := update.callback_query:
            await boton.answer("Botón antiguo. Escribe una nueva pregunta en este tema.")
            return
        if update.edited_message:
            return
        mensaje = update.effective_message
        if mensaje.date < inicio or not timedelta() <= datetime.now(timezone.utc) - mensaje.date <= timedelta(minutes=5):
            return
        peticion = {"autor": str(destino.usuario)}
        texto = mensaje.text or ""
        comando, _, argumento = texto.partition(" ")
        if comando == "/modelo":
            alias = argumento.strip().casefold()
            if alias:
                peticion.update(accion="elegir", modelo=alias)
            else:
                peticion["accion"] = "modelos"
        elif comando == "/nueva":
            peticion["accion"] = "reiniciar"
        elif texto and not texto.startswith("/") and not (
            mensaje.forward_origin or mensaje.external_reply or mensaje.quote
        ):
            peticion.update(accion="enviar", texto=texto, mensaje=mensaje.message_id)
        else:
            await mensaje.reply_text("Escribe texto público nuevo o usa /modelo o /nueva.",
                                     message_thread_id=destino.tema)
            return
        try:
            salida = await asyncio.to_thread(solicitar, ruta, peticion)
        except (OSError, ValueError):
            await mensaje.reply_text("OpenRouter no está disponible en este momento.",
                                     message_thread_id=destino.tema)
            return
        if respuesta := salida.get("texto"):
            await mensaje.reply_text(respuesta, message_thread_id=destino.tema)

    registrar_tema(app, destino, atender)
