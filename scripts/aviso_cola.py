"""Cron aviso_cola en modo --no-agent (cada 5 min).

Su salida se entrega tal cual por Telegram; vacía = silencio. Ver asistente/aviso_cola.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asistente.aviso_cola import main  # noqa: E402

sys.exit(main())
