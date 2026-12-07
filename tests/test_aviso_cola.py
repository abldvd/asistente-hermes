import json

import pytest

from asistente import aviso_cola, cola
from asistente.aviso_cola import avisos, texto_duracion
from asistente.cola import Disponibilidad as D, Respuesta
from asistente.estado import leer_json


@pytest.fixture(autouse=True)
def entorno(monkeypatch):
    monkeypatch.setenv("COLA_URL", "https://cola.test:11434")
    monkeypatch.setenv("COLA_TOKEN", "tok-secreto")
    monkeypatch.delenv("COLA_CA", raising=False)


def ev(n, tipo, hora="10:00", **datos):
    return {"n": n, "t": f"2026-12-07T{hora}:00+00:00", "tipo": tipo, **datos}


def servidor(todos, limite=500):
    """http falso que responde como el servidor: eventos con n > desde, como mucho 'limite'."""
    llamadas = []

    def http(metodo, url, cabeceras, cuerpo, timeout_s, contexto):
        llamadas.append(url)
        desde = int(url.rsplit("desde=", 1)[1])
        datos = [e for e in todos if e["n"] > desde][:limite]
        return Respuesta(200, {}, json.dumps({"eventos": datos, "ultimo": desde}).encode())

    http.llamadas = llamadas
    return http


def sin_red(*_a):
    raise ConnectionRefusedError()


PAUSA = [ev(1, "pausa_auto", codigo="juego"), ev(2, "corte", codigo="juego", cliente="lingarr"),
         ev(3, "reanudacion_auto", "11:25")]


def test_pausa_por_juego_avisa_con_lo_cortado():
    lineas, pausa = avisos(PAUSA[:2])
    assert lineas == ["⏸️ Cola de GPU en pausa: juego abierto. Cortado: lingarr."]
    assert pausa == PAUSA[0]["t"]
    assert "nada en curso" in avisos([ev(1, "pausa_auto", codigo="uso_externo")])[0][0]


def test_reanudacion_tras_pausa_avisada():
    assert avisos(PAUSA)[0][1] == "▶️ Cola de GPU reanudada tras 1 h 25 min."
    assert avisos(PAUSA)[1] is None


def test_pausas_no_avisables_y_paradas_manuales_no_avisan():
    caida = [ev(1, "pausa_auto", codigo="deteccion_caida"), ev(2, "reanudacion_auto")]
    assert avisos(caida) == ([], None)
    manual = [ev(1, "parada", motivo="x", origen="cli"), ev(2, "reanudacion", origen="cli"),
              ev(3, "espera_agotada", cliente="c"), ev(4, "error", detalle="d")]
    assert avisos(manual) == ([], None)


def test_reanudacion_manual_cierra_la_pausa_avisada():
    lineas, pausa = avisos([ev(1, "pausa_auto", codigo="juego"), ev(2, "reanudacion", "10:06")])
    assert lineas[1] == "▶️ Cola de GPU reanudada tras 6 min." and pausa is None


def test_reanudacion_con_errores_posteriores_lo_dice():
    con = avisos(PAUSA + [ev(4, "error", "11:26", detalle="d")])[0]
    assert con[1] == "▶️ Cola de GPU reanudada tras 1 h 25 min. (con errores)"
    antes = avisos([PAUSA[0], ev(2, "error", detalle="d"), PAUSA[2]])[0]
    assert antes[1] == "▶️ Cola de GPU reanudada tras 1 h 25 min."
    otra = avisos(PAUSA + [ev(4, "pausa_auto", codigo="ollama"), ev(5, "error")])[0]
    assert "(con errores)" not in otra[1]


def test_pausa_avisada_persiste_entre_ejecuciones():
    http = servidor(PAUSA[:1])
    aviso_cola.ejecutar(http)  # primera: silenciosa
    todos = PAUSA[:1] + [ev(2, "pausa_auto", codigo="juego")]
    assert aviso_cola.ejecutar(servidor(todos)) == ["⏸️ Cola de GPU en pausa: juego abierto. Cortado: nada en curso."]
    todos.append(ev(3, "reanudacion_auto", "10:30"))
    assert aviso_cola.ejecutar(servidor(todos)) == ["▶️ Cola de GPU reanudada tras 30 min."]


