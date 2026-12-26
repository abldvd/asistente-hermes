import json
from datetime import datetime

import pytest

from asistente import ciclo_cerebro, compuerta
from asistente.cola import Disponibilidad as D_

AHORA = datetime(2026, 12, 27, 4, 20)


class Cluster:
    """kubectl de mentira: el namespace second-brain con sus Jobs, sus pods y sus logs."""

    def __init__(self):
        self.jobs = {}
        self.pods = {}
        self.logs = {}
        self.llamadas = []
        self.error = None
        self.sin_respuesta_al_crear = False

    def __call__(self, args):
        self.llamadas.append(args)
        assert args[:3] == ["kubectl", "-n", "second-brain"]
        orden = args[3:]
        if self.error:
            return 1, self.error
        if orden[:2] == ["create", "job"]:
            assert orden[2] == "--from=cronjob/cerebro"
            nombre = orden[3]
            assert nombre not in self.jobs, "AlreadyExists"
            self.jobs[nombre] = job(nombre)
            if self.sin_respuesta_al_crear:
                return 1, "TimeoutExpired"
            return 0, f"job.batch/{nombre} created"
        if orden[:2] == ["get", "jobs"]:
            return 0, json.dumps({"items": list(self.jobs.values())})
        if orden[:2] == ["get", "pods"]:
            nombre = orden[orden.index("-l") + 1].removeprefix("job-name=")
            return 0, json.dumps({"items": self.pods.get(nombre, [])})
        if orden[0] == "logs":
            assert orden[2:] == ["-c", "cerebro"]
            return 0, self.logs[orden[1]]
        raise AssertionError(args)

    def creados(self):
        return [a[-1] for a in self.llamadas if a[3:5] == ["create", "job"]]

    def terminar(self, nombre, codigo, log):
        tipo = "Complete" if codigo == 0 else "Failed"
        self.jobs[nombre]["status"] = {"conditions": [{"type": tipo, "status": "True"}]}
        self.pods[nombre] = [{"metadata": {"name": f"{nombre}-abcde"}, "status": {"containerStatuses": [
            {"name": "cerebro", "state": {"terminated": {"exitCode": codigo}}}]}}]
        self.logs[f"{nombre}-abcde"] = log


def job(nombre, cronjob="cerebro", condiciones=()):
    return {"metadata": {"name": nombre, "ownerReferences": [{"kind": "CronJob", "name": cronjob}]},
            "status": {"conditions": [{"type": t, "status": "True"} for t in condiciones]}}


def log(ausentes=(), ingeridas=3, pendientes=0, fallidos=0, portadas=0, diferida=None):
    lineas = ["recolectar: 1 nuevos, 0 cambiados, 9 sin cambios, 0 retirados, 0 bloqueados"]
    lineas += [f"  fuente ausente: {a}" for a in ausentes]
    lineas += [f"portadas: {portadas} fallidas",
               f"ingest: fuentes ingeridas: {ingeridas}, páginas escritas: {ingeridas}, "
               f"cambios pendientes: {pendientes}; cola restante: 7, fallidos: {fallidos}, cortados: 0"]
    if diferida:
        lineas.append(f"fase generativa diferida: {diferida}")
    return "\n".join([*lineas, "lint: 0 hallazgos"])


MEMORIA = "estación pc (claude): no hay ninguna memoria en /datos/memorias"
GUIA = "bld-cluster: no hay ningún documento en /datos/firstmate/guias-k3s"


@pytest.fixture
def cluster():
    return Cluster()


@pytest.fixture(autouse=True)
def cola_libre(monkeypatch):
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.LIBRE)


def lanzado(cluster, ahora=AHORA):
    assert ciclo_cerebro.paso(ahora, cluster) == ""
    return cluster.creados()[-1]


def terminado(cluster, codigo, texto, ahora=AHORA):
    cluster.terminar(lanzado(cluster, ahora), codigo, texto)
    return ciclo_cerebro.paso(ahora.replace(hour=5), cluster)


def test_crea_un_job_al_dia_desde_el_cronjob(cluster):
    assert lanzado(cluster) == "cerebro-hermes-20261227"
    cluster.terminar("cerebro-hermes-20261227", 0, log())
    assert ciclo_cerebro.paso(AHORA.replace(minute=25), cluster) == ""
    assert ciclo_cerebro.paso(AHORA.replace(hour=12), cluster) == ""
    assert len(cluster.creados()) == 1
    lanzado(cluster, AHORA.replace(day=28))
    assert len(cluster.creados()) == 2


def test_antes_de_las_4_15_no_lanza(cluster):
    assert ciclo_cerebro.paso(AHORA.replace(minute=10), cluster) == ""
    assert cluster.llamadas == []


