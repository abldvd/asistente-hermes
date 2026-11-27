from asistente import gpu_uso
from asistente.gpu_uso import Ocupante

CFG = {"juegos": ["Cyberpunk2077.exe"], "umbral_gpu": 70,
       "cola_gpu": {"vram_umbral_mb": 2048, "modelos_cola": ["gemma4:12b"],
                    "proyectos": ["llama-server.exe"],
                    "ignorar_vram": ["dwm.exe", "explorer.exe", "ollama.exe"]}}


def occ(procesos, gpu_3d=0, vram=None, modelos=None, excluidos=None):
    return gpu_uso.ocupantes(procesos, gpu_3d, vram or {}, modelos or [], CFG, excluidos or set())


def test_vram_csv_suma_luids_por_pid():
    gib = 1024 ** 3
    csv_ = ('"(PDH-CSV 4.0)","\\\\H\\GPU Process Memory(pid_10448_luid_0x0_0xA_phys_0)\\Dedicated Usage",'
            '"\\\\H\\GPU Process Memory(pid_10448_luid_0x0_0xB_phys_0)\\Dedicated Usage",'
            '"\\\\H\\GPU Process Memory(pid_10248_luid_0x0_0xA_phys_0)\\Dedicated Usage"\n'
            f'"11/24/2026 12:00:00.000","{gib}","{gib // 2}","{2 * 1024 ** 2}"\n')
    assert gpu_uso.vram_por_pid_de_csv(csv_) == {10448: 1536, 10248: 2}


def test_vram_csv_invalido():
    assert gpu_uso.vram_por_pid_de_csv("") == {}


def test_juego_por_nombre():
    assert occ({1: "Cyberpunk2077.exe"}) == [Ocupante("juego", "Cyberpunk2077.exe")]


def test_whisper_no_cuenta_como_juego_ni_proyecto():
    assert occ({50: "python.exe"}, gpu_3d=5, vram={50: 3000}, excluidos={50}) == []


def test_llama_server_es_proyecto():
    assert Ocupante("proyecto", "llama-server.exe") in occ({60: "llama-server.exe"}, vram={60: 11000})


def test_runner_de_ollama_no_es_proyecto():
    procesos = {5360: "ollama.exe", 3452: "llama-server.exe"}
    assert occ(procesos, vram={3452: 9000}) != []  # sin padres se ve como independiente
    r = gpu_uso.ocupantes(procesos, 0, {3452: 9000}, [], CFG, set(), padres={3452: 5360})
    assert r == []


def test_runner_sin_padre_conocido_con_modelo_cargado_no_es_proyecto():
    # la consulta del padre fallo (PC cargado) pero Ollama tiene un modelo en memoria: es su runner
    procesos = {5360: "ollama.exe", 3452: "llama-server.exe"}
    r = gpu_uso.ocupantes(procesos, 0, {3452: 9000}, ["gemma4:12b"], CFG, set(), padres={})
    assert r == []


def test_llama_server_de_otro_padre_con_modelo_cargado_es_proyecto():
    procesos = {5360: "ollama.exe", 10: "explorer.exe", 60: "llama-server.exe"}
    r = gpu_uso.ocupantes(procesos, 0, {60: 9000}, ["gemma4:12b"], CFG, set(), padres={60: 10})
    assert r == [Ocupante("proyecto", "llama-server.exe")]


def test_padres_de_salida():
    assert gpu_uso.padres_de_salida("3452 5360\r\n 60 10 \n\nbasura\n") == {3452: 5360, 60: 10}


def test_llama_server_independiente_con_padres_es_proyecto():
    r = gpu_uso.ocupantes({10: "explorer.exe", 60: "llama-server.exe"}, 0, {60: 9000}, [], CFG, set(),
                          padres={60: 10})
    assert r == [Ocupante("proyecto", "llama-server.exe")]


def test_escritorio_con_vram_no_pausa():
    assert occ({7: "dwm.exe"}, vram={7: 2500}) == []


def test_proceso_desconocido_con_mucha_vram_es_proyecto():
    assert occ({8: "VoiceStudio.exe"}, vram={8: 4000}) == [Ocupante("proyecto", "VoiceStudio.exe")]


def test_modelo_de_la_cola_no_cuenta():
    assert occ({}, modelos=["gemma4:12b"]) == []


def test_otro_modelo_ollama_cuenta():
    assert occ({}, modelos=["gemma4-64k"]) == [Ocupante("ollama", "gemma4-64k")]


def test_gpu_3d_alta_es_juego():
    assert occ({}, gpu_3d=85) == [Ocupante("juego", "uso de GPU 85 %")]


def test_pids_cola_lee_netstat():
    net = ("  TCP    0.0.0.0:9000     0.0.0.0:0     LISTENING     100\n"
           "  TCP    0.0.0.0:9001     0.0.0.0:0     LISTENING     101\n")
    r = gpu_uso.pids_cola(9000, netstat=lambda: net, padre_de=lambda pid: 99,
                          nombres=lambda: {99: "whisper-asr-webservice.exe", 100: "python.exe"})
    assert r == {100, 99}


def test_pids_cola_netstat_en_espanol():
    net = ("  TCP    0.0.0.0:9000     0.0.0.0:0     ESCUCHANDO     100\n"
           "  TCP    127.0.0.1:9000   127.0.0.1:50000   ESTABLISHED   200\n"
           "  TCP    [::]:9000        [::]:0        ESCUCHANDO     100\n")
    r = gpu_uso.pids_cola(9000, netstat=lambda: net, padre_de=lambda pid: None, nombres=lambda: {})
    assert r == {100}


def test_pids_cola_padre_ajeno_y_sin_whisper():
    net = "  TCP    0.0.0.0:9000     0.0.0.0:0     LISTENING     100\n"
    r = gpu_uso.pids_cola(9000, netstat=lambda: net, padre_de=lambda pid: 5,
                          nombres=lambda: {5: "explorer.exe"})
    assert r == {100}
    assert gpu_uso.pids_cola(9000, netstat=lambda: "", padre_de=lambda p: None, nombres=lambda: {}) == set()



def test_ocupantes_incluye_peticion_local_en_espera():
    r = gpu_uso.ocupantes({}, 0, {}, [], CFG, set(), esperando=["gemma4-64k", "gemma4-64k", "?"])
    assert r == [Ocupante("ollama", "petición local en espera (gemma4-64k)"),
                 Ocupante("ollama", "petición local en espera (?)")]


def test_ocupantes_sin_esperando_igual_que_antes():
    assert gpu_uso.ocupantes({}, 0, {}, [], CFG, set(), esperando=[]) == []


def test_esperando_del_relevo_lee_estado_reciente():
    from datetime import datetime, timedelta
    from asistente.estado import escribir_json
    ahora = datetime(2026, 11, 24, 12, 0, 0)
    assert gpu_uso.esperando_del_relevo(ahora) == []
    escribir_json("relevo_ollama", {"remotas_abiertas": 0, "locales_esperando": ["gemma4-64k"],
                                    "t": (ahora - timedelta(seconds=3)).isoformat()})
    assert gpu_uso.esperando_del_relevo(ahora) == ["gemma4-64k"]
    escribir_json("relevo_ollama", {"remotas_abiertas": 0, "locales_esperando": ["gemma4-64k"],
                                    "t": (ahora - timedelta(seconds=30)).isoformat()})
    assert gpu_uso.esperando_del_relevo(ahora) == []
    escribir_json("relevo_ollama", {"remotas_abiertas": 1, "t": ahora.isoformat()})  # formato antiguo
    assert gpu_uso.esperando_del_relevo(ahora) == []
