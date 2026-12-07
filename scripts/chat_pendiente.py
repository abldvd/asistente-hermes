"""Cron chat_pendiente en modo --no-agent (cada 5 min).

Su salida se entrega tal cual por Telegram; vacía = silencio. Ver asistente/chat_pendiente.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asistente.chat_pendiente import main  # noqa: E402

sys.exit(main())
