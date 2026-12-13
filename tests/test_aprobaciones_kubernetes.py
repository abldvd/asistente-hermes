from datetime import datetime, timezone

import pytest

from asistente.aprobaciones.kubernetes import Kubernetes
from asistente.aprobaciones.servicio import Accion, EjecucionRechazada

AHORA = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)


class APIPrueba:
    def __init__(self, uid="original"):
        self.uid = uid
        self.llamadas = []

    def __call__(self, metodo, ruta, cuerpo=None, *, tipo="application/json"):
        self.llamadas.append((metodo, ruta, cuerpo, tipo))
        return {"metadata": {"uid": self.uid, "resourceVersion": "23"},
                "spec": {"template": {"metadata": {"annotations": {"otra": "existente"}}}}}


def test_reinicio_cubre_uid_y_version_con_patch_condicional():
    api = APIPrueba()
    k8s = Kubernetes(api, reloj=lambda: AHORA)
    accion = Accion("reiniciar", "media", "deployment", "demo")
    identidad = k8s.resolver(accion)
    k8s.ejecutar(accion, identidad)

    metodo, ruta, parche, tipo = api.llamadas[-1]
    assert (metodo, ruta, tipo) == (
        "PATCH", "/apis/apps/v1/namespaces/media/deployments/demo", "application/json-patch+json",
    )
    assert parche == [
        {"op": "test", "path": "/metadata/uid", "value": "original"},
        {"op": "test", "path": "/metadata/resourceVersion", "value": "23"},
        {"op": "add", "path": "/spec/template/metadata/annotations/kubectl.kubernetes.io~1restartedAt",
         "value": "2026-12-08T21:00:00+00:00"},
    ]


def test_reinicio_no_aplica_patch_si_cambio_el_objeto():
    api = APIPrueba()
    k8s = Kubernetes(api, reloj=lambda: AHORA)
    accion = Accion("reiniciar", "media", "statefulset", "demo")
    identidad = k8s.resolver(accion)
    api.uid = "otro"
    with pytest.raises(EjecucionRechazada):
        k8s.ejecutar(accion, identidad)

    assert [llamada[0] for llamada in api.llamadas] == ["GET", "GET"]


def test_borrado_de_pod_requiere_uid_en_precondiciones():
    api = APIPrueba()
    k8s = Kubernetes(api, reloj=lambda: AHORA)
    accion = Accion("borrar-pod", "media", "pod", "demo")
    k8s.ejecutar(accion, k8s.resolver(accion))

    metodo, ruta, cuerpo, tipo = api.llamadas[-1]
    assert (metodo, ruta, tipo) == ("DELETE", "/api/v1/namespaces/media/pods/demo", "application/json")
    assert cuerpo == {
        "apiVersion": "v1", "kind": "DeleteOptions", "preconditions": {"uid": "original"},
    }
