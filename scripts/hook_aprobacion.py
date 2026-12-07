"""Lanzador del hook post_approval_response (anula vales si no se aprueba)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asistente.hook_aprobacion import main  # noqa: E402

sys.exit(main())