def test_texto_duracion():
    assert texto_duracion(85) == "1 h 25 min" and texto_duracion(6) == "6 min" and texto_duracion(120) == "2 h"


def test_guarda_ultimo_n():
    http = servidor([ev(1, "error"), ev(2, "error")])
    aviso_cola.ejecutar(http)
    assert leer_json("aviso_cola", None)["ultimo_n"] == 2
    aviso_cola.ejecutar(servidor([ev(1, "error"), ev(2, "error"), ev(3, "pausa_auto", codigo="juego")]))
    assert leer_json("aviso_cola", None)["ultimo_n"] == 3


def test_no_repite_aviso():
    aviso_cola.ejecutar(servidor([]))
    http = servidor(PAUSA[:1])
    assert len(aviso_cola.ejecutar(http)) == 1
    assert aviso_cola.ejecutar(http) == []
    assert http.llamadas[-1].endswith("desde=1")


def test_primera_ejecucion_no_avisa_de_lo_antiguo():
    todos = [ev(n, "pausa_auto", codigo="juego") if n % 2 else ev(n, "reanudacion_auto") for n in range(1, 1202)]
    http = servidor(todos)
    assert aviso_cola.ejecutar(http) == []
    assert leer_json("aviso_cola", None)["ultimo_n"] == 1201
    assert [u.rsplit("=", 1)[1] for u in http.llamadas] == ["0", "500", "1000"]
    assert aviso_cola.ejecutar(servidor(todos + [ev(1202, "reanudacion_auto", "11:00")]))[0].startswith("▶️")


def test_cola_apagada_silencio():
    assert cola.disponibilidad(sin_red) is D.APAGADO
    aviso_cola.ejecutar(servidor([ev(1, "error")]))
    antes = leer_json("aviso_cola", None)
    assert aviso_cola.ejecutar(sin_red) == []
    assert leer_json("aviso_cola", None) == antes


def test_error_http_silencio_sin_tocar_estado():
    aviso_cola.ejecutar(servidor([ev(1, "error")]))
    antes = leer_json("aviso_cola", None)
    http = lambda *a: Respuesta(500, {}, b"")  # noqa: E731
    assert aviso_cola.ejecutar(http) == []
    assert leer_json("aviso_cola", None) == antes


def test_numeracion_reiniciada_se_adopta_sin_avisar():
    aviso_cola.ejecutar(servidor([ev(n, "error") for n in range(1, 51)]))
    # servidor que ignora 'desde' tras reiniciar: devuelve eventos de numeración baja
    http = lambda *a: Respuesta(200, {}, json.dumps(  # noqa: E731
        {"eventos": [ev(1, "pausa_auto", codigo="juego"), ev(2, "pausa_auto", codigo="juego")], "ultimo": 2}).encode())
    assert aviso_cola.ejecutar(http) == []
    assert leer_json("aviso_cola", None) == {"ultimo_n": 2, "pausa_desde": None}


def test_main_imprime_solo_si_hay_aviso(monkeypatch, capsys):
    monkeypatch.setattr(aviso_cola, "ejecutar", lambda: [])
    assert aviso_cola.main() == 0 and capsys.readouterr().out == ""
    monkeypatch.setattr(aviso_cola, "ejecutar", lambda: ["a", "b"])
    aviso_cola.main()
    assert capsys.readouterr().out == "a\nb\n"


def test_fallo_propio_se_avisa_una_vez_al_dia(monkeypatch, capsys):
    def roto():
        raise ValueError("x")
    monkeypatch.setattr(aviso_cola, "ejecutar", roto)
    aviso_cola.main()
    assert "ValueError" in capsys.readouterr().out
    aviso_cola.main()
    assert capsys.readouterr().out == ""
