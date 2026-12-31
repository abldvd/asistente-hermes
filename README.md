# Asistente Hermes

Asistente personal construido sobre [Hermes Agent](https://github.com/NousResearch/hermes-agent) para un único usuario. Corre en un contenedor Linux (clúster k3s), usa modelos locales servidos por una cola de GPU en otra máquina de casa y recurre a OpenRouter solo sin datos privados y con permiso expreso, salvo las excepciones de [PRIVACY.md](PRIVACY.md).

Qué hace:

- Resume a diario el correo de dos cuentas de Gmail y pone etiquetas ya existentes. **No envía correo**: el código no tiene ninguna función de envío.
- Propone eventos de calendario a partir de los correos y solo los crea tras confirmación.
- Ejecuta tareas diarias (búsqueda de empleo, noticias) y responde por Telegram.
- Lanza y vigila el ciclo diario de second-brain en el clúster.
- Si la cola de IA no está disponible, el chat privado nunca pasa a OpenRouter: con el PC apagado o en error pregunta si se enciende o se espera; con el PC ocupado o en pausa, espera.

Privacidad: ver [PRIVACY.md](PRIVACY.md).

## Estructura

- `asistente/`: módulos Python (cola de GPU, compuerta de tareas, hooks, OpenRouter, correo, calendario).
- `config/`: configuración, reglas del agente (`config/hermes/SOUL.md`) y ajustes de Hermes (`config/hermes/ajustes.txt`).
- `skills/`: skills propias de Hermes.
- `scripts/aplicar.sh`: aplica la configuración del repositorio a Hermes.
- `scripts/`: lanzadores de los hooks y de los crons.
- `docs/`: diseño, notas y planes de implementación.
- `evaluacion/`: pruebas de los modelos candidatos.

Los secretos (`secretos/`) y el estado (`estado/`) no se versionan.

## Instalación

Requiere Hermes Agent v0.23.x (`hermes` en el PATH) y Python 3.12 o superior. Con las variables de entorno de abajo definidas:

```
scripts/aplicar.sh
```

Hace, de forma idempotente (se puede repetir sin efectos):

1. `hermes config set` por cada línea de `config/hermes/ajustes.txt`. Las variables `${COLA_URL}`, `${COLA_CA}`, `${COLA_TOKEN}` y `${ASISTENTE_DIR}` se sustituyen por el entorno; una línea con una variable vacía se omite (`COLA_URL` es obligatoria).
2. Copia `SOUL.md`, las skills y los lanzadores de cron a `HERMES_HOME` (por defecto `~/.hermes`).
3. Añade los hooks de `ajustes.txt` a `shell-hooks-allowlist.json`, sin tocar otras aprobaciones.

## Variables de entorno

Sin valores reales en el repositorio: se inyectan al contenedor (Secret o ConfigMap).

| Variable | Uso |
| --- | --- |
| `COLA_URL` | URL https de la cola de GPU (sin `/v1`); modelo principal y comprobaciones de disponibilidad |
| `COLA_TOKEN` | token Bearer de la cola |
| `COLA_CA` | ruta del PEM de la CA privada de la cola |
| `RELE_URL`, `RELE_TOKEN` | relé que enciende el PC (Wake-on-LAN) |
| `AGENTE_URL`, `AGENTE_TOKEN` | agente del PC (estado de juegos y GPU) |
| `OPENROUTER_API_KEY` | modelos gratuitos de OpenRouter, solo para tareas sin datos privados; sin ella no se ofrece |
| `ASISTENTE_ESTADO` | carpeta de estado (por defecto `estado/` del repositorio); debe estar en un volumen persistente |
| `TZ` | zona horaria del contenedor (`Atlantic/Canary`) |
| `HERMES_HOME` | datos de Hermes (por defecto `~/.hermes`) |
| `ASISTENTE_DIR` | ruta del repositorio en el contenedor, usada en los hooks (por defecto, el repositorio que contiene `aplicar.sh`) |
| `PYTHONPATH` | debe incluir `ASISTENTE_DIR`: los lanzadores de cron se copian a `HERMES_HOME/scripts` y desde allí importan `asistente` |

Los hooks heredan el entorno del gateway de Hermes, así que `COLA_*`, `RELE_*`, `AGENTE_*` y `ASISTENTE_ESTADO` deben estar en el entorno del proceso `gateway`, no solo en el del cliente.

## Crons

Son crons `--no-agent` de Hermes: ejecutan el script y entregan su salida tal cual por Telegram (vacía = silencio). `aplicar.sh` copia los lanzadores a `HERMES_HOME/scripts`, pero **no los registra**: crearlos es parte del despliegue (el destino de Telegram es un dato privado y no está en el repositorio). Con `hermes cron create <horario> --name <nombre> --script <script> --no-agent --interpreter /usr/local/bin/python3 --deliver <destino>`. El `--interpreter` es necesario porque Hermes ejecuta los scripts con su propio Python, sin `PYTHONPATH` y sin las dependencias del asistente; el de la imagen las tiene y encuentra el paquete por un `.pth`:

| Nombre | Script | Horario |
| --- | --- | --- |
| `pc` | `cron_pc.py` | `*/5 * * * *` |
| `chat-pendiente` | `chat_pendiente.py` | `*/5 * * * *` |
| `aviso-cola` | `aviso_cola.py` | `*/5 * * * *` |
| `correo-diario` | `cron_correo.py` | una vez al día |
| `empleo` | `cron_empleo.py` | `*/30 8-23 * * *` |
| `noticias` | `cron_noticias.py` | `*/30 8-23 * * *` |
| `ciclo-cerebro` | `cron_ciclo_cerebro.py` | `*/5 * * * *` |

`ciclo-cerebro` enciende el PC a las 4:15, crea un Job desde el CronJob `cerebro` del namespace `second-brain`, mira su resultado y avisa si falla o si termina sin ingerir nada por haber diferido la fase generativa. Si el pod de un Job terminado sigue sin poder leerse tras 3 intentos, avisa del resultado sin el log. La salida 2 debida solo a memorias o guías ausentes se calla hasta que haya visto un ciclo con todas presentes. Hermes necesita en ese namespace permiso para leer el CronJob, leer y crear Jobs y leer los pods y sus logs (lo define el repositorio del clúster).

Antes de crearlos, `hermes cron list --all` indica cuáles existen ya.

## Tests

```
.venv/bin/python -m pytest -q
```
