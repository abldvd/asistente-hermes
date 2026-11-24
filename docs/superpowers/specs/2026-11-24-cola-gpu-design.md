# Cola de GPU para Whisper/Bazarr y trabajos del servidor — diseño

Fecha: 2026-11-24. Estado: borrador para aprobación.

## Intención

El PC tiene una sola GPU (RTX 3060, 12 GB). El servidor doméstico le manda trabajo de fondo: Bazarr
llama a Whisper (whisper-asr-webservice, `:9000`) para transcribir y traducir, y `subs-auto.ps1` /
`weeb-subs.ps1` encolan en Bazarr traducciones que Lingarr hace con gemma en el Ollama del PC.
En el futuro llegarán más trabajos del servidor que usen la GPU.

El usuario quiere que, cuando la GPU la use **él** (un juego, un proyecto como llama-server o
VoiceStudio, o el chat de Hermes), el trabajo de fondo **se corte en el acto** y la cola quede
**en pausa** hasta que la GPU se libere; entonces se reanuda sola. Hermes le avisa por Telegram.

## Objetivos

- Detectar "GPU ocupada por el usuario" y "GPU libre" de forma fiable.
- Al ocuparse: interrumpir el trabajo en curso (Whisper y traducción con gemma) y no empezar otros.
- Al liberarse: reanudar sin intervención y recuperar lo interrumpido o pendiente.
- Avisos por Telegram vía Hermes: uno al pausar y otro al reanudar (con el motivo) y un resumen
  periódico (cada pocas horas) de lo hecho y lo fallido. Nunca un aviso por trabajo.
- Una señal común ("¿puedo usar la GPU?") que consulten los trabajos futuros.

## No objetivos

- Una cola de trabajos propia con API (opción C, descartada por ahora; se podrá montar encima).
- Cambiar Bazarr, Lingarr o el servidor más allá de llamar a su API.
- Interfaz en hermes desktop (los avisos van por Telegram por decisión del usuario).

## Antiobjetivos (fallaría aunque "funcione")

- Que un trabajo de fondo siga usando la GPU durante un juego (tirones, VRAM llena).
- Que Bazarr quede con whisperai pausado 24 h después de reanudar.
- Que lo interrumpido se pierda o se aplace un día entero.
- Avisos en bucle (pausa/reanuda cada 30 s si la detección oscila) o cascadas de mensajes.
- Que la pausa la provoque el propio trabajo de fondo (Whisper o la gemma de la cola).

## Restricciones

- Windows 11 nativo, usuario normal (sin admin en el bucle; si algo lo necesita, tarea programada
  elevada que el usuario pueda lanzar).
- Repo público de Hermes: nada de IPs, dominios, rutas con el usuario de Windows ni claves; todo eso
  en configuración local o variables de entorno (la clave de Bazarr ya está en `BAZARR_API_KEY`).
- Sin LLM en el bucle: la parte de Hermes son scripts deterministas (cron `--no-agent`, cuya
  salida se entrega tal cual por Telegram; vacía = silencio), como `cron_correo.py`.
- Reutilizar lo que existe: `asistente/juego.py` (lista de juegos y uso de GPU ajeno),
  `asistente/vigia.py` (bucle de 30 s, instancia única, arranca desde la carpeta Inicio),
  `start-whisper.ps1` (lanza Whisper y quita las pausas de proveedores en Bazarr),
  `gpu-turn.ps1` (turnos Whisper/gemma) y el patrón del vigilante post-ingest (lanzar en Bazarr
  `wanted_search_missing_subtitles_movies` y `..._series` al reanudar).
- Los scripts de `C:\Users\<usuario>\whisper-asr` tienen copia versionada en
  `E:\home-server\pc-scripts`; mantenerla al día.

## Enfoques considerados

- **A. Intermediario delante de Whisper** que retiene peticiones mientras la GPU está ocupada.
  Descartado: Bazarr corta por tiempo máximo y acaba pausando whisperai igual; más piezas.
- **B. Vigilante que apaga y enciende los trabajos (elegido).** Ampliar el vigía de Hermes: cuando la
  GPU se ocupa, para Whisper y corta la traducción en curso; cuando se libera, relanza Whisper,
  quita las pausas de Bazarr y relanza las búsquedas pendientes. Avisos por Telegram.
- **C. Cola de trabajos propia en el PC.** Descartada por ahora: Bazarr llama de forma síncrona y no
  hay aún otros trabajos que la justifiquen.

El usuario eligió B, con interrupción inmediata (no esperar a que acabe lo que está en curso).

## Diseño (decidido con el usuario)

### Qué cuenta como "GPU ocupada"

