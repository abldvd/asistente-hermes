"""Mantenimiento local de second-brain para un cron sin agente."""
import os
import subprocess
import sys
from pathlib import Path

_RAIZ_SCRIPT = Path(__file__).resolve().parents[1]
_HERMES_REPO = Path(os.environ.get(
    "HERMES_REPO", _RAIZ_SCRIPT if (_RAIZ_SCRIPT / "asistente").is_dir() else Path.cwd()
)).resolve()


def main() -> int:
    repo = Path(os.environ.get("SECOND_BRAIN_REPO", _HERMES_REPO.parent / "second-brain")).resolve()
    vault = Path(os.environ.get("SECOND_BRAIN_VAULT", repo / "vault")).resolve()
    datos = Path(os.environ.get("SECOND_BRAIN_QMD", repo / ".superpowers" / "qmd")).resolve()
    python = repo / ".venv" / "bin" / "python"
    cerebro = [str(python), "-m", "cerebro", "--vault", str(vault)]
    ingest = subprocess.run([*cerebro, "ingest", "--local"], cwd=repo, check=False)
    lint = subprocess.run([*cerebro, "lint"], cwd=repo, check=False)
    # Portadas de proyecto con revisor ZDR; su fallo no detiene el refresco de qmd ni cambia el código.
    subprocess.run([*cerebro, "revisar"], cwd=repo, check=False)
    qmd = datos / "node_modules" / "@tobilu" / "qmd" / "bin" / "qmd"
    cfg = datos / "completo"
    env = {**os.environ, "QMD_CONFIG_DIR": str(cfg), "INDEX_PATH": str(cfg / "index.sqlite")}
    subprocess.run(["node", str(qmd), "update"], cwd=repo, env=env, check=True)
    return ingest.returncode or lint.returncode


if __name__ == "__main__":
    sys.exit(main())
