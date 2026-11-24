"""Relevo TCP delante de Ollama: reenvía todo, pero corta a los clientes remotos mientras la cola de GPU está pausada.

Las conexiones desde loopback (asistente, houtini) pasan siempre. Las de fuera (Lingarr en el servidor de casa)
solo con la cola activa: al pausar se cierran en ~intervalo_s y se rechazan las nuevas.
Las loopback cuya petición en curso lleva más de espera_s sin ningún byte de respuesta (Ollama la tiene en cola)
cuentan como "en espera" salvo si piden un modelo de la propia cola (modelos_cola).
Escribe estado/relevo_ollama.json = {"remotas_abiertas": n, "locales_esperando": [modelo | "?"], "t": iso}
cada intervalo_s.
Se lanza con pythonw -m asistente.relevo_ollama (lo mantiene vivo el vigía).
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import sys
from datetime import datetime
from typing import Callable

from asistente import cola_gpu
from asistente.estado import cargar_config, escribir_json

NOMBRE = "relevo_ollama"
_TROZO = 65536
_OBSERVAR = 65536  # bytes de subida que se miran como mucho para encontrar el modelo
_MODELO = re.compile(rb'"model"\s*:\s*"([^"]+)"')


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


class _Local:
    """Seguimiento de la petición en curso de una conexión loopback (keep-alive: bytes de subida
    después de haber recibido respuesta = petición nueva)."""

    def __init__(self) -> None:
        self.desde: float | None = None  # loop.time() del primer byte de subida
        self.respondida = False
        self.modelo: str | None = None
        self._vistos = bytearray()

    def subida(self, datos: bytes, ahora: float) -> None:
        if self.desde is None or self.respondida:
            self.desde = ahora
            self.respondida = False
            self.modelo = None
            self._vistos = bytearray()
        if self.modelo is None and len(self._vistos) < _OBSERVAR:
            self._vistos += datos[:_OBSERVAR - len(self._vistos)]
            m = _MODELO.search(self._vistos)
            if m:
                self.modelo = m.group(1).decode("utf-8", "replace")
                self._vistos = bytearray()

    def esperando(self, ahora: float, espera_s: float, modelos_cola: set[str]) -> str | None:
        """Modelo (o "?") si lleva más de espera_s sin respuesta y no es de la cola; si no, None."""
        if self.respondida or self.desde is None or ahora - self.desde <= espera_s:
            return None
        if self.modelo in modelos_cola:
            return None
        return self.modelo or "?"


async def _copiar(r: asyncio.StreamReader, w: asyncio.StreamWriter,
                  al_leer: Callable[[bytes], None] | None = None) -> None:
    """Copia hasta EOF y lo propaga con write_eof (medio cierre); los errores suben."""
    while datos := await r.read(_TROZO):
        w.write(datos)
        if al_leer is not None:
            al_leer(datos)
        await w.drain()
    if w.can_write_eof():
        w.write_eof()


def _consulta_segura(pausada: Callable[[], bool]) -> bool:
    try:
        return bool(pausada())
    except Exception:
        return False


async def servir(escucha: tuple[str, int], destino: tuple[str, int], pausada: Callable[[], bool],
                 intervalo_s: float = 1.0, ip_de: Callable = _ip_de, sock: socket.socket | None = None,
                 modelos_cola: set[str] | None = None, espera_s: float = 5.0) -> None:
    """Sirve para siempre. Sin timeouts de lectura en conexiones establecidas (respuestas en streaming)."""
    remotas: dict[asyncio.StreamWriter, list[asyncio.StreamWriter]] = {}  # cliente -> [cliente, Ollama]
    locales: dict[asyncio.StreamWriter, _Local] = {}
    propios = set(modelos_cola or ())
    loop = asyncio.get_running_loop()

    async def atender(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        escritores = [w]
        try:
            ip = ip_de(w.get_extra_info("peername"))
            if not permitido(ip, _consulta_segura(pausada)):
                _cerrar(w, abortar=True)
                return
            al_subir = al_bajar = None
            if not permitido(ip, pausada=True):
                remotas[w] = escritores
            else:
                local = locales[w] = _Local()
                al_subir = lambda datos: local.subida(datos, loop.time())
                al_bajar = lambda datos: setattr(local, "respondida", True)
            ur, uw = await asyncio.open_connection(*destino)
            escritores.append(uw)
            subida = asyncio.ensure_future(_copiar(r, uw, al_subir))
            bajada = asyncio.ensure_future(_copiar(ur, w, al_bajar))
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
            locales.pop(w, None)
            _cerrar(*escritores)

    def cortar_remotas() -> None:
        for escritores in list(remotas.values()):
            _cerrar(*escritores, abortar=True)  # las tareas de atender limpian el diccionario al terminar

    async def vigilar() -> None:
        while True:
            if remotas and _consulta_segura(pausada):
                cortar_remotas()
                await asyncio.sleep(0)
            ahora = loop.time()
            esperando = [m for m in (l.esperando(ahora, espera_s, propios) for l in list(locales.values()))
                         if m is not None]
            try:
                escribir_json(NOMBRE, {"remotas_abiertas": len(remotas), "locales_esperando": esperando,
                                       "t": datetime.now().isoformat()})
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
    cola = cargar_config()["cola_gpu"]
    relevo = cola["relevo"]
    escucha, destino = _direccion(relevo["escucha"]), _direccion(relevo["destino"])
    try:
        sock = _socket_escucha(escucha)
    except OSError:
        return 0  # puerto ocupado: Ollama aún en ese puerto o un relevo ya en marcha
    asyncio.run(servir(escucha, destino, cola_gpu.pausada, sock=sock,
                       modelos_cola=set(cola.get("modelos_cola", []))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
