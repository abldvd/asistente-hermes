import io
import json
from datetime import datetime, timedelta, timezone

import pytest

from asistente import chat_pendiente, hook_disponibilidad as hook
from asistente.cola import Disponibilidad as D, Respuesta
from asistente.estado import escribir_json, leer_json

MODELO_LOCAL_REAL = hook.modelo_local
AHORA = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
PREGUNTA_APAGADO = ("La cola del PC no está disponible (el PC está apagado). "
                    "¿Enciendo el PC, espero o respondo con OpenRouter?")


@pytest.fixture(autouse=True)
def entorno(monkeypatch):
    monkeypatch.setenv("COLA_URL", "https://cola.test:11434")
    monkeypatch.setenv("COLA_TOKEN", "tok-cola")
    monkeypatch.setenv("RELE_URL", "https://rele.test")
    monkeypatch.setenv("RELE_TOKEN", "tok-rele")
    monkeypatch.delenv("COLA_CA", raising=False)
    monkeypatch.setattr(hook, "modelo_local", lambda *a: "gemma4-64k")
    monkeypatch.setattr(hook.openrouter, "modelos_configurados", lambda: ["m1", "m2"])


def red(estado_cola=None, chat=None, al_chatear=None):
    """http falso de la red: cola (None = apagada), relé y chat. Guarda las llamadas."""
    llamadas = []

    def http(metodo, url, cabeceras, cuerpo, timeout_s, contexto):
        llamadas.append((metodo, url, cuerpo))
        if url.startswith("https://rele.test"):
            return Respuesta(202, {}, b"")
        if estado_cola is None:
            raise ConnectionRefusedError()
        if url.endswith("/api/chat"):
            if al_chatear:
                al_chatear()
            return Respuesta(200, {}, json.dumps({"message": {"content": chat}}).encode())
        return Respuesta(200, {}, json.dumps(estado_cola).encode())

    http.llamadas = llamadas
    http.posts_rele = lambda: [c for c in llamadas if c[0] == "POST" and "rele.test" in c[1]]
    http.chats = lambda: [c for c in llamadas if c[1].endswith("/api/chat")]
    return http


LIBRE = {"estado": "activa", "tarea": None, "en_espera": [], "libre_desde": None}
JUEGO = {"estado": "pausa_auto", "pausa_auto": {"tipo": "juego"}}


class Preguntas:
    """preguntar falso de OpenRouter."""

    def __init__(self, codigo=0, texto="respuesta de openrouter"):
        self.prompts, self.codigo, self.texto = [], codigo, texto

    def __call__(self, prompt, *a, **k):
        self.prompts.append(prompt)
        self.kwargs = k
        return self.codigo, self.texto


def entrada(mensaje, sesion="s1", **extra):
    return {"hook_event_name": "pre_llm_call", "tool_name": None, "tool_input": None, "session_id": sesion,
            "cwd": "/home/hermes", "profile": "default",
            "extra": {"task_id": "t1", "turn_id": "u1", "user_message": mensaje, "conversation_history": [],
                      "is_first_turn": True, "model": "gemma4-64k", "platform": "telegram",
                      "sender_id": "123456789", "kanban_task_id": None, **extra}}


def turno(mensaje, http, preguntar=None, sesion="s1", ahora=AHORA, **extra):
    return hook.turno(entrada(mensaje, sesion, **extra), http, ahora, preguntar or Preguntas())


def pendientes():
    return leer_json("chat_pendiente", None)


def sesion1():
    return {"s1": {"mensaje": "dime un chiste", "eleccion": "espera", "creado": AHORA.isoformat()}}


def test_libre_pasa():
    assert hook.decidir_chat("hola", D.LIBRE, None).accion == hook.PASA
    assert turno("hola", red(LIBRE)) is None
    assert pendientes() is None


def test_apagado_pregunta_tres_opciones():
    assert turno("¿qué hora es en Tokio?", red(None)) == PREGUNTA_APAGADO
    assert pendientes() == {"s1": {"mensaje": "¿qué hora es en Tokio?", "eleccion": None, "creado": AHORA.isoformat()}}


@pytest.mark.parametrize("estado, motivo", [(JUEGO, "hay un juego abierto"),
                                            ({**LIBRE, "tarea": {"id": 1}}, "la cola de IA está ocupada")])
def test_juego_sin_opcion_encender(estado, motivo):
    texto = turno("hola", red(estado))
    assert texto == f"La cola del PC no está disponible ({motivo}). ¿Espero o respondo con OpenRouter?"


