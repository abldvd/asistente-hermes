# Guiones VoiceStudio — Plan 1: base común + parodia de libro

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Skill de Hermes `guiones-voicestudio` que convierte un libro en una parodia por capítulos con un modelo local de Ollama y la renderiza en VoiceStudio.

**Architecture:** Paquete `asistente.guiones` ejecutado como CLI (`python -m asistente.guiones`), con una llamada aislada a Ollama por capítulo y estado en disco por proyecto. La base común (`asistente/voicestudio.py`, `asistente/llm_local.py`) sirve después para el audiolibro fiel (plan 2) y discurso/presentación (plan 3). La skill solo explica a Hermes qué preguntar y qué lanzar.

**Tech Stack:** Python 3 de `.venv` (stdlib: `urllib`, `json`, `re`, `argparse`), pytest 9.2. Sin dependencias nuevas.

**Spec:** `docs/superpowers/specs/2026-11-23-guiones-voicestudio-design.md`

## Global Constraints

- Solo modelos locales de Ollama (`http://127.0.0.1:11434`); nunca Claude ni OpenRouter.
- VoiceStudio en `http://127.0.0.1:3900`; en loopback no pide clave (comprobado: `POST /audiobook/plan` → 200).
- Códigos de salida: 0 ok, 20 denegado (juego abierto, motor activo distinto), 21 error.
- Salida de la CLI en JSON (`ensure_ascii=False`), como el resto de CLIs del repo.
- Proyectos en `estado/guiones/<tipo>-<slug>/` (vía `estado_dir()`, que los tests redirigen); nunca en git.
- Repo público: ni código, ni tests, ni skill nombran libros, personas o contenido concreto.
- Un capítulo de parodia por capítulo del libro, misma numeración (`NN` con dos cifras, desde 01).
- Longitud de la parodia: `factor_longitud` (0.6) × palabras del original, mínimo 300.
- Regla de contenido: sin límites de tono; si `persona_real` es true, el prompt prohíbe escenas sexuales explícitas con el protagonista (las resuelve con un gag).
- Etiquetas comunes a todos los motores: `# ` (capítulo), `[voice:X]`, `[pause]`/`[pause N ms|s]` (≤ 10 s), `[slow]`, `[/slow]`, `[fast]`, `[/fast]`, `[emphasis]`, `[/emphasis]`. `[emotion:X]` solo si `expression_caps.emotion` ≠ `none` (≤ 200 caracteres, sin corchetes). Reacciones: las de `expression_caps.tags`; al prompt solo se le ofrecen las de `{[laughter], [sigh], [breath]}` presentes.
- Modelo por defecto `hf.co/huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF:Q4_K_M`; rápido `defiant-fable-uncensored:9b-q6_K`. Llamadas con `"think": false` y `num_ctx` explícito.
- Mensajes de commit en inglés, terminados en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Capítulo más largo que el contexto del modelo → `resumir` lo trocea y fusiona; nunca manda más de `max_palabras_trozo`. (Test en Tarea 6.)
2. El modelo devuelve `<think>…</think>`, etiquetas inventadas (`[susurra]`) o voces fuera del reparto → se quitan/avisan; el guion final nunca contiene una etiqueta desconocida. (Tests en Tareas 2 y 7.)
3. Proceso cortado a mitad (apagón, juego) → al relanzar salta lo hecho y sigue; un archivo a medio escribir no cuenta como hecho (escritura atómica). (Test en Tarea 5.)
4. Ollama o VoiceStudio apagados → código 21 con mensaje claro en español, sin traza. (Test en Tarea 8.)
5. Motor elegido distinto del activo en VoiceStudio al renderizar → código 20 pidiendo cambiarlo en la app (la API no permite cambiarlo). (Test en Tarea 7.)

---

### Tarea 1: Perfiles de motor

**Files:**
- Create: `asistente/voicestudio.py`
- Test: `tests/test_voicestudio.py`

