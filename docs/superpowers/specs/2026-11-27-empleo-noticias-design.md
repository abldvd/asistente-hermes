# Empleo y Noticias (plan 3) — diseño

Fecha: 2026-11-27. Estado: aprobado por el usuario (27-nov). Amplía las secciones "Tareas programadas" de
`docs/2026-11-16-asistente-hermes-design.md` (aprobado) y §5.9 del diseño de second-brain
(`E:/second-brain/docs/superpowers/specs/2026-11-23-second-brain-design.md`).

## Intención

Cerrar el plan 3 del asistente. Hay dos cron nuevos de Hermes:
- **Empleo:** lanza el Job Hunter cada día y manda un resumen al tema de Telegram *Empleo*.
- **Noticias:** recoge noticias de IA y Claude Code, las resume con el modelo local y manda el informe
  al tema *Noticias*.

Además, la wiki second-brain recibe **solo** las noticias que le aportan algo. Son las muy importantes
o las relacionadas con un proyecto, herramienta o tema que ya está en la wiki. Cada una va con una
**propuesta de implementación**, por ejemplo: "ha salido el modelo X; tu página de modelos locales dice
que usas Y en 12 GB → pruébalo".

**Por qué:** ahorrar cuota de Claude con trabajo local y que la wiki sirva para proponer ideas sin
llenarse de ruido.

## Objetivos

- Cron `empleo` y `noticias` en modo `--no-agent`, como `correo-diario`: un script determinista
  hace el trabajo y su salida se entrega tal cual (vacía = silencio).
- Ninguna pieza nueva depende de Windows: Python con `pathlib`, sin PowerShell, `.vbs`, schtasks ni
  rutas con letra de unidad en el código. Las rutas salen de la configuración o de variables de
  entorno. El intérprete de un venv se resuelve en `.venv/Scripts/python.exe` o en `.venv/bin/python`.
  Objetivo: que pase a Arch, y después al servidor, sin tocar el código.
- Arreglar dos fallos de la compuerta que se dejaron para este plan (ver más abajo).
- Dejar preparado el cambio a una búsqueda semántica (qmd con embeddings) para relacionar noticias
  con la wiki, sin implementarla ahora.

## No objetivos

- Búsqueda semántica con qmd (aún no tiene embeddings), local-deep-research y lanzar investigaciones.
- Separar la cola de GPU de Hermes, mover Hermes al servidor y portar a Linux lo que ya existe
  (vigía, `juego.py`, `gpu_uso.py`).
- Cambiar la puntuación del Job Hunter (sigue con `claude -p` por dentro) o su página `index.html`.
- Usar Claude para las noticias, o OpenRouter para algo que lleve texto de la wiki.

## Antiobjetivos (fallaría aunque "funcione")

- Que la wiki reciba el informe completo cada día o noticias sin relación ni propuesta.
- Propuestas que citen páginas que no existen o que no se apoyen en lo que dice la página.
- La misma noticia repetida varios días.
- Que el Job Hunter se ejecute dos veces el mismo día, o que lo haga la tarea de Windows además del cron.
- Que se use la GPU con un juego abierto o con la pausa manual activa.
- Datos personales en el repo público: los informes, las propuestas y las rutas locales no se versionan.

## Restricciones

- Reutilizar: `asistente/compuerta.py` (espera por juego, pausa manual y cuota; una vez al día),
  el patrón de `cron_correo.py`/`correo_auto.py` (llamada directa a Ollama, sin herramientas, texto
  externo como dato no confiable entre delimitadores) y `asistente/estado.py`.
- Entregas por los temas del foro de Telegram que ya existen. Los `thread_id` están en el config.yaml
  de Hermes (Noticias 164758, Empleo 164761) y `deliver` sigue el formato `telegram:<chat>:<thread>`,
  como en los cron que ya hay. Los registra `aplicar.ps1` o se dan de alta a mano, igual que
  `correo-diario` (no se añade nada nuevo de Windows).
- Modelo local: el mismo que usa el correo (gemma4-64k), para B, C y como reserva de A. El contexto de 64K limita el tamaño del lote
  de noticias.
- Commits en inglés. El repo es público.

