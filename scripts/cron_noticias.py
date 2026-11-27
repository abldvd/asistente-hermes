"""Cron noticias.proceso en modo --no-agent (aplicar.ps1 lo copia a la carpeta scripts de Hermes).

Su salida se entrega tal cual por Telegram; vacía = silencio.
"""
import os
import sys
from pathlib import Path

_RAIZ_SCRIPT = Path(__file__).resolve().parents[1]
_REPO = Path(os.environ.get(
    "HERMES_REPO", _RAIZ_SCRIPT if (_RAIZ_SCRIPT / "asistente").is_dir() else Path.cwd()
)).resolve()
sys.path.insert(0, str(_REPO))

from asistente.noticias.proceso import main  # noqa: E402

sys.exit(main())
