from asistente import vigia


def test_con_juego_descarga_cada_modelo_cargado():
    descargados = []
    n = vigia.paso(juego=True, cargados=lambda: ["gemma4-64k", "otro"], descargar=descargados.append)
    assert n == 2 and descargados == ["gemma4-64k", "otro"]


def test_sin_juego_no_toca_nada():
    descargados = []
    assert vigia.paso(juego=False, cargados=lambda: ["gemma4-64k"], descargar=descargados.append) == 0
    assert descargados == []


def test_error_al_descargar_no_rompe_el_bucle():
    def falla(_):
        raise OSError("ollama caído")
    assert vigia.paso(juego=True, cargados=lambda: ["m"], descargar=falla) == 0


# --- cola de GPU ---
from datetime import datetime, timedelta

import pytest

from asistente import cola_gpu
from asistente.gpu_uso import Ocupante

_CFG = {"cola_gpu": {"reanudar_min": 5, "puerto_whisper": 1}}
_T0 = datetime(2026, 11, 24, 12, 0, 0)


def _cola(ocupantes, llamadas, whisper=False, fallos=None, lingarr=False, cola_cargada=None):
    return dict(
        ocupantes=lambda cfg: ocupantes,
        pausar=lambda cfg, **kw: llamadas.append(("pausar",)) or ["whisper"],
        reanudar=lambda cfg, cortado: llamadas.append(("reanudar", list(cortado))) or list(fallos or []),
        whisper_vivo=lambda cfg: whisper,
        lingarr_abierto=lambda cfg: lingarr,
        descargar_cola=lambda cfg: list(cola_cargada or []),
    )


def test_paso_cola_pausa_llama_a_pausar_una_vez():
    llamadas = []
    occ = [Ocupante("juego", "x.exe")]
    ev1 = vigia.paso_cola(_CFG, _T0, **_cola(occ, llamadas))
    ev2 = vigia.paso_cola(_CFG, _T0 + timedelta(seconds=30), **_cola(occ, llamadas))
    assert llamadas == [("pausar",)]
    assert [e["evento"] for e in ev1] == ["pausa"] and ev1[0]["cortado"] == ["whisper"]
    assert ev2 == []
    assert cola_gpu.cargar()["cortado"] == ["whisper"]


def test_paso_cola_reanuda_pasa_lo_cortado():
    llamadas = []
    occ = [Ocupante("juego", "x.exe")]
    vigia.paso_cola(_CFG, _T0, **_cola(occ, llamadas))
    llamadas.clear()
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=1), **_cola([], llamadas))
    ev = vigia.paso_cola(_CFG, _T0 + timedelta(minutes=7), **_cola([], llamadas))
    assert [e["evento"] for e in ev] == ["reanuda"]
    assert llamadas == [("reanudar", ["whisper"])]
    est = cola_gpu.cargar()
    assert est["estado"] == "activa" and not est.get("cortado")


def test_reanuda_guarda_estado_activa_antes_de_reanudar():
    occ = [Ocupante("juego", "x.exe")]
    vigia.paso_cola(_CFG, _T0, **_cola(occ, []))
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=1), **_cola([], []))
    vistos = []
    kw = _cola([], [])
    kw["reanudar"] = lambda cfg, c: vistos.append(cola_gpu.cargar()["estado"])
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=7), **kw)
    assert vistos == ["activa"]


def _pausa_y_libre(fallos, pausar_da=("whisper",)):
    occ = [Ocupante("juego", "x.exe")]
    kw = _cola(occ, [])
    kw["pausar"] = lambda cfg, **k: list(pausar_da)
    vigia.paso_cola(_CFG, _T0, **kw)
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=1), **_cola([], []))
    llamadas = []
    ev = vigia.paso_cola(_CFG, _T0 + timedelta(minutes=7), **_cola([], llamadas, fallos=fallos))
    assert [e["evento"] for e in ev] == ["reanuda"] and len(llamadas) == 1


def test_reanudar_con_fallo_critico_conserva_cortado():
    _pausa_y_libre(["esperar_whisper"])
    est = cola_gpu.cargar()
    assert est["estado"] == "activa" and est["cortado"] == ["whisper"]


def test_fallo_critico_se_reintenta_como_mucho_cada_5_min():
    _pausa_y_libre(["whisper"])
    llamadas = []
    for m in (8, 11):
        assert vigia.paso_cola(_CFG, _T0 + timedelta(minutes=m), **_cola([], llamadas)) == []
    assert llamadas == []
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=12), **_cola([], llamadas, fallos=["whisper"]))
    assert llamadas == [("reanudar", ["whisper"])]
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=16), **_cola([], llamadas))
    assert len(llamadas) == 1
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=17), **_cola([], llamadas))
    assert len(llamadas) == 2
    est = cola_gpu.cargar()
    assert not est.get("cortado") and "intento_reanudar" not in est
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=30), **_cola([], llamadas))
    assert len(llamadas) == 2


def test_fallo_critico_sin_nada_cortado_tambien_se_reintenta():
    _pausa_y_libre(["esperar_whisper"], pausar_da=())
    llamadas = []
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=12), **_cola([], llamadas))
    assert llamadas == [("reanudar", [])]


