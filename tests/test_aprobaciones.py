import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from asistente.aprobaciones.registro import Registro, SolicitudNoDisponible


OBJETIVO = {
    "accion": {"verbo": "reiniciar", "namespace": "media", "tipo": "deployment", "nombre": "prueba"},
    "identidad": {"uid": "uid-prueba"},
}


def test_dos_aprobaciones_solo_entregan_una_orden(tmp_path):
    ruta = tmp_path / "solicitudes.sqlite3"
    registro = Registro(ruta)
    solicitud = registro.crear("hermes", OBJETIVO, ahora=100, caduca=200)

    def intentar(aprobador):
        try:
            return Registro(ruta).aprobar(solicitud.id, aprobador, OBJETIVO, reloj=lambda: 110)
        except SolicitudNoDisponible:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        reclamadas = [r for r in pool.map(intentar, ("a", "b")) if r]
    assert len(reclamadas) == 1
    assert reclamadas[0].estado == "ejecutando"
    assert registro.obtener(solicitud.id).aprobador in {"a", "b"}


@pytest.mark.parametrize("ahora,objetivo", [
    (200, OBJETIVO),
    (110, {**OBJETIVO, "identidad": {"uid": "uid-reemplazo"}}),
    (110, {**OBJETIVO, "accion": {**OBJETIVO["accion"], "verbo": "borrar-pod"}}),
])
def test_aprobacion_no_entrega_una_orden_distinta_o_caducada(tmp_path, ahora, objetivo):
    registro = Registro(tmp_path / "solicitudes.sqlite3")
    solicitud = registro.crear("hermes", OBJETIVO, ahora=100, caduca=200)

    with pytest.raises(SolicitudNoDisponible):
        registro.aprobar(solicitud.id, "aprobador", objetivo, reloj=lambda: ahora)

    assert registro.obtener(solicitud.id).estado == "pendiente"


def test_reinicio_del_ejecutor_marca_inciertas_sin_reintentar(tmp_path):
    ruta = tmp_path / "solicitudes.sqlite3"
    registro = Registro(ruta)
    solicitud = registro.crear("hermes", OBJETIVO, ahora=100, caduca=200)
    registro.aprobar(solicitud.id, "aprobador", OBJETIVO, reloj=lambda: 110)

    nuevo = Registro(ruta)
    assert nuevo.recuperar_interrumpidas() == 1
    assert nuevo.obtener(solicitud.id).estado == "incierta"
    with pytest.raises(SolicitudNoDisponible):
        nuevo.aprobar(solicitud.id, "aprobador", OBJETIVO, reloj=lambda: 120)


def test_evalua_caducidad_despues_de_esperar_el_bloqueo(tmp_path):
    ruta = tmp_path / "solicitudes.sqlite3"
    registro = Registro(ruta)
    solicitud = registro.crear("hermes", OBJETIVO, ahora=100, caduca=200)
    intento = Event()
    tiempo = 199

    def aprobar():
        intento.set()
        return registro.aprobar(solicitud.id, "aprobador", OBJETIVO, reloj=lambda: tiempo)

    with ThreadPoolExecutor(max_workers=1) as pool, sqlite3.connect(ruta) as escritor:
        escritor.execute("BEGIN IMMEDIATE")
        futuro = pool.submit(aprobar)
        assert intento.wait(timeout=2)
        tiempo = 200
        escritor.commit()
        with pytest.raises(SolicitudNoDisponible):
            futuro.result(timeout=2)


def test_se_guarda_el_resultado_una_sola_vez(tmp_path):
    registro = Registro(tmp_path / "solicitudes.sqlite3")
    solicitud = registro.crear("hermes", OBJETIVO, ahora=100, caduca=200)
    registro.aprobar(solicitud.id, "aprobador", OBJETIVO, reloj=lambda: 110)
    registro.finalizar(solicitud.id, "ejecutada")

    with pytest.raises(SolicitudNoDisponible):
        registro.finalizar(solicitud.id, "fallida")
    resultado = registro.obtener(solicitud.id)
    assert resultado.estado == "ejecutada"
    assert resultado.solicitante == "hermes"
    assert resultado.aprobador == "aprobador"
    assert resultado.objetivo == OBJETIVO


@pytest.fixture
def operaciones():
    return OperacionesPrueba()


class OperacionesPrueba:
    def __init__(self):
        self.uid = "original"
        self.revision = "a" * 40
        self.ejecutadas = []
        self.error = None

    def resolver(self, accion):
        identidad = {"uid": self.uid}
        if accion.app:
            identidad.update(revisiones=[self.revision], destino={"namespace": accion.app},
                             huella="b" * 64, fuentes=["repo de prueba"])
        return identidad

    def ejecutar(self, accion, identidad):
        assert identidad == self.resolver(accion)
        self.ejecutadas.append((accion, identidad))
        if self.error:
            raise self.error


def _servicio(tmp_path, operaciones):
    from asistente.aprobaciones.servicio import Servicio

    return Servicio(Registro(tmp_path / "solicitudes.sqlite3"), operaciones,
                    permitidos={"media"}, reloj=lambda: 100)


@pytest.mark.parametrize("peticion", [
    {"verbo": "reiniciar", "namespace": "kube-system", "tipo": "deployment", "nombre": "coredns"},
    {"verbo": "sincronizar", "app": "argocd"},
    {"verbo": "borrar-pod", "namespace": "media", "tipo": "secret", "nombre": "prueba"},
    {"verbo": "reiniciar", "namespace": "media", "tipo": "deployment", "nombre": "x; comando"},
    {"verbo": "sincronizar", "app": "media", "uid": "proporcionado-por-cliente"},
])
def test_solo_admite_operaciones_estructuradas_en_apps_autorizadas(tmp_path, operaciones, peticion):
    from asistente.aprobaciones.servicio import AccionNoPermitida

    with pytest.raises(AccionNoPermitida):
        _servicio(tmp_path, operaciones).solicitar("hermes", peticion)

    assert not operaciones.ejecutadas


def test_rechaza_revision_distinta_y_vincula_revision_aprobada(tmp_path, operaciones):
    servicio = _servicio(tmp_path, operaciones)
    solicitud = servicio.solicitar("hermes", {"verbo": "sincronizar", "app": "media"})
    assert solicitud.objetivo["identidad"]["revisiones"] == ["a" * 40]
    operaciones.revision = "c" * 40

    with pytest.raises(SolicitudNoDisponible):
        servicio.aprobar(solicitud.id, "aprobador")

    assert not operaciones.ejecutadas


def test_ejecucion_incierta_no_se_repite(tmp_path, operaciones):
    servicio = _servicio(tmp_path, operaciones)
    solicitud = servicio.solicitar("hermes", {"verbo": "sincronizar", "app": "media"})
    operaciones.error = TimeoutError()

    assert servicio.aprobar(solicitud.id, "aprobador").estado == "incierta"
    with pytest.raises(SolicitudNoDisponible):
        servicio.aprobar(solicitud.id, "aprobador")
    otra = servicio.solicitar("hermes", {"verbo": "sincronizar", "app": "media"})
    with pytest.raises(SolicitudNoDisponible):
        servicio.aprobar(otra.id, "aprobador")
    assert len(operaciones.ejecutadas) == 1
