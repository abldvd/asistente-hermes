"""Cron correo-diario en modo --no-agent.

Su salida se entrega tal cual por Telegram; vacía = silencio. Ver asistente/correo_auto.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asistente.correo_auto import main  # noqa: E402

sys.exit(main())
