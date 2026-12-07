import io
import json
from datetime import datetime, timezone

import pytest

from asistente import chat_pendiente, hook_disponibilidad as hook
from asistente.cola import Disponibilidad as D, Respuesta
from asistente.estado import escribir_json, leer_json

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


def red(estado_cola=None, chat=None):
    """http falso de la red: cola (None = apagada), relé y chat. Guarda las llamadas."""
    llamadas = []

    def http(metodo, url, cabeceras, cuerpo, timeout_s, contexto):
        llamadas.append((metodo, url, cuerpo))
        if url.startswith("https://rele.test"):
            return Respuesta(202, {}, b"")
        if estado_cola is None:
            raise ConnectionRefusedError()
        if url.endswith("/api/chat"):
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
        return self.codigo, self.texto


def turno(mensaje, http, preguntar=None, **extra):
    entrada = {"hook_event_name": "pre_llm_call", "extra": {"user_message": mensaje, **extra}}
    return hook.turno(entrada, http, AHORA, preguntar or Preguntas())


def test_libre_pasa():
    assert hook.decidir_chat("hola", D.LIBRE, None).accion == hook.PASA
    assert turno("hola", red(LIBRE)) is None
    assert leer_json("chat_pendiente", None) is None


def test_apagado_pregunta_tres_opciones():
    assert turno("¿qué hora es en Tokio?", red(None)) == PREGUNTA_APAGADO
    assert leer_json("chat_pendiente", None) == {"mensaje": "¿qué hora es en Tokio?", "eleccion": None}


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
    assert leer_json("chat_pendiente", None) is None
    # la siguiente pregunta vuelve a ser local: con la cola libre pasa y no toca OpenRouter
    assert turno("otra cosa", red(LIBRE), preguntar) is None
    assert preguntar.prompts == ["dime un chiste"]


def test_openrouter_fallido_conserva_el_pendiente():
    turno("dime un chiste", red(None))
    texto = turno("openrouter", red(None), Preguntas(21, "OpenRouter no respondió: x"))
    assert "OpenRouter no respondió" in texto
    assert leer_json("chat_pendiente", None)["mensaje"] == "dime un chiste"


def test_correo_no_ofrece_openrouter():
    preguntar = Preguntas()
    texto = turno("resume mi correo de hoy", red(None))
    assert "OpenRouter" not in texto and "Enciendo el PC" in texto
    rechazo = turno("openrouter", red(None), preguntar)
    assert "correo" in rechazo and preguntar.prompts == []
    assert leer_json("chat_pendiente", None)["mensaje"] == "resume mi correo de hoy"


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
    assert leer_json("chat_pendiente", None) is None


def test_enciende_tras_la_pregunta_deja_el_mensaje_en_espera():
    turno("dime un chiste", red(None))
    http = red(None)
    assert turno("enciende", http) == "Encendiendo el PC; te contesto cuando esté listo"
    assert len(http.posts_rele()) == 1
    assert leer_json("chat_pendiente", None) == {"mensaje": "dime un chiste", "eleccion": "espera"}


def test_enciende_no_despierta_con_un_juego_abierto():
    http = red(JUEGO)
    turno("dime un chiste", http)
    assert "Enciendo" not in turno("enciende", http)
    assert http.posts_rele() == []


def test_espera_guarda_la_eleccion():
    turno("dime un chiste", red(None))
    assert "libre" in turno("espera", red(None))
    assert leer_json("chat_pendiente", None) == {"mensaje": "dime un chiste", "eleccion": "espera"}


def test_mensaje_nuevo_sustituye_al_pendiente_sin_elegir():
    turno("primera", red(None))
    assert turno("segunda", red(None)) == PREGUNTA_APAGADO
    assert leer_json("chat_pendiente", None)["mensaje"] == "segunda"


def test_con_la_cola_libre_el_pendiente_sin_elegir_se_descarta_y_el_de_espera_se_conserva():
    escribir_json("chat_pendiente", {"mensaje": "a", "eleccion": None})
    assert turno("hola", red(LIBRE)) is None
    assert leer_json("chat_pendiente", None) is None
    escribir_json("chat_pendiente", {"mensaje": "a", "eleccion": "espera"})
    assert turno("hola", red(LIBRE)) is None
    assert leer_json("chat_pendiente", None)["mensaje"] == "a"


def test_subagente_pasa():
    assert turno("hola", red(None), parent_session_id="abc") is None


def test_main_imprime_el_bloqueo(monkeypatch, capsys):
    monkeypatch.setattr(hook.cola, "_http", red(None))
    entrada = {"extra": {"user_message": "hola"}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(entrada)))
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
    escribir_json("chat_pendiente", {"mensaje": "dime un chiste", "eleccion": "espera"})
    http = red(LIBRE, chat="Había una vez...")
    salida = chat_pendiente.ciclo(http)
    assert "Había una vez..." in salida
    peticion = json.loads(http.chats()[0][2])
    assert peticion["model"] == "gemma4-64k" and peticion["stream"] is False
    assert peticion["messages"] == [{"role": "user", "content": "dime un chiste"}]
    assert leer_json("chat_pendiente", None) is None


@pytest.mark.parametrize("pendiente, estado", [
    ({"mensaje": "a", "eleccion": "espera"}, JUEGO),
    ({"mensaje": "a", "eleccion": None}, LIBRE),
    (None, LIBRE)])
def test_espera_sin_respuesta_si_no_toca(pendiente, estado):
    if pendiente:
        escribir_json("chat_pendiente", pendiente)
    http = red(estado, chat="x")
    assert chat_pendiente.ciclo(http) == ""
    assert http.chats() == []
    assert leer_json("chat_pendiente", None) == pendiente