**Interfaces:**
- Produces: `Motor` (dataclass frozen: `id: str`, `emocion: str` en {"graded","direction","none"}, `reacciones: tuple[str, ...]`); `MOTORES_ESTATICOS: dict[str, Motor]` con `omnivoice` (emocion "none", las 13 reacciones) e `indextts2` (emocion "graded", sin reacciones); `motor_de_caps(id: str, caps: dict) -> Motor`; `reacciones_para_prompt(m: Motor) -> list[str]`; `instrucciones_estilo(m: Motor) -> str`.

- [ ] **Step 1: Tests** — `test_motor_de_caps`: caps de `omnivoice` como las devuelve `GET /engines/tts` → `emocion == "none"`, `"[laughter]" in reacciones`. `test_reacciones_para_prompt_filtra`: omnivoice → `["[laughter]", "[sigh]"]`. `test_estilo_sin_emocion`: `"[emotion:" not in instrucciones_estilo(omnivoice)`. `test_estilo_graded`: indextts2 → contiene `"[emotion:"` y las 8 emociones en inglés (happy, angry, sad, afraid, disgusted, melancholic, surprised, calm).
- [ ] **Step 2: Run** `.venv\Scripts\python.exe -m pytest tests/test_voicestudio.py -v` → FAIL (módulo no existe).
- [ ] **Step 3: Implementar.** `instrucciones_estilo` es texto fijo derivado de la guía: puntuación expresiva (puntos suspensivos, guiones, exclamaciones, frases cortas), `[pause]` antes de cada remate, `[emphasis]` en palabras clave, `[slow]` en cifras y conclusiones, una emoción al principio de línea (nunca a media frase), solo las etiquetas listadas (cualquier otra se lee en voz alta), números escritos con letras.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: VoiceStudio engine profiles and style instructions`

### Tarea 2: Validador de etiquetas

**Files:**
- Modify: `asistente/voicestudio.py`
- Test: `tests/test_voicestudio.py`

**Interfaces:**
- Produces: `validar(texto: str, motor: Motor, voces: set[str]) -> tuple[str, list[str]]` (texto limpio, avisos en español).

- [ ] **Step 1: Tests**
  - `test_quita_etiqueta_desconocida`: `"Hola [susurra] tú"` → `"Hola tú"` (espacios colapsados) y un aviso que nombra `[susurra]`.
  - `test_respeta_comunes`: `[pause 800ms]`, `[pause 1.5s]`, `[slow]x[/slow]`, `[voice:Narrador]` quedan intactos.
  - `test_emotion_segun_motor`: con omnivoice `[emotion:sad]` se quita y avisa; con indextts2 se conserva; uno de 250 caracteres se recorta a 200.
  - `test_voz_fuera_de_reparto`: `[voice:Pepe]` con `voces={"Narrador"}` → se conserva y avisa.
  - `test_quita_think`: `"<think>bla</think># 1. Título\nTexto"` → empieza por `"# 1. Título"`.
  - `test_almohadilla_interior`: una línea `"# Otro"` después de la primera se convierte en texto sin `#` y avisa (cada capítulo lleva un solo `# `).
  - `test_pronunciacion_doble_corchete`: `[[Nuh-VAD-uh]]` se conserva.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implementar** con un único regex de etiquetas `\[\[[^\]]+\]\]|\[[^\[\]]*\]`, decidiendo por cada coincidencia: doble corchete → conservar; comunes/pausa/voice → conservar; `emotion:` según `motor.emocion`; en `motor.reacciones` → conservar; resto → quitar y avisar.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: tag validator for VoiceStudio scripts`

### Tarea 3: Cliente de la API de VoiceStudio

**Files:**
- Modify: `asistente/voicestudio.py`
- Test: `tests/test_voicestudio_api.py`

**Interfaces:**
- Consumes: `Motor`, `motor_de_caps`, `MOTORES_ESTATICOS` (Tarea 1).
- Produces: `class NoDisponible(Exception)`; `class Api` con `__init__(self, base: str = "http://127.0.0.1:3900", pedir: Callable[[str, str, bytes | None, dict], tuple[int, bytes]] | None = None)` (`pedir(metodo, ruta, cuerpo, cabeceras)`; por defecto urllib, timeout 30 s, y `URLError` → `NoDisponible`) y métodos:
  - `motores() -> tuple[str, dict[str, Motor]]` (activo, disponibles) de `GET /engines/tts` (`active`, `backends[].available`, `expression_caps`).
  - `importar(ruta: Path) -> str` → `POST /audiobook/import` multipart campo `file`; devuelve `text`.
  - `plan(texto: str) -> dict` → `POST /audiobook/plan` `{"text": ...}`.
  - `perfiles() -> dict[str, str]` nombre → id, de `GET /profiles` (solo `id` y `name`; no guardar nada más).
  - `renderizar(texto: str, voice_map: dict[str, str], opciones: dict) -> Iterator[dict]` → `POST /audiobook` con `{"text", "voice_map", **opciones}`; parsea el SSE (`data: {...}`) y produce los eventos (`started`, `progress`, `chapter`, `chapter_error`, `done` con `output`, `error`). Sin timeout de lectura.
  - `trabajos() -> list[dict]` → `GET /audiobook/jobs` (`jobs`); `reanudar(job_id: str) -> Iterator[dict]` → `POST /audiobook/resume/{id}`.
- Also: `motor_para(id: str, api: Api | None) -> Motor` — de la API si responde, si no `MOTORES_ESTATICOS[id]`.

- [ ] **Step 1: Tests** con un `pedir` falso que registra llamadas y devuelve respuestas grabadas: `test_motores_activo_y_disponibles` (solo `available: true`), `test_importar_multipart` (cabecera `multipart/form-data; boundary=` y nombre de archivo en el cuerpo), `test_plan_envia_texto`, `test_perfiles_nombre_a_id`, `test_renderizar_parsea_sse` (tres líneas `data:` → tres dicts, termina en `done`), `test_no_disponible` (`pedir` lanza `NoDisponible` → se propaga), `test_motor_para_sin_api_usa_estatico`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implementar.** `renderizar` y `reanudar` necesitan leer en streaming: el `pedir` por defecto devuelve el cuerpo entero, así que añade `abrir_flujo: Callable[[str, str, bytes, dict], Iterable[bytes]] | None` al constructor para el SSE (por defecto `urllib` línea a línea) y úsalo en los tests igual que `pedir`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: VoiceStudio local API client`