def test_openrouter_solo_el_pendiente():
    preguntar = Preguntas()
    turno("dime un chiste", red(None))
    assert turno("openrouter", red(None), preguntar) == "respuesta de openrouter"
    assert preguntar.prompts == ["dime un chiste"]
    assert pendientes() is None
    assert turno("otra cosa", red(LIBRE), preguntar) is None
    assert preguntar.prompts == ["dime un chiste"]


def test_openrouter_fallido_conserva_el_pendiente():
    turno("dime un chiste", red(None))
    texto = turno("openrouter", red(None), Preguntas(21, "OpenRouter no respondió: x"))
    assert "OpenRouter no respondió" in texto
    assert pendientes()["s1"]["mensaje"] == "dime un chiste"


def test_correo_no_ofrece_openrouter():
    preguntar = Preguntas()
    texto = turno("resume mi correo de hoy", red(None))
    assert "OpenRouter" not in texto and "Enciendo el PC" in texto
    rechazo = turno("openrouter", red(None), preguntar)
    assert "correo" in rechazo and preguntar.prompts == []
    assert pendientes()["s1"]["mensaje"] == "resume mi correo de hoy"


def test_secreto_no_va_a_openrouter(monkeypatch):
    monkeypatch.setattr(hook, "contiene_secreto", lambda t: "clave123" in t)
    preguntar = Preguntas()
    turno("mi clave es clave123", red(None))
    assert "secreto" in turno("openrouter", red(None), preguntar)
    assert preguntar.prompts == []


def test_enciende_directo():
    http = red(None)
    assert turno("enciende el PC", http) == "Encendiendo el PC; te contesto cuando esté listo"
    assert len(http.posts_rele()) == 1
    assert leer_json("pc", {})["despertado_en"] == AHORA.isoformat()
    assert pendientes() is None


def test_enciende_tras_la_pregunta_deja_el_mensaje_en_espera():
    turno("dime un chiste", red(None))
    http = red(None)
    assert turno("enciende", http) == "Encendiendo el PC; te contesto cuando esté listo"
    assert len(http.posts_rele()) == 1
    assert pendientes() == sesion1()


def test_enciende_no_despierta_con_un_juego_abierto():
    http = red(JUEGO)
    turno("dime un chiste", http)
    assert "Enciendo" not in turno("enciende", http)
    assert http.posts_rele() == []


def test_espera_guarda_la_eleccion():
    turno("dime un chiste", red(None))
    assert "libre" in turno("espera", red(None))
    assert pendientes() == sesion1()


def test_mensaje_nuevo_sustituye_al_pendiente_sin_elegir():
    turno("primera", red(None))
    assert turno("segunda", red(None)) == PREGUNTA_APAGADO
    assert pendientes()["s1"]["mensaje"] == "segunda"


def test_con_la_cola_libre_el_pendiente_sin_elegir_se_descarta_y_el_de_espera_se_conserva():
    escribir_json("chat_pendiente", {"s1": {"mensaje": "a", "eleccion": None}})
    assert turno("hola", red(LIBRE)) is None
    assert pendientes() is None
    escribir_json("chat_pendiente", {"s1": {"mensaje": "a", "eleccion": "espera"}})
    assert turno("hola", red(LIBRE)) is None
    assert pendientes()["s1"]["mensaje"] == "a"


def test_subagente_y_cron_pasan():
    assert turno("hola", red(None), model="sonnet") is None
    assert turno("hola", red(None), platform="cron") is None
    assert pendientes() is None


def test_main_imprime_el_bloqueo(monkeypatch, capsys):
    monkeypatch.setattr(hook.cola, "_http", red(None))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(entrada("hola"))))
    assert hook.main() == 0
    assert json.loads(capsys.readouterr().out) == {"action": "block", "message": PREGUNTA_APAGADO}


def test_main_ante_un_error_deja_pasar_y_lo_registra(monkeypatch, capsys):
    def roto(*a, **k):
        raise RuntimeError("fallo inesperado")

    monkeypatch.setattr(hook, "turno", roto)
    monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
    assert hook.main() == 0
    salida = capsys.readouterr()
    assert salida.out == "" and "RuntimeError" in salida.err


def test_espera_responde_cuando_libre():
    escribir_json("chat_pendiente", sesion1())
    http = red(LIBRE, chat="Había una vez...")
    salida = chat_pendiente.ciclo(http, AHORA, lambda: "modelo-x")
    assert "Había una vez..." in salida
    peticion = json.loads(http.chats()[0][2])
    assert peticion["model"] == "modelo-x" and peticion["stream"] is False
    assert peticion["messages"] == [{"role": "user", "content": "dime un chiste"}]
    assert pendientes() is None


