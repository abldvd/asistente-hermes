"""Lanzador del hook pre_llm_call de disponibilidad de la cola (se ejecuta con el Python del venv)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asistente.hook_disponibilidad import main  # noqa: E402

sys.exit(main())