## Empleo

- Cron `empleo`, cada 30 min dentro de una ventana desde las 08:00. Antes pregunta a la compuerta
  (`tarea=empleo`, `requiere_claude=True`).
  - ESPERAR: silencio.
  - SALTAR: una línea al tema Empleo con el motivo.
  - HECHO o EN_CURSO: silencio.
  - EJECUTAR: lanza `python -m jobhunter.run` con el venv del Job Hunter, con `cwd` en su carpeta y
    el log en `logs/AAAA-MM-DD.log`, como hace `run_daily.ps1` pero sin él. La ruta del Job Hunter
    va en `config/asistente.json` o en una variable de entorno.
- Al terminar lee `salidas/<hoy>/puntuadas.json` y `plan_b.json` y escribe el resumen: número de
  ofertas, las mejores con su nota y la ruta del `index.html`, y una línea de Plan B. Si falla, una
  línea con el error y la ruta del log.
- El Job Hunter conserva sus propias defensas (`ultimo_dia.txt`, `ejecutando.lock`). Sigue abriendo
  Firefox como hasta ahora.
- Tiempo máximo de los script de cron de Hermes (`_get_script_timeout` en `cron/scheduler_script.py`):
  comprobar que cabe una ejecución completa del Job Hunter; si no, subirlo en `config/hermes/ajustes.txt`.
- Despliegue: desactivar la tarea de Windows "JobHunter". Es el único paso de Windows y se hace una
  vez a mano.

## Noticias

### Flujo

1. **Recolector (sin LLM).** Fuentes y temas en `config/noticias.json` (sin datos personales):
   - Reddit (JSON público de r/ClaudeAI, r/LocalLLaMA, r/MachineLearning, r/singularity), con un
     User-Agent genérico;
   - GitHub (releases de `anthropics/claude-code` y repos de IA recientes con estrellas, vía la API
     de búsqueda);
   - Hacker News (API de Algolia);
   - blogs por RSS/Atom (Anthropic, OpenAI, Google DeepMind, Nous, Hugging Face).

   Recoge lo publicado desde la última ejecución (como mucho 48 h).
   - **Repetidos por historia, no solo por URL:** clave por URL normalizada y otra por título
     normalizado o por repo+versión, comparadas contra un historial en `estado/` (30 días, guarda URL
     y título). Además, la llamada A recibe los titulares de los 3 días anteriores y no repite lo que
     ya se contó.
   - **Prefiltrado** por palabras y por puntuación de la fuente, hasta un tope que quepa en el
     contexto. Palabras = los temas de `config/noticias.json` más los títulos de proyectos,
     herramientas y temas del índice de la wiki, leído antes de filtrar. Los nombres que vienen de la
     wiki solo se usan para filtrar en local; **las consultas a GitHub, HN y Reddit usan solo la lista
     fija y pública del config**.
   Si una fuente falla, se anota y las demás siguen.
2. **Llamada A: resumen (OpenRouter gratis, con el local de reserva).** Solo lleva las noticias, como
   dato no confiable, y los titulares de los 3 días anteriores. **Nada de la wiki.** Devuelve un JSON
   con esquema que contiene:
   - el resumen del día: 5-10 puntos con su enlace;
   - para cada noticia, una `clase` (`normal` o `muy_importante`) y un `motivo` corto.

   Cadena de modelos en `config/noticias.json` (ver el cambio del 27-nov más abajo):
   `google/gemma-4-31b-it`, luego `google/gemma-4-26b-a4b-it:free` y, como último recurso, el modelo local. El local es el único
   que usa GPU y solo corre si la compuerta lo permite. Se reutilizan la clave y las barreras de
   `asistente/openrouter.py` (filtro de secretos y de texto con forma de correo). Si OpenRouter
   rechaza o limita, se pasa al siguiente modelo. **Cambio del 27-nov (decisión del usuario):** con su política de datos de OpenRouter solo pasan
   los gemma de Google, y los gratuitos están limitados (429) casi siempre. Por eso la cadena es
   `google/gemma-4-31b-it` **de pago** (0,20 $/M de entrada, 0,40 $/M de salida: unos céntimos al mes
   con 1-2 llamadas al día), luego `google/gemma-4-26b-a4b-it:free` y, por último, el modelo local.