### Tarea 4: Modelo local y juegos

**Files:**
- Create: `asistente/llm_local.py`
- Modify: `asistente/juego.py` (añadir `hay_juego_ahora()`), `asistente/aviso_juego.py` (usarla en `_hay_juego`)
- Test: `tests/test_llm_local.py`

**Interfaces:**
- Produces: `juego.hay_juego_ahora() -> bool` (el cuerpo actual de `aviso_juego._hay_juego`); `llm_local.llamar(modelo: str, mensajes: list[dict], *, num_ctx: int, temperatura: float = 0.8, pedir=None) -> str` (`POST /api/chat`, `stream: false`, `think: false`, `options: {num_ctx, temperature}`, timeout 3600 s; quita `<think>…</think>`; respuesta vacía → `ValueError`); `llm_local.descargar(modelo: str, pedir=None) -> None` (`keep_alive: 0`); `class JuegoAbierto(Exception)`; `llm_local.esperar_sin_juego(hay_juego: Callable[[], bool], *, esperar: bool, pausa_s: int = 300, dormir=time.sleep) -> None` (si hay juego y `esperar` es False → `JuegoAbierto`; si es True, duerme hasta que no lo haya).

- [ ] **Step 1: Tests**: `test_llamar_cuerpo` (comprueba `think` false y `num_ctx`), `test_llamar_quita_think`, `test_llamar_vacio_falla`, `test_descargar_keep_alive_0`, `test_esperar_sin_juego_lanza`, `test_esperar_sin_juego_espera` (`hay_juego` devuelve True, True, False → `dormir` llamado dos veces). Los tests existentes de `aviso_juego` siguen pasando.
- [ ] **Step 2: Run** `... -m pytest tests/test_llm_local.py tests/test_aviso_juego.py -v` → FAIL los nuevos.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Run** `... -m pytest -q` → todo PASS.
- [ ] **Step 5: Commit** `feat: local Ollama client with game guard`

### Tarea 5: Proyecto en disco y config