def test_con_el_pc_apagado_lo_despierta_y_lanza_cuando_la_cola_responde(cluster, monkeypatch):
    despertados = []
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.APAGADO)
    monkeypatch.setattr(compuerta.pc, "asegurar_encendido",
                        lambda *a, **k: (despertados.append(True), ("DESPERTANDO", {}))[1])
    assert ciclo_cerebro.paso(AHORA, cluster) == ""
    assert despertados == [True] and cluster.creados() == []
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.LIBRE)
    lanzado(cluster, AHORA.replace(minute=25))


def test_avisa_si_el_pc_no_enciende(cluster, monkeypatch):
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.APAGADO)
    monkeypatch.setattr(compuerta.pc, "asegurar_encendido", lambda *a, **k: ("NO_RESPONDE", {}))
    assert ciclo_cerebro.paso(AHORA, cluster) == compuerta.pc.AVISO_NO_ENCIENDE
    assert cluster.creados() == []


def test_no_lanza_con_otro_ciclo_en_marcha_y_lanza_al_terminar(cluster):
    cluster.jobs["ciclo-manual"] = job("ciclo-manual")
    cluster.jobs["ediciones-1"] = job("ediciones-1", cronjob="cerebro-ediciones")
    assert ciclo_cerebro.paso(AHORA, cluster) == ""
    assert cluster.creados() == []
    cluster.jobs["ciclo-manual"] = job("ciclo-manual", condiciones=["Complete"])
    lanzado(cluster, AHORA.replace(minute=25))


def test_mientras_el_job_corre_calla(cluster):
    lanzado(cluster)
    assert ciclo_cerebro.paso(AHORA.replace(day=28), cluster) == ""
    assert len(cluster.creados()) == 1


@pytest.mark.parametrize("codigo, texto, detalle", [
    (1, "error: RuntimeError: no se pudo publicar", "error: RuntimeError: no se pudo publicar"),
    (2, log(ausentes=["home-server: no existe la carpeta /datos/fuentes/home-server"]), "no existe la carpeta"),
    (2, log(ausentes=[MEMORIA], fallidos=1), "fallidos: 1"),
    (2, log(ausentes=[MEMORIA], pendientes=2), "cambios pendientes: 2"),
    (2, log(ausentes=[MEMORIA], portadas=1), "portadas: 1 fallidas"),
    (2, log(diferida="token rechazado"), "token rechazado"),
    (2, log(), "portadas: 0 fallidas"),
])
def test_un_fallo_se_avisa_una_sola_vez(cluster, codigo, texto, detalle):
    aviso = terminado(cluster, codigo, texto)
    assert f"El ciclo de second-brain ha fallado (cerebro-hermes-20261227, código {codigo})" in aviso
    assert detalle in aviso
    assert ciclo_cerebro.paso(AHORA.replace(hour=6), cluster) == ""


def test_la_ausencia_de_memorias_y_guias_no_es_fallo_mientras_no_hayan_llegado(cluster):
    assert terminado(cluster, 2, log(ausentes=[MEMORIA, GUIA])) == ""
    assert terminado(cluster, 2, log(ausentes=[MEMORIA]), AHORA.replace(day=28)) == ""


def test_los_fallos_de_ingesta_ya_vistos_no_convierten_la_ausencia_en_fallo(cluster):
    assert "fallidos: 1" in terminado(cluster, 2, log(ausentes=[MEMORIA], fallidos=1))
    assert terminado(cluster, 2, log(ausentes=[MEMORIA], fallidos=1), AHORA.replace(day=28)) == ""
    assert "fallidos: 2" in terminado(cluster, 2, log(ausentes=[MEMORIA], fallidos=2), AHORA.replace(day=29))


@pytest.mark.parametrize("ausente", [MEMORIA, GUIA, "firstmate: no hay ninguna memoria en /datos/firstmate/captain.md"])
def test_una_vez_vistas_presentes_su_ausencia_se_avisa(cluster, ausente):
    assert terminado(cluster, 0, log()) == ""
    assert ausente in terminado(cluster, 2, log(ausentes=[ausente]), AHORA.replace(day=28))


def test_completo_sin_ingerir_por_fase_diferida_se_avisa_una_vez(cluster):
    aviso = terminado(cluster, 0, log(ingeridas=0, diferida="inkling-cola: sin conexión (OSError)"))
    assert "no ha ingerido nada" in aviso and "inkling-cola: sin conexión" in aviso
    assert ciclo_cerebro.paso(AHORA.replace(hour=6), cluster) == ""


@pytest.mark.parametrize("texto", [log(ingeridas=0), log(ingeridas=2, diferida="hay un juego abierto")])
def test_completo_con_ingesta_o_sin_nada_diferido_calla(cluster, texto):
    assert terminado(cluster, 0, texto) == ""


def test_fallo_sin_contenedor_terminado_avisa_con_el_motivo_del_job(cluster):
    nombre = lanzado(cluster)
    cluster.jobs[nombre]["status"] = {"conditions": [
        {"type": "Failed", "status": "True", "reason": "DeadlineExceeded"}]}
    assert "DeadlineExceeded" in ciclo_cerebro.paso(AHORA.replace(hour=17), cluster)