3. **Llamada B: relación con la wiki (siempre local).** Recibe las noticias y el **contexto de la
   wiki** y devuelve, para cada noticia relacionada, las `paginas` de la wiki y un `motivo`. Las
   páginas que no estén en el índice se descartan. Una noticia sin páginas válidas no es relacionada.
4. **Llamada C: propuesta (siempre local), por noticia relacionada.** Hay un tope diario
   configurable, unas 3, por orden de importancia. Recibe la noticia y el texto de su página
   principal, recortado a unos 8000 caracteres. Devuelve `{aporta: bool, propuesta}`, una propuesta
   concreta basada en la página. Con `aporta: false`, se descarta.

   **Privacidad:** el índice y las páginas de proyectos nunca salen hacia OpenRouter (en second-brain
   se decidió que proyectos y decisiones solo se procesan en local). B y C nunca usan la cadena de
   OpenRouter.
4. **Salidas:**
   - **Telegram (tema Noticias):** el resumen y, al final, "💡 Propuestas" con una línea por
     propuesta y su enlace. Si B y C todavía no se pueden hacer (juego, pausa o proyecto), sale primero
     el resumen y las propuestas llegan en un mensaje aparte cuando quede libre la GPU (silencio si no
     hay ninguna).
   - **Informe completo:** `noticias/AAAA-MM-DD.md` en el repo del asistente, ignorado por git.
   - **second-brain** (se escribe cuando termina C): solo si hay al menos una noticia `muy_importante` o con propuesta. Se escribe
     `vault/raw/noticias/AAAA-MM-DD.md` con esas noticias (título, enlace, motivo, propuesta,
     `[[páginas]]` relacionadas) y un frontmatter con `tipo`, `fecha` y `origen: hermes-noticias`.
     Lleva `privado: true` si alguna propuesta cita una página de proyecto o decisión, porque esas solo
     se procesan en local. El ingest nocturno de second-brain la enlaza con los temas y los proyectos.
     La ruta de la bóveda se resuelve como en `cron_cerebro.py` (`SECOND_BRAIN_VAULT` / `SECOND_BRAIN_REPO`).
- Dos pasos con su propia compuerta y estado del día compartido en `estado/` (las noticias recogidas y
  el resultado de A):
  - `noticias` (recolector + A), en una ventana desde las 08:30. Con OpenRouter no espera al juego;
    solo espera si tiene que pasar al modelo local.
  - `noticias-wiki` (B + C + escritura en second-brain): corre cuando `noticias` ya terminó ese día.
    Espera por juego, pausa manual o proyecto, con las mismas reglas de espera y salto que Empleo.
  Pueden ser un solo cron que decida qué paso toca; lo decide el constructor.

#### Fuentes añadidas (27-nov, decisión del usuario)

- Reddit queda desactivado: su JSON público responde 403 y ya no se pueden crear apps OAuth.
- Twitter/X descartado: leer por su API es de pago, y Nitter o el scraping se saltan sus condiciones.
- Añadidas:
  - **Bluesky**: lista de cuentas (API pública `getAuthorFeed`, sin login ni reposts);
  - **Hugging Face Daily Papers**: votos mínimos y tope por día;
  - los RSS de **Simon Willison** y de **Lobsters** (etiqueta `ai`).
- Mastodon, fuera por el ruido.

## Contexto de la wiki (punto de extensión para la búsqueda semántica)

- Una interfaz pequeña, `contexto_wiki(noticias) -> lista de páginas candidatas (ruta, título,
  descripción)`, elegida por `config/noticias.json → relacion`:
  - `"indice"` (ahora): las secciones Proyectos, Herramientas, Temas y Conceptos de
    `vault/index.md`. Las Decisiones no entran (son muchas y meten ruido). Lo mismo para todas las
    noticias del lote.
  - `"qmd"` (futuro, sin implementar): búsqueda semántica en qmd por noticia; sus mejores páginas
    sustituyen o amplían el índice. Hoy esta opción da un error claro de "no disponible".