**Files:**
- Create: `asistente/guiones/__init__.py`, `asistente/guiones/proyecto.py`, `config/guiones.json`
- Test: `tests/test_guiones_proyecto.py`

**Interfaces:**
- Produces: `cargar_config_guiones() -> dict`; `slug(texto: str) -> str` (minúsculas, sin tildes, guiones); `contar_palabras(t: str) -> int`; `dividir_capitulos(script: str) -> list[tuple[str, str]]` (corta en líneas `# `; ignora texto previo vacío; texto previo no vacío → capítulo «Prólogo»); `class Proyecto` con `crear(tipo: str, nombre: str, datos: dict) -> Proyecto` (classmethod; error si ya existe), `abrir(clave: str) -> Proyecto` (classmethod; `clave` = `"<tipo>-<slug>"`), `carpeta: Path`, `datos: dict`, `guardar()`, `ruta(sub: str, n: int, ext: str = "md") -> Path` (`<carpeta>/<sub>/<NN>.<ext>`), `escribir(ruta: Path, texto: str)` (atómica: tmp + `os.replace`), `hecho(ruta: Path) -> bool` (existe y no está vacío).
- `config/guiones.json`: `{"modelo": "hf.co/huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF:Q4_K_M", "modelo_rapido": "defiant-fable-uncensored:9b-q6_K", "num_ctx": 32768, "voicestudio": "http://127.0.0.1:3900", "factor_longitud": 0.6, "max_palabras_llamada": 2500, "max_palabras_trozo": 6000, "render": {"line_gap_ms": 250, "paragraph_gap_ms": 350, "trim_edges": true, "format": "m4b"}}`

- [ ] **Step 1: Tests**: `test_slug` (`"Él Gran Libro!"` → `"el-gran-libro"`), `test_dividir_capitulos` (prólogo, dos capítulos, títulos sin `# `), `test_crear_y_abrir` (en `estado/guiones/parodia-x/` bajo el `ASISTENTE_ESTADO` del test), `test_crear_duplicado_falla`, `test_escritura_atomica` (no deja `.tmp`), `test_hecho_vacio_es_false`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: script project storage and config`

### Tarea 6: Parodia — preparar, resumir, biblia

**Files:**
- Create: `asistente/guiones/prompts.py`, `asistente/guiones/parodia.py`
- Test: `tests/test_guiones_parodia.py`

**Interfaces:**
- Consumes: `Proyecto`, `dividir_capitulos`, `contar_palabras` (T5); `Api.importar` (T3).
- `Modelo = Callable[[list[dict]], str]` (en producción, `functools.partial(llm_local.llamar, modelo, num_ctx=...)` envuelto con `esperar_sin_juego`).
- Produces:
  - `preparar(p: Proyecto, libro: Path, api: Api | None) -> list[dict]` → escribe `capitulos/NN.txt`; devuelve `[{"n", "titulo", "palabras"}]` y lo guarda en `p.datos["capitulos"]`. `.epub/.pdf` requieren `api` (si es None → `NoDisponible`); `.txt/.md` usan `api` si la hay y, si no, `dividir_capitulos` sobre el texto con `# ` insertado ante líneas que empiezan por `Chapter|Capítulo|CHAPTER|CAPÍTULO` + número.
  - `trozos(texto: str, max_palabras: int) -> list[str]` por párrafos (un párrafo gigante se corta por frases).
  - `resumir(p, modelo: Modelo, rehacer: set[int] = frozenset()) -> int` (capítulos hechos) → `resumenes/NN.md`; un trozo = una llamada; varios = una llamada por trozo + una de fusión.
  - `biblia(p, modelo: Modelo, indicaciones: str = "") -> str` → `biblia.md`; `voces_de_biblia(texto: str) -> list[str]`: nombres de la sección `## Reparto`, líneas `- Nombre: nota`; siempre incluye `Narrador`.
  - `prompts.resumen(texto, n, titulo)`, `prompts.fusion(parciales, n, titulo)`, `prompts.biblia(resumenes, personaje: dict, persona_real: bool, indicaciones)` → `list[dict]`. `personaje` = `{"nombre", "rasgos", "sustituye"}`. Resumen en español, 300-600 palabras: hechos, personajes, tono, momentos parodiables. La biblia exige las secciones `## Premisa`, `## Personajes` (original → parodia), `## Protagonista`, `## Chistes recurrentes`, `## Reparto`.

