import pytest

from asistente import bazarr, cola_acciones, cola_gpu, gpu_uso

CFG = {"cola_gpu": {"puerto_whisper": 9000, "modelos_cola": ["gemma4:12b"],
                    "tarea_whisper": "Whisper ASR (Bazarr)",
                    "tarea_subs": "Subtitulos traduccion (Bazarr)"}}


class R:
    def __init__(self, out="", code=0):
        self.stdout = out.encode("utf-8")
        self.returncode = code


class Falso:
    def __init__(self, subs_estado="Ready", falla=()):
        self.cmds = []
        self.subs_estado = subs_estado
        self.falla = falla

    def __call__(self, cmd, **kw):
        self.cmds.append(cmd)
        if cmd[0] == "powershell":
            return R(f"{self.subs_estado}\r\n")
        if cmd[0] in self.falla or cmd[:2] == list(self.falla)[:2]:
            return R("", 1)
        return R()


@pytest.fixture
def entorno(monkeypatch):
    monkeypatch.setattr(gpu_uso, "pids_cola", lambda puerto: {50, 49})
    monkeypatch.setattr(gpu_uso, "_nombres", lambda: {49: "whisper-asr-webservice.exe", 50: "python.exe"})
    monkeypatch.setattr(gpu_uso, "_modelos_ollama", lambda: [])
    monkeypatch.setattr(cola_acciones, "cortar_lingarr", lambda cfg, ej: False)
    monkeypatch.setattr(cola_acciones, "restaurar_lingarr", lambda cfg, ej: None)
    llamadas = []
    monkeypatch.setattr(bazarr, "lanzar_busquedas", lambda: llamadas.append(1))
    monkeypatch.setattr(bazarr, "reiniciar_pausas", lambda: llamadas.append("reset"))
    monkeypatch.setattr(cola_gpu, "registrar", lambda ev: llamadas.append(ev))
    return llamadas


def test_pausar_mata_whisper_y_su_padre(entorno):
    f = Falso()
    cortado = cola_acciones.pausar(CFG, f)
    assert ["taskkill", "/F", "/T", "/PID", "49"] in f.cmds
    assert ["taskkill", "/F", "/T", "/PID", "50"] not in f.cmds
    assert "transcripción de Whisper" in cortado


def test_pausar_sin_whisper_no_mata_nada(entorno, monkeypatch):
    monkeypatch.setattr(gpu_uso, "pids_cola", lambda puerto: set())
    f = Falso()
    assert cola_acciones.pausar(CFG, f) == []
    assert not any(c[0] == "taskkill" for c in f.cmds)


def test_pausar_para_tarea_de_subs_en_marcha(entorno):
    f = Falso("Running")
    cortado = cola_acciones.pausar(CFG, f)
    assert ["schtasks", "/end", "/tn", "Subtitulos traduccion (Bazarr)"] in f.cmds
    assert "traducción de subtítulos" in cortado


def test_pausar_no_para_subs_si_no_corre(entorno):
    f = Falso("Ready")
    assert "traducción de subtítulos" not in cola_acciones.pausar(CFG, f)
    assert not any(c[:2] == ["schtasks", "/end"] for c in f.cmds)


def test_pausar_llama_al_gancho_de_lingarr(entorno, monkeypatch):
    vistos = []
    monkeypatch.setattr(cola_acciones, "cortar_lingarr", lambda cfg, ej: vistos.append(1) or True)
    assert "traducción de Lingarr" in cola_acciones.pausar(CFG, Falso())
    assert vistos


def test_pausar_sigue_si_un_paso_falla(entorno, monkeypatch):
    def mal(cfg, ej):
        raise OSError("boom")
    monkeypatch.setattr(cola_acciones, "cortar_lingarr", mal)
    f = Falso("Running")
    cortado = cola_acciones.pausar(CFG, f)
    assert "traducción de subtítulos" in cortado
    assert any(isinstance(e, list) and e[0]["paso"] == "pausar:traducción de Lingarr" for e in entorno)


def test_reanudar_relanza_whisper_y_busquedas(entorno, monkeypatch):
    orden = []
    monkeypatch.setattr(cola_acciones, "restaurar_lingarr", lambda cfg, ej: orden.append("lingarr"))
    f = Falso("Running")
    assert cola_acciones.reanudar(CFG, [], f) == []
    assert f.cmds[0] == ["schtasks", "/run", "/tn", "Whisper ASR (Bazarr)"]
    assert entorno == ["reset", 1]
    assert orden == ["lingarr"]