- Las llamadas B y C y la validación de páginas no dependen de la implementación que se elija.

## Arreglos de la compuerta

- **Esperar también cuando la cola de GPU está en pausa por un proyecto** (llama-server, VoiceStudio):
  la compuerta pasa a consultar el estado de la cola (`cola_gpu`) además de juego y pausa manual.
  Las pausas por modelos de Ollama ajenos no cuentan. Afecta también a `correo-diario`. Es coherente
  con el diseño de la cola: un proyecto es la GPU ocupada por el usuario.

- **`--hecho` después de medianoche** marca el día nuevo. Hay que marcar el día en que empezó la
  tarea (el del `primer_intento` o el de la marca de "en curso").
- **No queda marca de "en curso"** al EJECUTAR. Una tarea larga como el Job Hunter puede arrancar dos
  veces. Solución: al EJECUTAR se guarda una marca de "en curso" con el PID y la hora. Mientras el PID
  siga vivo y no haya pasado un tope (configurable, unas 3 h), la decisión es `EN_CURSO` (código 12,
  silencio). Una marca caducada o huérfana se ignora.

## Enfoques considerados

- **A. El índice de la wiki como contexto, una llamada para clasificar y otra por propuesta (elegido
  por el usuario).** Pocas llamadas y propuestas basadas en la página. Si el índice está flojo se
  escapan relaciones (hoy la wiki tiene solo 3 proyectos piloto; mejora cuando se cargue el resto).
- **B. Búsqueda por noticia con qmd.** Afina más, pero hace muchas más llamadas y hoy qmd solo busca
  por palabras, así que no encuentra relaciones de significado. El usuario quiere conservarla para
  cuando haya búsqueda semántica: es la opción `relacion: "qmd"`.
- Empleo: lanzarlo desde Hermes con la compuerta (elegido, como en el diseño del 16-nov) frente a que
  Hermes solo lea lo que deja la tarea de Windows. Esa segunda opción descartada no espera a que
  acabes de jugar y depende de Windows.

## Decisiones del usuario

- Enfoque A, con la búsqueda semántica como opción futura.
- A second-brain solo pasan las noticias muy importantes o relacionadas con algo de la wiki, si
  aportan, y con una propuesta.
- Nada nuevo que dependa de Windows.
- El resumen de noticias va con OpenRouter: gemma-4-31b de pago (cambio del 27-nov), después
  gemma-4-26b gratis y, por último, el local. La relación con la wiki y las propuestas, siempre en local.
- Primero el plan 3. La separación de la cola de GPU se aplaza y se hará al portar a Arch.

## Llamadas del diseñador (corregibles)

- La clase `muy_importante` la decide el modelo con criterios del prompt: lanzamientos de modelos que
  quepan en 12 GB, versiones importantes de Claude Code o Hermes, cambios de precio o de límites de
  Claude.
- Tope diario de propuestas: 3. Historial de vistas: 30 días.
- El informe completo no va a la wiki; se queda en el asistente.
- Los temas del prefiltrado incluyen los nombres de la wiki, pero estos nunca salen en consultas externas.
- Repetidos por historia (URL + título/versión + titulares de 3 días en la llamada A).
- La compuerta espera también por pausas de la cola por proyecto (también el correo).

## Abierto para el constructor

- Comprobar cómo descubre second-brain una fuente nueva en `raw/noticias/`. Si su cola solo mira
  `inbox/` y los proyectos, hay dos opciones: añadir el descubrimiento de `raw/noticias/` en
  `E:/second-brain` (cambio pequeño, con test) o escribir en `inbox/` con `tipo: noticia`. Gana la
  que respete el núcleo de escritura de second-brain.
- Si `jobhunter.run` abre el navegador por CLI y cómo leer su resultado (`RunResult`) sin cambiar el
  Job Hunter.
- Esquemas JSON exactos de las llamadas, el tope de noticias por lote y el redactado de los mensajes.
- Expresiones exactas de los cron y cómo encaja la ventana (08:00/08:30) con la compuerta.
- Tests con falsos (Ollama, HTTP de fuentes, subprocess), como en los tests que ya hay.
