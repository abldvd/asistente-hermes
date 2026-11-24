import asyncio
import socket
import threading

from asistente import relevo_ollama
from asistente.estado import leer_json

REMOTA = "203.0.113.5"  # rango de documentación (RFC 5737)


def test_loopback_siempre_permitido():
    for ip in ("127.0.0.1", "127.8.9.10", "::1", "::ffff:127.0.0.1"):
        assert relevo_ollama.permitido(ip, pausada=True)
        assert relevo_ollama.permitido(ip, pausada=False)


def test_remoto_solo_con_cola_activa():
    for ip in (REMOTA, "::ffff:203.0.113.5", "2001:db8::1", "no-es-ip"):
        assert relevo_ollama.permitido(ip, pausada=False) is (ip != "no-es-ip")
        assert not relevo_ollama.permitido(ip, pausada=True)


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _eco(r, w):
    try:
        while datos := await r.read(65536):
            w.write(datos)
            await w.drain()
    finally:
        w.close()


async def _pide(r, w, texto: bytes) -> bytes:
    w.write(texto)
    await w.drain()
    return await asyncio.wait_for(r.readexactly(len(texto)), 3)


async def _cerrada(r, limite_s: float) -> bool:
    try:
        return await asyncio.wait_for(r.read(1), limite_s) == b""
    except (ConnectionError, OSError):
        return True


async def _escenario():
    eco = await asyncio.start_server(_eco, "127.0.0.1", 0)
    destino = ("127.0.0.1", eco.sockets[0].getsockname()[1])
    escucha = ("127.0.0.1", _puerto_libre())
    estado = {"pausada": False, "ip": REMOTA}
    relevo = asyncio.create_task(relevo_ollama.servir(
        escucha, destino, lambda: estado["pausada"], intervalo_s=0.2,
        ip_de=lambda peer: estado["ip"]))
    await asyncio.sleep(0.3)
    try:
        r_rem, w_rem = await asyncio.open_connection(*escucha)
        assert await _pide(r_rem, w_rem, b"hola remota") == b"hola remota"
        estado["ip"] = "127.0.0.1"
        r_loc, w_loc = await asyncio.open_connection(*escucha)
        assert await _pide(r_loc, w_loc, b"hola local") == b"hola local"
        await asyncio.sleep(0.5)
        assert leer_json("relevo_ollama", {})["remotas_abiertas"] == 1

        estado["pausada"] = True
        assert await _cerrada(r_rem, 3)
        assert await _pide(r_loc, w_loc, b"sigo") == b"sigo"

        estado["ip"] = REMOTA
        r_nueva, w_nueva = await asyncio.open_connection(*escucha)
        try:
            w_nueva.write(b"otra")
            await w_nueva.drain()
        except (ConnectionError, OSError):
            pass
        assert await _cerrada(r_nueva, 3)
        await asyncio.sleep(0.5)
        assert leer_json("relevo_ollama", {})["remotas_abiertas"] == 0
        for w in (w_rem, w_loc, w_nueva):
            w.close()
    finally:
        relevo.cancel()
        eco.close()
        await asyncio.gather(relevo, return_exceptions=True)


def test_relevo_reenvia_y_corta_remotas_al_pausar():
    asyncio.run(_escenario())


def test_bind_ocupado_sale_sin_error(monkeypatch):
    ocupado = socket.socket()
    ocupado.bind(("127.0.0.1", 0))
    ocupado.listen()
    puerto = ocupado.getsockname()[1]
    cfg = {"cola_gpu": {"relevo": {"escucha": f"127.0.0.1:{puerto}", "destino": "127.0.0.1:1"}}}
    monkeypatch.setattr(relevo_ollama, "cargar_config", lambda: cfg)
    resultado = []
    hilo = threading.Thread(target=lambda: resultado.append(relevo_ollama.main()), daemon=True)
    hilo.start()
    hilo.join(5)
    ocupado.close()
    assert resultado == [0]