@pytest.mark.parametrize("pendiente, estado", [
    ({"s1": {"mensaje": "a", "eleccion": "espera", "creado": AHORA.isoformat()}}, JUEGO),
    ({"s1": {"mensaje": "a", "eleccion": None, "creado": AHORA.isoformat()}}, LIBRE),
    (None, LIBRE)])
def test_espera_sin_respuesta_si_no_toca(pendiente, estado):
    if pendiente:
        escribir_json("chat_pendiente", pendiente)
    http = red(estado, chat="x")
    assert chat_pendiente.ciclo(http, AHORA, lambda: "m") == ""
    assert http.chats() == []
    assert pendientes() == pendiente


def test_modelo_local_lee_ajustes(tmp_path):
    ajustes = tmp_path / "ajustes.txt"
    ajustes.write_text("# c\nmodel.provider custom\nmodel.default mi-modelo\n", encoding="utf-8")
    assert MODELO_LOCAL_REAL(ajustes) == "mi-modelo"


def test_sin_modelo_local_avisa_una_vez_y_conserva_el_pendiente(capsys):
    escribir_json("chat_pendiente", sesion1())

    def sin_modelo():
        raise ValueError("falta model.default")

    http = red(LIBRE, chat="x")
    assert "falta el modelo local" in chat_pendiente.ciclo(http, AHORA, sin_modelo)
    assert "falta model.default" in capsys.readouterr().err
    assert chat_pendiente.ciclo(http, AHORA, sin_modelo) == ""
    assert http.chats() == [] and pendientes() == sesion1()


def test_espera_caducada_se_descarta_con_aviso():
    escribir_json("chat_pendiente", sesion1())
    salida = chat_pendiente.ciclo(red(LIBRE, chat="x"), AHORA + timedelta(hours=25), lambda: "m")
    assert "más de 24 h" in salida and "dime un chiste" in salida
    assert pendientes() is None


def test_cron_responde_solo_las_esperas_y_conserva_las_demas():
    escribir_json("chat_pendiente", {**sesion1(), "s2": {"mensaje": "b", "eleccion": None, "creado": AHORA.isoformat()}})
    chat_pendiente.ciclo(red(LIBRE, chat="r"), AHORA, lambda: "m")
    assert list(pendientes()) == ["s2"]


def test_el_pendiente_en_espera_no_se_pierde_con_otro_mensaje():
    turno("dime un chiste", red(None))
    turno("espera", red(None))
    texto = turno("¿y en Madrid?", red(None))
    assert "Ya tengo una pregunta esperando" in texto and "dime un chiste" in texto
    assert pendientes() == sesion1()
    assert "Ya tengo una pregunta esperando" in turno("¿y en Madrid?", red(None), Preguntas())
    assert pendientes() == sesion1()


def test_un_pendiente_de_otra_sesion_no_se_toca():
    turno("dime un chiste", red(None), sesion="s1")
    preguntar = Preguntas()
    assert turno("openrouter", red(None), preguntar, sesion="s2") == PREGUNTA_APAGADO
    assert preguntar.prompts == []
    assert pendientes()["s1"] == {"mensaje": "dime un chiste", "eleccion": None, "creado": AHORA.isoformat()}
    assert pendientes()["s2"]["mensaje"] == "openrouter"


@pytest.mark.parametrize("mensaje", ["esperaba otra cosa", "Esperanza viene hoy", "espera, ¿y en Madrid?",
                                     "enciende la luz", "openrouter es caro, ¿no?"])
def test_no_son_elecciones(mensaje):
    turno("dime un chiste", red(None))
    assert turno(mensaje, red(None)) == PREGUNTA_APAGADO
    assert pendientes()["s1"]["mensaje"] == mensaje


@pytest.mark.parametrize("mensaje", ["Espera", "¡Espero!", "esperar", "enciéndelo", "Enciende el PC", "openrouter"])
def test_si_son_elecciones(mensaje):
    turno("dime un chiste", red(None))
    assert turno(mensaje, red(None), Preguntas()) != PREGUNTA_APAGADO
    assert "mensaje" not in (pendientes() or {}) and (pendientes() or {}).get("s1", {}).get("mensaje") != mensaje