def test_fallo_no_critico_no_se_reintenta():
    _pausa_y_libre(["busquedas", "subs"])
    est = cola_gpu.cargar()
    assert not est.get("cortado") and "intento_reanudar" not in est
    llamadas = []
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=20), **_cola([], llamadas))
    assert llamadas == []


def test_reanudar_que_revienta_deja_el_reintento_pendiente():
    occ = [Ocupante("juego", "x.exe")]
    vigia.paso_cola(_CFG, _T0, **_cola(occ, []))
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=1), **_cola([], []))
    kw = _cola([], [])

    def revienta(cfg, cortado):
        raise KeyboardInterrupt  # proceso muerto a mitad de reanudar
    kw["reanudar"] = revienta
    try:
        vigia.paso_cola(_CFG, _T0 + timedelta(minutes=7), **kw)
    except KeyboardInterrupt:
        pass
    llamadas = []
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=12), **_cola([], llamadas))
    assert llamadas == [("reanudar", ["whisper"])]


def test_juego_durante_reintento_pendiente_conserva_cortado():
    _pausa_y_libre(["whisper"])
    occ = [Ocupante("juego", "x.exe")]
    kw = _cola(occ, [])
    kw["pausar"] = lambda cfg, **k: []
    ev = vigia.paso_cola(_CFG, _T0 + timedelta(minutes=8), **kw)
    assert ev[0]["evento"] == "pausa" and ev[0]["cortado"] == ["whisper"]
    assert "intento_reanudar" not in cola_gpu.cargar()
    llamadas = []
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=9), **_cola([], llamadas))
    vigia.paso_cola(_CFG, _T0 + timedelta(minutes=15), **_cola([], llamadas))
    assert llamadas == [("reanudar", ["whisper"])]


def test_pausa_foto_de_lingarr_antes_de_guardar_y_guarda_antes_de_pausar():
    vistos = []
    kw = _cola([Ocupante("juego", "x.exe")], [])

    def foto(cfg):
        vistos.append(("foto", cola_gpu.cargar()["estado"]))
        return True

    def pausar(cfg, **k):
        vistos.append(("pausar", cola_gpu.cargar()["estado"], k))
        return ["transcripción de Whisper"]
    kw["lingarr_abierto"], kw["pausar"] = foto, pausar
    ev = vigia.paso_cola(_CFG, _T0, **kw)
    assert vistos == [("foto", "activa"), ("pausar", "pausada", {"lingarr": True})]
    assert ev[0]["cortado"] == ["transcripción de Whisper"]


def test_foto_de_lingarr_que_falla_cuenta_como_cerrado():
    kw = _cola([Ocupante("juego", "x.exe")], [])

    def mal(cfg):
        raise OSError("x")
    recibido = []
    kw["lingarr_abierto"] = mal
    kw["pausar"] = lambda cfg, **k: recibido.append(k) or []
    vigia.paso_cola(_CFG, _T0, **kw)
    assert recibido == [{"lingarr": False}]


def test_pausa_estable_vuelve_a_descargar_modelos_de_cola(estado_temporal):
    occ = [Ocupante("juego", "x.exe")]
    vigia.paso_cola(_CFG, _T0, **_cola(occ, []))
    pedidas = []
    kw = _cola(occ, [])
    kw["descargar_cola"] = lambda cfg: pedidas.append(1) or ["gemma4:12b"]
    vigia.paso_cola(_CFG, _T0 + timedelta(seconds=30), **kw)
    assert pedidas == [1]
    assert "gemma4:12b" in (estado_temporal / "vigia.log").read_text(encoding="utf-8")
    kw["descargar_cola"] = lambda cfg: pedidas.append(1) or []
    vigia.paso_cola(_CFG, _T0 + timedelta(seconds=60), **kw)
    assert pedidas == [1, 1]


def test_excepcion_en_ocupantes_no_rompe_el_vigia():
    def falla(cfg):
        raise OSError("nvidia-smi")
    antes = cola_gpu.cargar()
    kw = _cola([], [])
    kw["ocupantes"] = falla
    assert vigia.paso_cola(_CFG, _T0, **kw) == []
    assert cola_gpu.cargar() == antes


def test_paso_cola_pausada_reintenta_matar_whisper():
    llamadas = []
    occ = [Ocupante("juego", "x.exe")]
    vigia.paso_cola(_CFG, _T0, **_cola(occ, llamadas))
    kw = _cola(occ, llamadas, whisper=True)
    kw["pausar"] = lambda cfg, **k: llamadas.append(("pausar",)) or ["subs"]
    ev = vigia.paso_cola(_CFG, _T0 + timedelta(seconds=30), **kw)
    assert ev == []
    assert llamadas == [("pausar",), ("pausar",)]
    assert cola_gpu.cargar()["cortado"] == ["whisper", "subs"]