def test_reanudar_relanza_subs_siempre_que_no_corra(entorno):
    f = Falso("Ready")
    cola_acciones.reanudar(CFG, [], f)
    assert f.cmds[-1] == ["schtasks", "/run", "/tn", "Subtitulos traduccion (Bazarr)"]
    f = Falso("Running")
    cola_acciones.reanudar(CFG, [], f)
    assert ["schtasks", "/run", "/tn", "Subtitulos traduccion (Bazarr)"] not in f.cmds


def test_fallo_de_bazarr_no_impide_relanzar_whisper(entorno, monkeypatch):
    def mal():
        raise OSError("sin red")
    monkeypatch.setattr(bazarr, "lanzar_busquedas", mal)
    f = Falso()
    cola_acciones.reanudar(CFG, ["traducción de subtítulos"], f)
    assert ["schtasks", "/run", "/tn", "Whisper ASR (Bazarr)"] in f.cmds
    assert ["schtasks", "/run", "/tn", "Subtitulos traduccion (Bazarr)"] in f.cmds
    ev = [e for e in entorno if isinstance(e, list)]
    assert ev[0][0]["evento"] == "error" and ev[0][0]["paso"] == "busquedas"


def test_bazarr_sin_url_lanza_error_claro(monkeypatch):
    monkeypatch.setattr(bazarr, "_variable", lambda n: None)
    with pytest.raises(RuntimeError, match="BAZARR_URL"):
        bazarr.api("GET", "system/jobs")


def test_variable_lee_entorno_del_proceso(monkeypatch):
    monkeypatch.setenv("BAZARR_URL", "http://x")
    assert bazarr._variable("BAZARR_URL") == "http://x"


def test_historial_whisper_cuenta_desde_fecha(monkeypatch):
    from datetime import datetime
    filas = [{"provider": "whisperai", "parsed_timestamp": "11/24/26 07:00:00"},
             {"provider": "opensubtitles", "parsed_timestamp": "11/24/26 06:00:00"},
             {"provider": "whisperai", "parsed_timestamp": "11/23/26 07:00:00"}]
    monkeypatch.setattr(bazarr, "api", lambda m, r, p=None: {"data": filas if p["start"] == 0 else []})
    assert bazarr.historial_whisper(datetime(2026, 11, 24, 0, 0)) == {"hechos": 2}


def test_estado_de_tarea_se_consulta_con_get_scheduledtask(entorno):
    f = Falso("Running")
    cola_acciones.pausar(CFG, f)
    q = [c for c in f.cmds if c[0] == "powershell"][0]
    assert "Get-ScheduledTask" in q[-1] and "Subtitulos traduccion (Bazarr)" in q[-1] and ".State" in q[-1]


def test_taskkill_fallido_no_cuenta_como_cortado(entorno):
    f = Falso(falla=("taskkill",))
    assert "transcripción de Whisper" not in cola_acciones.pausar(CFG, f)
    assert any(isinstance(e, list) and e[0]["evento"] == "error" for e in entorno)


def test_schtasks_run_fallido_registra_error_y_sigue(entorno):
    f = Falso(falla=("schtasks", "/run"))
    fallos = cola_acciones.reanudar(CFG, ["traducción de subtítulos"], f, sleep=lambda s: None)
    errores = [e[0]["paso"] for e in entorno if isinstance(e, list)]
    assert errores == ["whisper", "subs"] and fallos == ["whisper", "subs"]
    assert entorno.count(1) == 1  # las búsquedas se lanzan igualmente
    assert "reset" not in entorno  # Whisper no escucha: no se reinician las pausas


def test_reanudar_espera_a_whisper_antes_de_las_busquedas(entorno, monkeypatch):
    orden = []
    estados = iter([set(), set(), {49}])
    monkeypatch.setattr(gpu_uso, "pids_cola", lambda puerto: next(estados))
    monkeypatch.setattr(bazarr, "lanzar_busquedas", lambda: orden.append("busquedas"))
    monkeypatch.setattr(bazarr, "reiniciar_pausas", lambda: orden.append("reset"))
    cola_acciones.reanudar(CFG, [], Falso(), sleep=lambda s: orden.append("sleep"))
    assert orden == ["sleep", "sleep", "reset", "busquedas"]