- [ ] **Step 1: Tests** con un modelo falso que registra los mensajes: `test_preparar_txt_sin_api`, `test_preparar_epub_sin_api_falla`, `test_trozos_respeta_maximo`, `test_resumir_capitulo_largo_trocea_y_fusiona` (con `max_palabras_trozo` pequeño: N+1 llamadas y ningún mensaje supera el máximo), `test_resumir_salta_hechos` (segunda ejecución: 0 llamadas), `test_resumir_rehacer`, `test_biblia_persona_real_incluye_regla` (y con `persona_real` false no aparece), `test_voces_de_biblia`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: parody prepare, summarize and bible steps`

### Tarea 7: Parodia — parodiar, unir, renderizar

**Files:**
- Modify: `asistente/guiones/parodia.py`, `asistente/guiones/prompts.py`
- Test: `tests/test_guiones_parodia.py`

**Interfaces:**
- Consumes: `validar`, `instrucciones_estilo`, `reacciones_para_prompt`, `Motor` (T1-T2); `Api.plan/perfiles/motores/renderizar` (T3); `voces_de_biblia` (T6); `llm_local.descargar` (T4).
- Produces:
  - `objetivo_palabras(palabras_original: int, factor: float) -> int` = `max(300, round(palabras_original * factor))`.
  - `parodiar(p, modelo: Modelo, motor: Motor, rehacer: set[int] = frozenset()) -> list[str]` (avisos) → por capítulo: partes = `ceil(objetivo / max_palabras_llamada)`; cada llamada recibe biblia + resumen del capítulo + `recaps/(NN-1).md` + estilo del motor + objetivo de la parte (+ las últimas 300 palabras de la parte anterior si hay varias). Junta las partes, pasa `validar` con `voces_de_biblia`, escribe `guion/NN.md` y luego `recaps/NN.md` (una llamada más: 5-10 líneas). Avisos acumulados en `p.datos["avisos"]`.
  - `prompts.parodia(...)`, `prompts.recap(guion)`. El prompt de parodia: texto original y nuevo (no traducir ni copiar frases), empieza por `# NN. Título`, una línea por intervención con `[voice:Nombre]` del reparto, la regla de persona real si aplica.
  - `unir(p, api: Api | None) -> dict` → `guion-final.md` (capítulos en orden, separados por línea en blanco) + `reparto.md` (sección Reparto de la biblia); si hay `api`, `api.plan(texto)` y compara nº de capítulos; devuelve `{"capitulos", "avisos", "ruta"}`.
  - `renderizar(p, api: Api, motor_id: str, opciones: dict, modelo_ollama: str) -> Iterator[dict]`: si `api.motores()[0] != motor_id` → `MotorDistinto` (excepción nueva); construye `voice_map` con `api.perfiles()` (falta alguna voz del reparto → `ValueError` que las nombra); `descargar(modelo_ollama)`; devuelve los eventos de `api.renderizar`. Guarda `job_id` del evento `started` en `p.datos`.