1. Juego: lista `juegos` y `umbral_gpu` de `config/asistente.json`, como ya hace `juego.py`.
2. Proyecto: `llama-server`, VoiceStudio o cualquier proceso que no sea Whisper ni el Ollama de la
   cola y use más de ~2 GB de VRAM. Ojo: `juego.py` hoy trata `llama-server.exe` como "Ollama" y lo
   excluye del uso ajeno; aquí debe contar como ocupado.
3. Ollama: **cualquier** modelo cargado que no sea de la cola cuenta como ocupado (lista blanca:
   solo los modelos de la cola, p. ej. la gemma de Lingarr, configurables, quedan libres). Incluye el
   chat de Hermes (gemma4-64k), Mellum de houtini-lm y modelos cargados a mano. El umbral de VRAM del
   punto 2 no se aplica a `ollama.exe` (es un solo proceso); para Ollama manda `/api/ps`.

### Estados y transiciones

- `activa` ↔ `pausada`, con el motivo (juego X, proyecto Y, chat de Hermes).
- Histéresis: pasar a `pausada` en cuanto se detecta; volver a `activa` solo tras N minutos
  seguidos libre (evita oscilar y los avisos en bucle).
- Estado y registro de eventos en el directorio de estado de Hermes, legibles por otros scripts:
  la señal común para trabajos futuros es leer ese estado (o un CLI `python -m asistente.cola_gpu
  estado` con código de salida).

### Al pausar

- Matar el proceso de whisper-asr-webservice (corta la transcripción en curso; Bazarr la da por
  fallida y volverá a aparecer como pendiente).
- Cortar la traducción en curso de Lingarr/gemma y descargar el modelo de Ollama.
- `subs-auto.ps1`/`weeb-subs.ps1` consultan la señal antes de cada traducción y terminan la
  ronda si está en pausa. Lo interrumpido se marca para reintentar al reanudar (no en 24 h ni en
  7 días como hoy hacen los fallos).
- Que la tarea "Whisper ASR (Bazarr)" no relance Whisper mientras está en pausa.
- Evento → aviso de pausa.

### Al reanudar

- Ejecutar `start-whisper.ps1` (lanza Whisper y reinicia las pausas de proveedores de Bazarr).
- Lanzar en Bazarr las búsquedas de subtítulos pendientes (películas y series), como el vigilante
  post-ingest.
- Permitir de nuevo las rondas de traducción (lanzar una si la última se cortó).
- Evento → aviso de reanudación.

### Avisos (Hermes, Telegram)

- Cron `--no-agent` de Hermes cada pocos minutos que lee los eventos nuevos y escribe solo los de
  pausa/reanudación (una línea cada uno, con motivo y qué se cortó). Vacío = silencio.
- Solo se avisa en el momento de las pausas por **juego o proyecto**. Las pausas por modelos de
  Ollama (chat de Hermes, houtini-lm, a mano) no avisan: aparecen solo en el resumen (decidido con el
  usuario). Si una pausa por Ollama pasa a ser por juego/proyecto, se avisa entonces.
- Resumen cada pocas horas (o un cron aparte): trabajos terminados, fallidos y cortados desde el
  último resumen, a partir de los logs de Whisper/subs y del historial de Bazarr. Sin resumen si no
  ha pasado nada.

## Despliegue

- La cola sustituye el apaño manual del 24-nov (desactivar a mano las tareas de Bazarr para
  second-brain): llama-server ya pausa la cola por sí solo. No hace falta un estado "desactivada".

## Llamadas del diseñador (corregibles)

- Histéresis al reanudar para no oscilar; en pausas por Ollama la reanudación llega cuando Ollama
  descarga el modelo (keep_alive), lo cual se acepta.
- Lo interrumpido se reintenta al reanudar, no al día siguiente.
- La señal común para trabajos futuros es el estado en disco / CLI, no una API.

## Abierto para el constructor

- Cómo cortar de verdad una traducción de Lingarr en curso: descargar el modelo no basta (Ollama lo
  recarga con la siguiente petición). Opciones: cancelar el job en la API de Bazarr, bloquear
  temporalmente las conexiones del servidor a `:11434` (regla de firewall activada por una tarea
  elevada) u otra. Investigar y elegir la más limpia; si ninguna funciona, volver al usuario.
- Cómo medir VRAM por proceso en Windows (nvidia-smi no la da en WDDM; contadores
  `GPU Process Memory` o similar) y el umbral exacto.
- Cómo distinguir Whisper y la gemma de la cola del resto (PID del proceso lanzado, nombre de modelo
  en `/api/ps`).
- Valor de N (histéresis) e intervalo de comprobación (el vigía usa 30 s).
- Intervalo del resumen y redacción de los avisos.
- Si la lógica vive en `vigia.py` o en un módulo nuevo que el vigía llama; tests como los
  existentes (`tests/test_vigia.py`, `tests/test_juego.py`).
