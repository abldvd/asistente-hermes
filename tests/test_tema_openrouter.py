import pytest

from asistente.tema_openrouter import DestinoPublico


def actualizacion(tipo, *, chat=7, tema=42, autor=7, clase="private", **campos):
    mensaje = {"chat": {"id": chat, "type": clase}, "message_thread_id": tema, **campos}
    if tipo == "callback_query":
        return {tipo: {"from": {"id": autor}, "message": mensaje, "data": "publico:confirmar:x"}}
    return {tipo: {**mensaje, "from": {"id": autor}}}


@pytest.mark.parametrize(("tipo", "campos"), [
    ("message", {"text": "¿Cuánto es 19 × 27?"}),
    ("message", {"text": "/reset"}),
    ("message", {"document": {"file_id": "sintetico"}}),
    ("edited_message", {"text": "Texto editado"}),
    ("callback_query", {}),
])
def test_el_tema_publico_reserva_todas_las_actualizaciones(tipo, campos):
    destino = DestinoPublico(chat=7, tema=42, usuario=7)
    assert destino.reserva(actualizacion(tipo, **campos))
    assert destino.autoriza(actualizacion(tipo, **campos))


@pytest.mark.parametrize("campos", [{"chat": 8}, {"tema": 43}, {"tema": None}, {"clase": "supergroup"}])
def test_otros_destinos_continuan_por_el_gateway(campos):
    assert not DestinoPublico(chat=7, tema=42, usuario=7).reserva(actualizacion("message", **campos))


def test_un_callback_de_otro_usuario_se_consume_sin_autorizarlo():
    destino = DestinoPublico(chat=7, tema=42, usuario=7)
    update = actualizacion("callback_query", autor=8)
    assert destino.reserva(update)
    assert not destino.autoriza(update)
