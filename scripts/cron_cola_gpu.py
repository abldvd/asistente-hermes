"""Cron de avisos de la cola de GPU en modo --no-agent (aplicar.ps1 lo copia a la carpeta scripts de Hermes).

Su salida se entrega tal cual por Telegram; vacía = silencio. Ver asistente/aviso_cola.py.
"""
import sys

sys.path.insert(0, "E:/asistente-hermes")
from asistente.aviso_cola import main  # noqa: E402

sys.exit(main())