# --- relevo de Ollama ---
def test_asegurar_relevo_lanza_si_no_escucha_y_limita_a_uno_por_minuto(monkeypatch):
    monkeypatch.setattr(vigia, "_ultimo_lanzamiento", None)
    cfg = {"cola_gpu": {"relevo": {"escucha": "0.0.0.0:11434", "destino": "127.0.0.1:11435"}}}
    conexiones, lanzados, t = [], [], [1000.0]

    def no_escucha(host, puerto):
        conexiones.append((host, puerto))
        raise OSError("rechazada")

    kw = dict(conectar=no_escucha, lanzar=lambda: lanzados.append(1), ahora=lambda: t[0])
    assert vigia.asegurar_relevo(cfg, **kw) is True
    assert conexiones == [("127.0.0.1", 11434)] and lanzados == [1]
    t[0] += 30
    assert vigia.asegurar_relevo(cfg, **kw) is False and lanzados == [1]
    t[0] += 31
    assert vigia.asegurar_relevo(cfg, **kw) is True and lanzados == [1, 1]
    assert vigia.asegurar_relevo(cfg, conectar=lambda h, p: None, lanzar=kw["lanzar"],
                                 ahora=lambda: t[0] + 120) is False
    assert lanzados == [1, 1]


def test_asegurar_relevo_sin_config_no_hace_nada(monkeypatch):
    monkeypatch.setattr(vigia, "_ultimo_lanzamiento", None)
    lanzados = []
    assert vigia.asegurar_relevo({"cola_gpu": {}}, conectar=lambda h, p: None,
                                 lanzar=lambda: lanzados.append(1), ahora=lambda: 0.0) is False
    assert lanzados == []


# --- vuelta del bucle principal ---
def test_vuelta_asegura_el_relevo_antes_que_nada():
    assert [n for n, _ in vigia._pasos_vuelta()] == ["relevo", "juego", "cola"]


def test_vuelta_sigue_tras_un_fallo_y_lo_anota_como_mucho_cada_10_min(estado_temporal, monkeypatch):
    monkeypatch.setattr(vigia, "_ultimo_fallo", {})
    hechos = []

    def mal():
        raise ValueError("roto")
    pasos = [("cola", mal), ("relevo", lambda: hechos.append(1))]
    t = [0.0]
    vigia.vuelta(pasos, reloj=lambda: t[0])
    t[0] = 300
    vigia.vuelta(pasos, reloj=lambda: t[0])
    assert hechos == [1, 1]
    lineas = (estado_temporal / "vigia.log").read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 1
    assert "cola" in lineas[0] and "ValueError: roto" in lineas[0] and "test_vigia.py" in lineas[0]
    t[0] = 601
    vigia.vuelta(pasos, reloj=lambda: t[0])
    assert len((estado_temporal / "vigia.log").read_text(encoding="utf-8").splitlines()) == 2


def test_paso_cola_con_manual_pausa_y_corta():
    llamadas = []
    kw = _cola([], llamadas)
    ev = vigia.paso_cola(_CFG, _T0, manual=lambda: [Ocupante("manual", "pausa manual")], **kw)
    assert cola_gpu.cargar()["tipo"] == "manual"
    assert cola_gpu.cargar()["cortado"] == ["whisper"]
    assert ev[0]["evento"] == "pausa"


def test_esperar_vuelve_al_cambiar_la_firma():
    firmas = iter([1.0, 1.0, 2.0])
    dormidas = []
    vigia.esperar(30, firma=lambda: next(firmas), sleep=dormidas.append, paso=1.0)
    assert len(dormidas) == 2


def test_esperar_sin_cambios_agota_el_tiempo():
    dormidas = []
    vigia.esperar(3, firma=lambda: 1.0, sleep=dormidas.append, paso=1.0)
    assert len(dormidas) == 3


def test_esperar_con_inicial_nota_un_cambio_ocurrido_antes():
    dormidas = []
    vigia.esperar(30, firma=lambda: 2.0, sleep=dormidas.append, paso=1.0, inicial=1.0)
    assert len(dormidas) == 1


def test_ciclo_toma_la_firma_antes_de_la_vuelta():
    estado = {"firma": 1.0}
    visto = {}
    vigia.ciclo(vuelta_fn=lambda: estado.update(firma=2.0),
                esperar_fn=lambda s, inicial: visto.update(inicial=inicial),
                firma=lambda: estado["firma"])
    assert visto["inicial"] == 1.0


@pytest.mark.parametrize("juego,causa", [(True, "juego abierto"), (False, "pausa manual")])
def test_paso_juego_log_segun_causa(monkeypatch, juego, causa):
    logs = []
    monkeypatch.setattr(vigia, "cargar_config", lambda: {})
    monkeypatch.setattr(vigia, "_juego_por_procesos_o_gpu", lambda cfg: juego)
    monkeypatch.setattr(vigia.pausa_manual, "activa", lambda: True)
    monkeypatch.setattr(vigia, "paso", lambda *a, **k: 2)
    monkeypatch.setattr(vigia, "_log", lambda t, m: logs.append(m))
    vigia._paso_juego()
    assert logs == [f"{causa}: 2 modelo(s) descargado(s)"]
