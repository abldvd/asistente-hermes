"""Cron ciclo-cerebro en modo --no-agent (cada 5 min).

Su salida se entrega tal cual por Telegram; vacía = silencio. Ver asistente/ciclo_cerebro.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asistente.ciclo_cerebro import main  # noqa: E402

sys.exit(main())