- [ ] **Step 1: Tests**: `test_objetivo_palabras` (1000 → 600; 100 → 300), `test_parodiar_dos_partes` (objetivo > `max_palabras_llamada` → 2 llamadas de escritura + 1 de recap), `test_parodiar_usa_recap_anterior`, `test_parodiar_limpia_etiquetas` (el modelo devuelve `[susurra]` → no está en `guion/NN.md` y hay aviso), `test_unir_orden_y_plan`, `test_renderizar_motor_distinto`, `test_renderizar_falta_voz`, `test_renderizar_descarga_ollama_antes`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: parody writing, assembly and render`

### Tarea 8: CLI y skill

**Files:**
- Create: `asistente/guiones/__main__.py`, `skills/guiones-voicestudio/SKILL.md`
- Test: `tests/test_guiones_cli.py`

**Interfaces:**
- Consumes: todo lo anterior.
- Produces la CLI `python -m asistente.guiones`:
  - `motores` → `{"activo", "motores": [{"id", "emocion", "reacciones"}]}` (usa estáticos y `"voicestudio": false` si la API no responde).
  - `parodia nuevo --libro RUTA --nombre N --rasgos TXT --sustituye TXT --persona-real|--ficticio --motor ID [--modelo M]` → crea proyecto, devuelve `{"proyecto": clave}`.
  - `parodia preparar|resumir|biblia|parodiar|unir|renderizar --proyecto CLAVE [--rehacer 3,5] [--indicaciones TXT] [--sin-esperar]`.
  - `--sin-esperar`: con juego abierto sale con 20 en vez de esperar.
  - `renderizar` imprime una línea JSON por evento de progreso y al final `{"salida": output}`.
  - Errores: `JuegoAbierto`/`MotorDistinto` → 20; `NoDisponible` → 21 con «VoiceStudio no responde: ábrelo»; `URLError` de Ollama → 21 con «Ollama no responde»; `ValueError` → 21 con su mensaje. Nunca una traza.

- [ ] **Step 1: Tests** (con `monkeypatch` de `Api` y `llm_local.llamar`): `test_cli_motores_sin_api`, `test_cli_nuevo_y_preparar_txt`, `test_cli_ollama_apagado_21`, `test_cli_juego_sin_esperar_20`, `test_cli_motor_distinto_20`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implementar la CLI.**
- [ ] **Step 4: Escribir `SKILL.md`** con el frontmatter de las otras skills (`name`, `description`, `version: 1.0.0`, `platforms: [windows]`, `metadata.hermes.tags`). Contenido:
  - Preguntas iniciales en un solo mensaje: tipo de guion (en este plan solo «parodia de libro»; los demás «próximamente»), ruta del libro, personaje (nombre, rasgos, a quién sustituye), ¿persona real?, motor (lista de `motores`), modelo (por defecto el de la config; ofrecer el rápido).
  - Flujo del diseño: `nuevo` → `preparar` (enseñar capítulos y esperar confirmación) → `resumir` → `biblia` (enseñar y esperar aprobación; cambios con `--indicaciones` o editando `biblia.md`) → `parodiar` → `unir` (enseñar avisos y reparto) → pedir al usuario que cree en VoiceStudio una voz por nombre del reparto y ponga activo el motor elegido → `renderizar`.
  - `resumir`, `parodiar` y `renderizar` se lanzan con la herramienta terminal con `background=true` y `notify_on_complete=true` (comprobado en `tools/terminal_tool.py` de Hermes); no esperar en primer plano.
  - Comandos con `PY = E:\asistente-hermes\.venv\Scripts\python.exe` y directorio de trabajo `E:\asistente-hermes`; códigos 0/20/21 y qué decir en cada caso; no leer el libro ni los capítulos (solo las salidas JSON, `biblia.md`, `reparto.md` y avisos).
- [ ] **Step 5: Run** `.venv\Scripts\python.exe -m pytest -q` → todo PASS.
- [ ] **Step 6: Aplicar y prueba real corta.** `powershell -File scripts\aplicar.ps1`; crear un `.txt` de prueba con dos capítulos cortos (texto inventado, en `estado/`) y lanzar a mano `nuevo` → `unir` con `--modelo defiant-fable-uncensored:9b-q6_K`. Esperado: `guion-final.md` con dos `# `, `unir` sin avisos de etiquetas desconocidas y `POST /audiobook/plan` con 2 capítulos. No renderizar en la prueba.
- [ ] **Step 7: Commit** `feat: guiones CLI and Hermes skill`

## Planes siguientes (fuera de este)

- **Plan 2 — Audiolibro fiel:** paso `marcar` sin cambiar palabras (validador de texto idéntico), traducción opcional, reparto por personajes con diálogo. Reutiliza `preparar`, `unir`, `renderizar`.
- **Plan 3 — Discurso y presentación:** entrada de texto propio (solo marcado + diff de correcciones) o notas/tema (redacción); presentación con un capítulo por diapositiva y `guion-diapositivas.md`.