def test_job_borrado_antes_de_terminar_se_avisa_y_no_se_queda_vigilando(cluster):
    del cluster.jobs[lanzado(cluster)]
    assert "ya no existe" in ciclo_cerebro.paso(AHORA.replace(hour=5), cluster)
    lanzado(cluster, AHORA.replace(day=28))


def test_un_error_de_kubectl_al_lanzar_se_avisa_una_vez_al_dia_y_se_reintenta(cluster):
    cluster.error = "Error from server (Forbidden): jobs.batch is forbidden"
    aviso = ciclo_cerebro.paso(AHORA, cluster)
    assert "Forbidden" in aviso
    assert ciclo_cerebro.paso(AHORA.replace(minute=25), cluster) == ""
    assert "Forbidden" in ciclo_cerebro.paso(AHORA.replace(day=28), cluster)
    cluster.error = None
    lanzado(cluster, AHORA.replace(day=28, hour=9))


def test_un_job_creado_sin_respuesta_se_vigila_y_no_se_duplica(cluster):
    cluster.sin_respuesta_al_crear = True
    assert "TimeoutExpired" in ciclo_cerebro.paso(AHORA, cluster)
    assert ciclo_cerebro.paso(AHORA.replace(minute=25), cluster) == ""
    cluster.terminar("cerebro-hermes-20261227", 1, "error: boom")
    assert "boom" in ciclo_cerebro.paso(AHORA.replace(hour=5), cluster)
    assert len(cluster.creados()) == 1


def test_un_error_de_kubectl_vigilando_no_pierde_el_job(cluster):
    nombre = lanzado(cluster)
    cluster.error = "connection refused"
    assert "connection refused" in ciclo_cerebro.paso(AHORA.replace(hour=5), cluster)
    cluster.error = None
    cluster.terminar(nombre, 1, "error: boom")
    assert "boom" in ciclo_cerebro.paso(AHORA.replace(hour=6), cluster)


def test_con_reintentos_se_lee_el_ultimo_intento(cluster):
    nombre = lanzado(cluster)
    cluster.terminar(nombre, 0, log(ingeridas=0, diferida="sin conexión"))
    ultimo = cluster.pods[nombre][0]
    ultimo["status"]["containerStatuses"][0]["state"]["terminated"]["finishedAt"] = "2026-12-27T04:40:00Z"
    primero = {"metadata": {"name": "primero"}, "status": {"containerStatuses": [{"name": "cerebro", "state": {
        "terminated": {"exitCode": 1, "finishedAt": "2026-12-27T04:30:00Z"}}}]}}
    cluster.pods[nombre] = [primero, ultimo]
    cluster.logs["primero"] = "error: viejo"
    assert "sin conexión" in ciclo_cerebro.paso(AHORA.replace(hour=5), cluster)


@pytest.mark.parametrize("codigo, resultado", [(0, "terminó bien"), (1, "ha fallado (cerebro-hermes-20261227, código 1)")])
def test_un_log_ilegible_no_atasca_el_ciclo(cluster, codigo, resultado):
    nombre = lanzado(cluster)
    cluster.terminar(nombre, codigo, "")
    del cluster.logs[f"{nombre}-abcde"]

    def sin_logs(args):
        return (1, "nodo inaccesible") if args[3] == "logs" else cluster(args)

    assert "No puedo vigilar" in ciclo_cerebro.paso(AHORA.replace(hour=5), sin_logs)
    assert ciclo_cerebro.paso(AHORA.replace(hour=5, minute=25), sin_logs) == ""
    aviso = ciclo_cerebro.paso(AHORA.replace(hour=5, minute=30), sin_logs)
    assert resultado in aviso and "nodo inaccesible" in aviso
    lanzado(cluster, AHORA.replace(day=28))


def test_un_job_creado_sin_respuesta_se_vigila_con_la_cola_ocupada_y_otro_dia(cluster, monkeypatch):
    cluster.sin_respuesta_al_crear = True
    ciclo_cerebro.paso(AHORA.replace(hour=23, minute=55), cluster)
    monkeypatch.setattr(compuerta.cola, "disponibilidad", lambda: D_.OCUPADA)
    cluster.terminar("cerebro-hermes-20261227", 1, "error: boom")
    assert "boom" in ciclo_cerebro.paso(AHORA.replace(day=28, hour=0, minute=0), cluster)


def test_si_create_falla_se_reintenta_sin_dar_el_job_por_perdido(cluster):
    def sin_permiso(args):
        return (1, "Forbidden") if args[3] == "create" else cluster(args)

    assert "No puedo lanzar" in ciclo_cerebro.paso(AHORA, sin_permiso)
    assert ciclo_cerebro.paso(AHORA.replace(minute=25), sin_permiso) == ""
    assert lanzado(cluster, AHORA.replace(minute=30)) == "cerebro-hermes-20261227"
