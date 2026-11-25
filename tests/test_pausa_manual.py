from datetime import datetime

from asistente import pausa_manual
from asistente.gpu_uso import Ocupante

T0 = datetime(2026, 11, 24, 12, 0)


def test_poner_y_quitar():
    assert not pausa_manual.activa()
    pausa_manual.poner(T0)
    assert pausa_manual.activa()
    assert pausa_manual.desde() == T0.isoformat()
    assert pausa_manual.firma() > 0
    pausa_manual.quitar()
    assert not pausa_manual.activa()
    assert pausa_manual.firma() == 0.0


def test_quitar_sin_marca_no_falla():
    pausa_manual.quitar()
    assert not pausa_manual.activa()


def test_ocupantes():
    assert pausa_manual.ocupantes() == []
    pausa_manual.poner(T0)
    assert pausa_manual.ocupantes() == [Ocupante("manual", "pausa manual")]
