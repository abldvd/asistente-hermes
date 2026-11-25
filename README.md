# Asistente Hermes

Asistente personal local construido sobre [Hermes Agent](https://github.com/NousResearch/hermes-agent) para un único usuario en Windows 11. Usa un modelo de lenguaje local (Ollama) y recurre a Claude, con topes de uso, solo cuando hace falta.

Qué hace:

- Resume a diario el correo de dos cuentas de Gmail y pone etiquetas ya existentes. **No envía correo**: el código no tiene ninguna función de envío.
- Propone eventos de calendario a partir de los correos y solo los crea tras confirmación.
- Ejecuta tareas diarias (búsqueda de empleo, noticias) y responde por Telegram.
- No molesta mientras el usuario juega: retrasa tareas y libera la GPU.

Privacidad: el correo y el calendario se procesan solo en el ordenador del usuario. Ver [PRIVACY.md](PRIVACY.md).

## Estructura

- `asistente/`: módulos Python (compuerta de tareas, topes de Claude, detección de juegos, OpenRouter de reserva).
- `config/`: configuración, reglas del agente (`config/hermes/SOUL.md`) y ajustes de Hermes.
- `skills/`: skills propias de Hermes.
- `scripts/aplicar.ps1`: aplica la configuración del repositorio a Hermes.
- `docs/`: diseño y planes de implementación.
- `evaluacion/`: pruebas de los modelos candidatos.

Los secretos (`secretos/`) y el estado (`estado/`) no se versionan.

## Cola de GPU: pausa manual

El vigía (`asistente/vigia.py`) pausa la cola de GPU (Whisper, `subs-auto`, Lingarr, modelos de Ollama) cuando hay juego, proyecto u otro uso de la GPU. CLI:

```
.venv\Scripts\python -m asistente.cola_gpu estado [--json]   # código 10 si está pausada
.venv\Scripts\python -m asistente.cola_gpu pausar            # pausa manual
.venv\Scripts\python -m asistente.cola_gpu reanudar          # quita la pausa manual
```

- `pausar` crea `estado/cola_gpu_manual.json`; `reanudar` lo borra. Ninguna corta nada por sí misma: lo hace el vigía en su siguiente vuelta (despierta en cuanto cambia la marca).
- La pausa manual tiene la máxima prioridad, **no se reanuda sola** y libera la GPU como un juego: descarga todos los modelos de Ollama, el hook `aviso_juego` corta los mensajes antes de cargar modelo y la compuerta retrasa las tareas ("pausa manual"). No avisa por Telegram.
- `estado --json` devuelve `estado`, `tipo`, `motivo`, `desde`, `manual` (fecha de la pausa manual o `null`) y `cortado`. Lo lee el widget BldServer de Rainmeter (repo `home-server`).

## Tests

```
.venv\Scripts\python -m pytest -q
```
