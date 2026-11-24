"""Relevo TCP delante de Ollama: reenvía todo, pero corta a los clientes remotos mientras la cola de GPU está pausada.

Las conexiones desde loopback (asistente, houtini) pasan siempre. Las de fuera (Lingarr en el servidor de casa)
solo con la cola activa: al pausar se cierran en ~intervalo_s y se rechazan las nuevas.
Escribe estado/relevo_ollama.json = {"remotas_abiertas": n, "t": iso} cada intervalo_s.
Se lanza con pythonw -m asistente.relevo_ollama (lo mantiene vivo el vigía).
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import sys
from datetime import datetime
from typing import Callable

from asistente import cola_gpu
from asistente.estado import cargar_config, escribir_json

NOMBRE = "relevo_ollama"
_TROZO = 65536


def permitido(ip: str, pausada: bool) -> bool:
    """Loopback (127.0.0.0/8, ::1, ::ffff:127.x) siempre; el resto solo si la cola no está pausada."""
    try:
        dir_ip = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if getattr(dir_ip, "ipv4_mapped", None):
        dir_ip = dir_ip.ipv4_mapped
    return dir_ip.is_loopback or not pausada


def _ip_de(peer) -> str:
    return str(peer[0]) if peer else ""


def _direccion(texto: str) -> tuple[str, int]:
    host, _, puerto = texto.rpartition(":")
    return host.strip("[]"), int(puerto)


def _socket_escucha(escucha: tuple[str, int]) -> socket.socket:
    """Bind exclusivo: si el puerto está ocupado lanza OSError (no comparte puerto con Ollama)."""
    familia = socket.AF_INET6 if ":" in escucha[0] else socket.AF_INET
    s = socket.socket(familia, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(escucha)
        s.listen(100)
        s.setblocking(False)
    except OSError:
        s.close()
        raise
    return s


def _cerrar(*writers: asyncio.StreamWriter, abortar: bool = False) -> None:
    for w in writers:
        try:
            if abortar:
                w.transport.abort()
            else:
                w.close()
        except Exception:
            pass


async def _copiar(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    """Copia hasta EOF y lo propaga con write_eof (medio cierre); los errores suben."""
    while datos := await r.read(_TROZO):
        w.write(datos)
        await w.drain()
    if w.can_write_eof():
        w.write_eof()


def _consulta_segura(pausada: Callable[[], bool]) -> bool:
    try:
        return bool(pausada())
    except Exception:
        return False


async def servir(escucha: tuple[str, int], destino: tuple[str, int], pausada: Callable[[], bool],
                 intervalo_s: float = 1.0, ip_de: Callable = _ip_de, sock: socket.socket | None = None) -> None:
    """Sirve para siempre. Sin timeouts de lectura en conexiones establecidas (respuestas en streaming)."""
    remotas: dict[asyncio.StreamWriter, list[asyncio.StreamWriter]] = {}  # cliente -> [cliente, Ollama]

    async def atender(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        escritores = [w]
        try:
            ip = ip_de(w.get_extra_info("peername"))
            if not permitido(ip, _consulta_segura(pausada)):
                _cerrar(w, abortar=True)
                return
            if not permitido(ip, pausada=True):
                remotas[w] = escritores
            ur, uw = await asyncio.open_connection(*destino)
            escritores.append(uw)
            subida = asyncio.ensure_future(_copiar(r, uw))
            bajada = asyncio.ensure_future(_copiar(ur, w))
            hecho, _ = await asyncio.wait({subida, bajada}, return_when=asyncio.FIRST_COMPLETED)
            if subida in hecho and subida.exception() is None:
                await asyncio.wait({bajada})  # el cliente terminó de enviar: esperar la respuesta entera
            for t in (subida, bajada):
                t.cancel()
            await asyncio.gather(subida, bajada, return_exceptions=True)
        except Exception:
            pass  # un fallo de conexión nunca tumba el servidor
        finally:
            remotas.pop(w, None)
            _cerrar(*escritores)

    def cortar_remotas() -> None:
        for escritores in list(remotas.values()):
            _cerrar(*escritores, abortar=True)  # las tareas de atender limpian el diccionario al terminar

    async def vigilar() -> None:
        while True:
            if remotas and _consulta_segura(pausada):
                cortar_remotas()
                await asyncio.sleep(0)
            try:
                escribir_json(NOMBRE, {"remotas_abiertas": len(remotas), "t": datetime.now().isoformat()})
            except Exception:
                pass
            await asyncio.sleep(intervalo_s)

    if sock is None:
        sock = _socket_escucha(escucha)
    servidor = await asyncio.start_server(atender, sock=sock)
    vigia = asyncio.ensure_future(vigilar())
    try:
        async with servidor:
            await servidor.serve_forever()
    finally:
        vigia.cancel()


def main() -> int:
    relevo = cargar_config()["cola_gpu"]["relevo"]
    escucha, destino = _direccion(relevo["escucha"]), _direccion(relevo["destino"])
    try:
        sock = _socket_escucha(escucha)
    except OSError:
        return 0  # puerto ocupado: Ollama aún en ese puerto o un relevo ya en marcha
    asyncio.run(servir(escucha, destino, cola_gpu.pausada, sock=sock))
    return 0


if __name__ == "__main__":
    sys.exit(main())
