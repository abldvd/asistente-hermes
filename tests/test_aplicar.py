import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from asistente.hook_disponibilidad import HOOK_TIMEOUT_S, modelo_local

RAIZ = Path(__file__).resolve().parents[1]
APLICAR = RAIZ / "scripts" / "aplicar.sh"
LANZADORES = ["cron_pc", "chat_pendiente", "aviso_cola", "cron_correo", "cron_empleo", "cron_noticias", "cron_ciclo_cerebro"]

HERMES_FALSO = f"""#!{sys.executable}
import json, os, sys
with open(os.environ["HERMES_LLAMADAS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
"""


@pytest.fixture
def entorno(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    hermes = bin_ / "hermes"
    hermes.write_text(HERMES_FALSO, encoding="utf-8")
    hermes.chmod(hermes.stat().st_mode | stat.S_IXUSR)
    entorno = {k: v for k, v in os.environ.items() if not k.startswith(("COLA_", "ASISTENTE_", "HERMES_"))}
    entorno.update({
        "PATH": f"{bin_}:{os.environ['PATH']}",
        "HERMES_HOME": str(tmp_path / "home"),
        "HERMES_LLAMADAS": str(tmp_path / "llamadas.jsonl"),
        "COLA_URL": "https://cola.test:11434",
        "COLA_CA": "/ca/cola.pem",
        "COLA_TOKEN": "tok-cola",
    })
    return entorno


def aplicar(entorno):
    return subprocess.run(["bash", str(APLICAR)], env=entorno, capture_output=True, text=True)


def llamadas(entorno):
    ruta = Path(entorno["HERMES_LLAMADAS"])
    return [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines()] if ruta.exists() else []


def sets(entorno):
    return {a[2]: a[3] for a in llamadas(entorno) if a[:2] == ["config", "set"]}


def instantanea(raiz: Path):
    return {str(p.relative_to(raiz)): p.read_bytes() for p in sorted(raiz.rglob("*")) if p.is_file()}


def test_aplica_los_ajustes_con_config_set(entorno):
    res = aplicar(entorno)
    assert res.returncode == 0, res.stderr
    ajustes = sets(entorno)
    assert ajustes["model.provider"] == "custom"
    assert ajustes["model.base_url"] == "https://cola.test:11434/v1"
    assert ajustes["model.default"] == "gemma4-64k"
    assert ajustes["model.api_key"] == "tok-cola"
    assert ajustes["providers.cola.base_url"] == "https://cola.test:11434/v1"
    assert ajustes["providers.cola.ssl_ca_cert"] == "/ca/cola.pem"
    assert ajustes["skills.disabled"] == '["claude-code","google-workspace"]'
    assert not [k for k in ajustes if k.startswith("delegation.")]
    assert all(a[:2] == ["config", "set"] for a in llamadas(entorno))


def test_el_modelo_por_defecto_es_el_que_compara_el_hook():
    assert modelo_local() == "gemma4-64k"


def test_hooks_con_scripts_del_repo_y_timeout_del_hook_de_disponibilidad(entorno):
    aplicar(entorno)
    hooks = {k.removeprefix("hooks."): json.loads(v) for k, v in sets(entorno).items() if k.startswith("hooks.")}
    assert set(hooks) == {"pre_tool_call", "post_approval_response", "pre_llm_call"}
    esperado = {"pre_tool_call": "hook_confirmacion.py", "post_approval_response": "hook_aprobacion.py",
                "pre_llm_call": "hook_disponibilidad.py"}
    for evento, script in esperado.items():
        (hook,) = hooks[evento]
        assert hook["command"] == f"python3 {RAIZ}/scripts/{script}"
        assert (RAIZ / "scripts" / script).is_file()
    assert hooks["pre_llm_call"][0]["timeout"] == HOOK_TIMEOUT_S
    assert hooks["pre_tool_call"][0]["fail_closed"] is True


def test_copia_soul_skills_y_lanzadores_de_cron(entorno):
    aplicar(entorno)
    home = Path(entorno["HERMES_HOME"])
    assert (home / "SOUL.md").read_bytes() == (RAIZ / "config" / "hermes" / "SOUL.md").read_bytes()
    for skill in (RAIZ / "skills").iterdir():
        for origen in (p for p in skill.rglob("*") if p.is_file()):
            assert (home / "skills" / origen.relative_to(RAIZ / "skills")).read_bytes() == origen.read_bytes()
    for nombre in LANZADORES:
        assert (home / "scripts" / f"{nombre}.py").read_bytes() == (RAIZ / "scripts" / f"{nombre}.py").read_bytes()


def test_lista_de_hooks_permitidos_con_el_formato_de_hermes(entorno):
    aplicar(entorno)
    datos = json.loads((Path(entorno["HERMES_HOME"]) / "shell-hooks-allowlist.json").read_text(encoding="utf-8"))
    pares = {(e["event"], e["command"]) for e in datos["approvals"]}
    assert pares == {
        ("pre_tool_call", f"python3 {RAIZ}/scripts/hook_confirmacion.py"),
        ("post_approval_response", f"python3 {RAIZ}/scripts/hook_aprobacion.py"),
        ("pre_llm_call", f"python3 {RAIZ}/scripts/hook_disponibilidad.py")}
    assert all(e["approved_at"] and e["script_mtime_at_approval"] for e in datos["approvals"])


def test_conserva_las_aprobaciones_ajenas(entorno):
    home = Path(entorno["HERMES_HOME"])
    home.mkdir()
    ajena = {"event": "pre_tool_call", "command": "otro.sh", "approved_at": "2026-01-01T00:00:00Z"}
    (home / "shell-hooks-allowlist.json").write_text(json.dumps({"approvals": [ajena]}), encoding="utf-8")
    aplicar(entorno)
    datos = json.loads((home / "shell-hooks-allowlist.json").read_text(encoding="utf-8"))
    assert ajena in datos["approvals"] and len(datos["approvals"]) == 4


def test_segunda_ejecucion_no_cambia_nada(entorno):
    aplicar(entorno)
    primera = llamadas(entorno)
    antes = instantanea(Path(entorno["HERMES_HOME"]))
    Path(entorno["HERMES_LLAMADAS"]).unlink()
    assert aplicar(entorno).returncode == 0
    assert llamadas(entorno) == primera
    assert instantanea(Path(entorno["HERMES_HOME"])) == antes


def test_sin_cola_url_falla_sin_tocar_nada(entorno):
    del entorno["COLA_URL"]
    res = aplicar(entorno)
    assert res.returncode != 0 and "COLA_URL" in res.stderr
    assert llamadas(entorno) == []
    assert not Path(entorno["HERMES_HOME"]).exists()


def test_sin_ca_ni_token_omite_solo_esos_ajustes(entorno):
    del entorno["COLA_CA"], entorno["COLA_TOKEN"]
    assert aplicar(entorno).returncode == 0
    ajustes = sets(entorno)
    assert "providers.cola.ssl_ca_cert" not in ajustes and "model.api_key" not in ajustes
    assert ajustes["model.base_url"] == "https://cola.test:11434/v1"
