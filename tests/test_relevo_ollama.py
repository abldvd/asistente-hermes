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



async def _sin_respuesta(r, w):
    try:
        while await r.read(65536):
            pass
    finally:
        w.close()


async def _responde_tras(r, w, retraso_s: float):
    try:
        await r.read(65536)
        await asyncio.sleep(retraso_s)
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        await w.drain()
        while await r.read(65536):
            pass
    finally:
        w.close()


def _post(modelo: str) -> bytes:
    cuerpo = ('{"model": "%s", "prompt": "hola", "stream": false}' % modelo).encode()
    return (b"POST /api/generate HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(cuerpo)) + cuerpo


def _esperando() -> list:
    return leer_json("relevo_ollama", {}).get("locales_esperando")


async def _con_relevo(manejador, ip: str, cuerpo):
    destino_srv = await asyncio.start_server(manejador, "127.0.0.1", 0)
    destino = ("127.0.0.1", destino_srv.sockets[0].getsockname()[1])
    escucha = ("127.0.0.1", _puerto_libre())
    relevo = asyncio.create_task(relevo_ollama.servir(
        escucha, destino, lambda: False, intervalo_s=0.1, ip_de=lambda peer: ip,
        modelos_cola={"gemma4:12b"}, espera_s=0.3))
    await asyncio.sleep(0.3)
    try:
        r, w = await asyncio.open_connection(*escucha)
        try:
            return await cuerpo(r, w)
        finally:
            w.close()
    finally:
        relevo.cancel()
        destino_srv.close()
        await asyncio.gather(relevo, return_exceptions=True)


def _enviar_y_mirar(peticion: bytes, espera_s: float = 0.7):
    async def cuerpo(r, w):
        w.write(peticion)
        await w.drain()
        await asyncio.sleep(espera_s)
        return _esperando()
    return cuerpo


def test_local_sin_respuesta_cuenta_como_espera():
    assert asyncio.run(_con_relevo(_sin_respuesta, "127.0.0.1", _enviar_y_mirar(_post("gemma4-64k")))) == ["gemma4-64k"]


def test_local_del_modelo_de_cola_no_cuenta():
    assert asyncio.run(_con_relevo(_sin_respuesta, "127.0.0.1", _enviar_y_mirar(_post("gemma4:12b")))) == []


def test_local_sin_modelo_cuenta_como_interrogacion():
    peticion = b"POST /api/generate HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}"
    assert asyncio.run(_con_relevo(_sin_respuesta, "127.0.0.1", _enviar_y_mirar(peticion))) == ["?"]


def test_local_con_respuesta_deja_de_esperar():
    async def cuerpo(r, w):
        w.write(_post("gemma4-64k"))
        await w.drain()
        await asyncio.sleep(0.45)
        antes = _esperando()
        assert await asyncio.wait_for(r.readuntil(b"ok"), 3)
        await asyncio.sleep(0.3)
        return antes, _esperando()
    manejador = lambda r, w: _responde_tras(r, w, 0.5)
    assert asyncio.run(_con_relevo(manejador, "127.0.0.1", cuerpo)) == (["gemma4-64k"], [])


def test_local_rapido_no_cuenta():
    vistos = []

    async def cuerpo(r, w):
        w.write(b"GET /api/ps HTTP/1.1\r\nHost: x\r\n\r\n")
        await w.drain()
        await asyncio.wait_for(r.readuntil(b"ok"), 3)
        for _ in range(6):
            await asyncio.sleep(0.1)
            vistos.append(_esperando())
        return vistos
    manejador = lambda r, w: _responde_tras(r, w, 0)
    assert all(v == [] for v in asyncio.run(_con_relevo(manejador, "127.0.0.1", cuerpo)))


def test_remoto_no_cuenta_como_espera():
    assert asyncio.run(_con_relevo(_sin_respuesta, REMOTA, _enviar_y_mirar(_post("gemma4-64k")))) == []



async def _responde_solo_la_primera(r, w):
    try:
        await r.read(65536)
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        await w.drain()
        while await r.read(65536):
            pass
    finally:
        w.close()


def _dos_peticiones(segunda: bytes):
    async def cuerpo(r, w):
        w.write(_post("gemma4:12b"))
        await w.drain()
        await asyncio.wait_for(r.readuntil(b"ok"), 3)
        await asyncio.sleep(0.2)
        w.write(segunda)
        await w.drain()
        await asyncio.sleep(0.7)
        return _esperando()
    return cuerpo


def test_segunda_peticion_en_conexion_reutilizada_cuenta():
    r = asyncio.run(_con_relevo(_responde_solo_la_primera, "127.0.0.1", _dos_peticiones(_post("gemma4-64k"))))
    assert r == ["gemma4-64k"]


def test_segunda_peticion_de_modelo_de_cola_no_cuenta():
    r = asyncio.run(_con_relevo(_responde_solo_la_primera, "127.0.0.1", _dos_peticiones(_post("gemma4:12b"))))
    assert r == []
