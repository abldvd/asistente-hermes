"""Transporte local del tema OpenRouter."""

import json
import os
from pathlib import Path
import socket
import socketserver
from datetime import datetime, timezone

from asistente.chat_publico import ChatPublico

LIMITE = 32768
TIEMPO = 190


def solicitar(ruta: str, peticion: dict) -> dict:
    with socket.socket(socket.AF_UNIX) as conexion:
        conexion.settimeout(TIEMPO)
        conexion.connect(ruta)
        with conexion.makefile("rwb") as flujo:
            flujo.write(json.dumps(peticion).encode() + b"\n")
            flujo.flush()
            return json.loads(flujo.readline(LIMITE))


def responder(chat: ChatPublico, peticion: dict) -> dict:
    autor = peticion["autor"]
    accion = peticion["accion"]
    ahora = datetime.now(timezone.utc)
    if accion == "proponer":
        propuesta = chat.proponer(autor, peticion["texto"], ahora)
        if propuesta is None:
            return {"texto": "Escribe una pregunta pública sin credenciales ni datos personales."}
        contexto = "".join(f"Pregunta anterior: {p}\nRespuesta anterior: {r}\n\n"
                           for p, r in propuesta.contexto)
        return {
            "texto": f"Texto y contexto que se enviarán a OpenRouter:\n\n{contexto}{propuesta.texto}",
            "propuesta": propuesta.id,
        }
    if accion == "confirmar":
        resultado = chat.confirmar(autor, peticion["propuesta"], ahora)
        return {"texto": resultado[1][:3900] if resultado else "La solicitud caducó o se canceló."}
    if accion == "cancelar":
        chat.cancelar(autor, peticion.get("propuesta"))
        return {"texto": "Solicitud cancelada."}
    if accion == "reiniciar":
        chat.reiniciar(autor)
        return {"texto": "Conversación pública nueva."}
    return {"texto": "Acción pública desconocida."}


def servir(ruta: Path, historial: Path) -> None:
    chat = ChatPublico(historial)

    class Peticion(socketserver.StreamRequestHandler):
        timeout = 5

        def handle(self):
            try:
                datos = json.loads(self.rfile.readline(LIMITE))
                respuesta = responder(chat, datos)
                self.wfile.write(json.dumps(respuesta).encode() + b"\n")
            except (OSError, ValueError, TypeError, KeyError):
                return

    ruta.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(ruta), Peticion) as servidor:
        ruta.chmod(0o660)
        servidor.serve_forever()


if __name__ == "__main__":
    servir(Path(os.environ["HERMES_PUBLICO_SOCKET"]), Path(os.environ["HERMES_PUBLICO_HISTORIAL"]))