def test_openrouter_cabe_en_el_timeout_del_hook():
    preguntar = Preguntas()
    turno("dime un chiste", red(None))
    turno("openrouter", red(None), preguntar)
    assert preguntar.kwargs == {"modelos": ["m1"], "timeout_s": hook.OPENROUTER_TIMEOUT_S}
    assert 10 + 2 * hook.OPENROUTER_TIMEOUT_S + 20 < hook.HOOK_TIMEOUT_S


def test_pendiente_en_espera_caducado_se_descarta_con_aviso_y_se_pregunta_de_nuevo():
    escribir_json("chat_pendiente", sesion1())
    texto = turno("hola", red(None), ahora=AHORA + timedelta(hours=25))
    assert "más de 24 h" in texto and texto.endswith(PREGUNTA_APAGADO)
    assert pendientes()["s1"]["mensaje"] == "hola"


def test_juego_con_mensaje_privado_no_pregunta_con_una_opcion():
    texto = turno("resume mi correo", red(JUEGO))
    assert "?" not in texto and "esté libre" in texto
    assert pendientes()["s1"]["eleccion"] == "espera"


def test_enciende_con_la_cola_ya_viva_no_dice_que_ha_fallado(monkeypatch):
    monkeypatch.setattr(hook.pc, "asegurar_encendido", lambda *a, **k: ("LISTO", {}))
    turno("dime un chiste", red(None))
    texto = turno("enciende", red(None))
    assert "No he podido" not in texto and "ya responde" in texto
    assert pendientes()["s1"]["eleccion"] == "espera"


@pytest.mark.parametrize("mensaje", ["revisa el mail", "mis mensajes", "mira el inbox", "la bandeja de entrada"])
def test_palabras_privadas_adicionales(mensaje):
    assert "OpenRouter" not in turno(mensaje, red(None))


def test_el_cron_no_pisa_un_pendiente_escrito_durante_la_peticion():
    escribir_json("chat_pendiente", sesion1())

    def el_hook_guarda_otro():
        turno("otra pregunta", red(None), sesion="s2")

    chat_pendiente.ciclo(red(LIBRE, chat="r", al_chatear=el_hook_guarda_otro), AHORA, lambda: "m")
    assert list(pendientes()) == ["s2"] and pendientes()["s2"]["mensaje"] == "otra pregunta"


def test_en_espera_enciende_despierta_y_sigue_en_espera():
    escribir_json("chat_pendiente", sesion1())
    http = red(None)
    assert turno("enciende el PC", http) == "Encendiendo el PC; te contesto cuando esté listo"
    assert len(http.posts_rele()) == 1 and pendientes() == sesion1()
    assert turno("enciende", red(None)) == "Encendiendo el PC; te contesto cuando esté listo"


def test_en_espera_openrouter_responde_el_pendiente():
    escribir_json("chat_pendiente", sesion1())
    preguntar = Preguntas()
    assert turno("openrouter", red(None), preguntar) == "respuesta de openrouter"
    assert preguntar.prompts == ["dime un chiste"] and pendientes() is None


def test_en_espera_openrouter_rechaza_lo_privado():
    escribir_json("chat_pendiente", {"s1": {"mensaje": "resume mi correo", "eleccion": "espera",
                                            "creado": AHORA.isoformat()}})
    preguntar = Preguntas()
    assert "correo" in turno("openrouter", red(None), preguntar) and preguntar.prompts == []
    assert pendientes()["s1"]["mensaje"] == "resume mi correo"


@pytest.mark.parametrize("palabra", ["cancela", "Cancelar"])
def test_en_espera_cancelar_borra_el_pendiente(palabra):
    escribir_json("chat_pendiente", sesion1())
    assert "Descarté" in turno(palabra, red(None)) and pendientes() is None


def test_el_aviso_de_espera_menciona_las_opciones():
    escribir_json("chat_pendiente", sesion1())
    texto = turno("hola", red(None))
    assert "enciende el PC" in texto and "openrouter" in texto and "cancelar" in texto
    assert "enciende" not in turno("hola", red(JUEGO))


@pytest.mark.parametrize("modelo, pasa", [("gemma4-64k", False), ("custom:gemma4-64k", False),
                                          ("custom/gemma4-64k", False), ("sonnet", True)])
def test_modelo_con_prefijo_custom_es_el_local(modelo, pasa, capsys):
    assert (turno("hola", red(None), model=modelo) is None) is pasa
    assert ("no es el local" in capsys.readouterr().err) is (modelo == "sonnet")