def test_whisper_que_no_arranca_registra_error_y_busca_igual(entorno, monkeypatch):
    monkeypatch.setattr(gpu_uso, "pids_cola", lambda puerto: set())
    t = [0.0]
    def sleep(s):
        t[0] += s
    fallos = cola_acciones.reanudar(CFG, [], Falso("Running"), sleep=sleep, reloj=lambda: t[0])
    assert t[0] == 150
    assert [e[0]["paso"] for e in entorno if isinstance(e, list)] == ["esperar_whisper"]
    assert fallos == ["esperar_whisper"]
    assert entorno.count(1) == 1 and "reset" not in entorno


def test_cortar_lingarr_lee_estado_del_relevo():
    from datetime import datetime, timedelta
    from asistente.estado import escribir_json
    ahora = datetime(2026, 11, 24, 12, 0, 0)
    escribir_json("relevo_ollama", {"remotas_abiertas": 1, "t": (ahora - timedelta(seconds=3)).isoformat()})
    assert cola_acciones.cortar_lingarr(CFG, Falso(), ahora=ahora) is True
    escribir_json("relevo_ollama", {"remotas_abiertas": 1, "t": (ahora - timedelta(seconds=30)).isoformat()})
    assert cola_acciones.cortar_lingarr(CFG, Falso(), ahora=ahora) is False
    escribir_json("relevo_ollama", {"remotas_abiertas": 0, "t": ahora.isoformat()})
    assert cola_acciones.cortar_lingarr(CFG, Falso(), ahora=ahora) is False


def test_cortar_lingarr_sin_estado_del_relevo():
    assert cola_acciones.cortar_lingarr(CFG, Falso()) is False


def test_reanudar_relanza_subs_si_se_corto_lingarr(entorno):
    f = Falso()
    cola_acciones.reanudar(CFG, ["traducción de Lingarr"], f, sleep=lambda s: None)
    assert f.cmds.count(["schtasks", "/run", "/tn", "Subtitulos traduccion (Bazarr)"]) == 1
    f = Falso()
    cola_acciones.reanudar(CFG, ["traducción de subtítulos", "traducción de Lingarr"], f, sleep=lambda s: None)
    assert f.cmds.count(["schtasks", "/run", "/tn", "Subtitulos traduccion (Bazarr)"]) == 1


def test_reiniciar_pausas_envia_formulario_a_providers(monkeypatch):
    vistos = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b""

    def urlopen(req, timeout=None):
        vistos.append(req)
        return Resp()
    monkeypatch.setattr(bazarr, "_variable", lambda n: {"BAZARR_URL": "http://b/api/", "BAZARR_API_KEY": "k"}[n])
    monkeypatch.setattr(bazarr.urllib.request, "urlopen", urlopen)
    bazarr.reiniciar_pausas()
    (req,) = vistos
    assert req.get_method() == "POST" and req.full_url == "http://b/api/providers"
    assert req.data == b"action=reset"
    assert req.get_header("Content-type") == "application/x-www-form-urlencoded"
    assert req.get_header("X-api-key") == "k"


def test_fallo_al_reiniciar_pausas_registra_error_y_busca(entorno, monkeypatch):
    def mal():
        raise OSError("sin red")
    monkeypatch.setattr(bazarr, "reiniciar_pausas", mal)
    fallos = cola_acciones.reanudar(CFG, [], Falso("Running"))
    assert fallos == ["pausas_bazarr"]
    assert [e[0]["paso"] for e in entorno if isinstance(e, list)] == ["pausas_bazarr"]
    assert entorno.count(1) == 1


def test_pausar_usa_la_foto_de_lingarr_si_se_da(entorno, monkeypatch):
    vistos = []
    monkeypatch.setattr(cola_acciones, "cortar_lingarr", lambda cfg, ej: vistos.append(1) or False)
    assert "traducción de Lingarr" in cola_acciones.pausar(CFG, Falso(), lingarr=True)
    assert "traducción de Lingarr" not in cola_acciones.pausar(CFG, Falso(), lingarr=False)
    assert vistos == []


def test_descargar_modelos_cola_solo_los_cargados(monkeypatch):
    monkeypatch.setattr(gpu_uso, "_modelos_ollama", lambda: ["gemma4:12b", "otro"])
    pedidos = []

    class Resp:
        def read(self):
            return b"{}"
    monkeypatch.setattr(cola_acciones.urllib.request, "urlopen",
                        lambda req, timeout=None: pedidos.append(req.data) or Resp())
    assert cola_acciones.descargar_modelos_cola(CFG) == ["gemma4:12b"]
    assert len(pedidos) == 1 and b"gemma4:12b" in pedidos[0]
    monkeypatch.setattr(gpu_uso, "_modelos_ollama", lambda: ["otro"])
    assert cola_acciones.descargar_modelos_cola(CFG) == []
