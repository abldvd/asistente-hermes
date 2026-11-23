# Skill `guiones-voicestudio`: guiones expresivos para VoiceStudio (parodia de libro, discurso, presentación)

Fecha: 23-nov-2026. Estado: aprobado (23-nov-2026).

## Intención

Hermes escribe guiones listos para VoiceStudio que aprovechan su guía de expresividad, y los manda generar. Hay tres tipos de guion sobre una base común:

- **Parodia de libro**: el caso que motivó la skill (detallado abajo).
- **Discurso**: un orador, una pieza continua.
- **Presentación**: narración por diapositiva.
- **Audiolibro fiel**: un libro tal cual, sin parodia, con voces por personaje y expresividad.


El usuario quiere convertir un libro cualquiera en un audiolibro paródico para VoiceStudio, con un personaje que él propone (normalmente un amigo) como protagonista. Hermes recibe el libro, lo resume capítulo a capítulo y escribe una parodia original capítulo a capítulo, en un guion que VoiceStudio puede renderizar directamente en su pestaña Audiobook. Es para uso privado y por diversión, y debe servir para cualquier libro, no solo para uno concreto.

## Base común (`asistente/voicestudio.py`)

- Perfiles de motor y lectura de `GET /engines/tts` (sección «Motores y etiquetas»).
- Validador de etiquetas (sección «Validador»).
- Cliente de la API local: `/audiobook/import`, `/audiobook/plan`, `/audiobook`, jobs y resume.
- Prompt de estilo expresivo derivado de la guía: puntuación, `[pause]` antes de remates o ideas clave, `[emphasis]` en las palabras importantes, `[slow]` en cifras y conclusiones, una emoción por línea, solo las etiquetas del motor elegido.
- Detección de juegos y liberación de la GPU antes de renderizar.

La skill es una sola: primero pregunta el tipo de guion y el motor, y luego sigue el flujo del tipo. *(Decisión del asistente: una skill con tipos en vez de varias skills, para que la base se mantenga en un sitio.)*

## Discurso y presentación

Entrada (decisión del usuario, las dos vías):

- **Texto propio**: Hermes no cambia las palabras; solo añade las marcas de expresividad y corrige lo que VoiceStudio leería mal (números, siglas, símbolos). Muestra un diff de lo cambiado aparte de las etiquetas.
- **Notas o tema**: Hermes redacta el texto, ciñéndose a las notas o inventando lo que haga falta según lo pida el usuario. Pregunta tono, público, duración aproximada (≈ 140 palabras por minuto) e idioma.

Salida:

- **Discurso**: `# Título` único, una sola voz, párrafos cortos.
- **Presentación**: un capítulo por diapositiva (`# Diapositiva N: título`), de modo que VoiceStudio genera un audio por diapositiva, fácil de sincronizar con las diapositivas; además un `guion-diapositivas.md` con el título y 3-5 viñetas sugeridas por diapositiva. *(Decisión del asistente; el usuario no ha dicho qué espera además del audio.)* Si el usuario pasa un `.pptx` o `.pdf` de diapositivas, se narra en ese orden.

Ambos son cortos: una o dos llamadas al modelo, sin la cadena de resúmenes. Para modos de entrada de texto propio, una sola llamada de marcado más el validador.

Proyectos en `estado/guiones/<tipo>-<slug>/` (la parodia también, en vez de `estado/parodias/`).

## Audiolibro fiel

Reutiliza las piezas de la parodia sin reescribir el texto:

1. `preparar`: igual que en la parodia (`/audiobook/import` o lectura propia).
2. `marcar`: una llamada por capítulo (por trozos si es largo) que **no cambia ninguna palabra**: atribuye los diálogos a voces con `[voice:]`, deja la narración al narrador y añade solo las marcas del motor elegido (pausas, énfasis, `[emotion:]` en IndexTTS2). El validador comprueba que el texto sin etiquetas es idéntico al original del capítulo; si no, rehace el trozo o deja ese trozo sin marcar y lo avisa.
3. Reparto: lista de personajes con diálogo detectados en todo el libro y una nota de voz por personaje; el usuario decide cuáles tienen voz propia y cuáles van al narrador.
4. `unir` + `/audiobook/plan` y `renderizar`, como en la parodia.

Idioma: el del original; traducir es opcional (una llamada más por trozo, antes de `marcar`, y entonces la comprobación de texto idéntico se hace contra la traducción).

## Parodia de libro

## Objetivos

- Funciona con cualquier libro (`.epub`, `.txt`, `.pdf`) en cualquier idioma; la salida está en español.
- Todo en local: modelos de Ollama, sin Claude ni OpenRouter.
- Cada capítulo se procesa en una llamada aislada con el contexto limpio; el libro nunca pasa por el contexto de Hermes.
- Pregunta al usuario qué motor de VoiceStudio va a usar y ajusta las etiquetas a ese motor.
- El guion final se puede pegar o cargar en VoiceStudio sin retoques: ninguna etiqueta que el motor lea en voz alta.
- Se puede interrumpir y retomar (el proceso dura horas).

## No objetivos

- No crea las voces en VoiceStudio (eso lo hace el usuario con sus clips de referencia).
- No traduce el libro ni copia sus frases: los resúmenes son la única entrada de la parodia.
- No crea las voces en VoiceStudio; solo propone el reparto.

## Anti-objetivos (fallaría aunque funcionase)

- Que el guion contenga etiquetas que el motor no conoce: se leerían en voz alta.
- Que se pierda la continuidad entre capítulos (personajes que cambian de nombre, chistes recurrentes olvidados).
- Que cargue el modelo en la GPU mientras el usuario juega.

## Contenido

Sin límites de tono ni de temas: el modelo resume y parodia con libertad (humor adulto, crudo, absurdo). **Una regla fija:** si el protagonista es una persona real (la skill lo pregunta), la parodia no incluye escenas sexuales explícitas con esa persona; el humor picante y las insinuaciones sí, y las escenas se resuelven con un gag. Es decisión del asistente que diseñó la skill, no una preferencia del usuario.

## Enfoques considerados

> **Cambio (23-nov, tras aprobar):** el usuario quiere una skill que ejecute el propio Hermes desde el chat, no un programa. Se implementa como `skills/guiones-voicestudio/` (SKILL.md + `references/` + dos scripts pequeños: `llamar.py`, una llamada aislada a Ollama por capítulo, y `vs.py`, ayudante de la API de VoiceStudio y validador). Hermes coordina los pasos; el plan de Python (`asistente.guiones`) queda descartado.


1. **Script de Python con una llamada a Ollama por capítulo** (*elegido*). Mismo patrón que `correo_auto`: `python -m asistente.guiones parodia` hace todo el trabajo pesado; la skill solo explica a Hermes cómo lanzarlo, cuándo preguntar y cómo informar. Robusto, retomable, sin tocar la configuración de Hermes.
2. **Hermes coordina con `delegate_task` contra Ollama.** Descartado: `delegation.provider` es global (hoy Claude) y el hook `tope_delegacion` contaría cada capítulo como una llamada a Claude; además el modelo principal tendría que encadenar más de 50 llamadas a herramientas.
3. **Hermes lee los capítulos él mismo.** Descartado por el usuario: llena el contexto.

## Diseño

### Flujo de la skill (lo que hace Hermes)

1. Pregunta, en un solo mensaje: ruta del libro; nombre y rasgos del personaje propuesto (forma de ser, manías, frases típicas); a qué personaje del libro sustituye (o «lo decides tú»); si es una persona real; **motor de VoiceStudio** (lista de motores disponibles, ver abajo); modelo de Ollama (por defecto el de la configuración).
2. Lanza `preparar` y enseña la lista de capítulos detectados (número, título, palabras). El usuario confirma o corrige.
3. Lanza `resumir` en segundo plano y avisa al terminar.
4. Lanza `biblia` y enseña la biblia de la parodia. El usuario la aprueba o pide cambios (se puede editar el archivo a mano o relanzar con indicaciones).
5. Lanza `parodiar` en segundo plano y avisa al terminar, con los avisos del validador.
6. Lanza `unir` y da la ruta del guion final y del reparto de voces.

### Subcomandos de `python -m asistente.guiones parodia`

Todos trabajan sobre una carpeta de proyecto `estado/guiones/parodia-<slug>/` (fuera de git) con `proyecto.json` (respuestas del paso 1 y progreso). Cada paso salta lo que ya existe; `--rehacer N` repite un capítulo.

| Paso | Entrada | Salida | Llamadas al modelo |
|---|---|---|---|
| `preparar` | libro | `capitulos/NN.txt` + lista | ninguna |
| `resumir` | `capitulos/NN.txt` | `resumenes/NN.md` (300-600 palabras, en español: hechos, personajes, tono, momentos parodiables) | 1 por capítulo; si no cabe en el contexto, por trozos y una de fusión |
| `biblia` | todos los resúmenes + datos del personaje | `biblia.md`: premisa, mapa de personajes (original → parodia), ficha del protagonista, chistes recurrentes, reparto de voces con nombres para `[voice:]` y una nota de actuación por voz | 1 |
| `parodiar` | `biblia.md` + resumen del capítulo + recapitulación del capítulo de parodia anterior | `guion/NN.md` y `recaps/NN.md` (5-10 líneas de lo que pasó en la parodia) | 1-2 por capítulo |

**Estructura y longitud (decisión del usuario):** un capítulo de parodia por cada capítulo del libro, misma numeración. Sin tamaño fijo: la longitud sigue a la del original, pero el prompt pide condensar algo (orientativo: entre la mitad y dos tercios del original en palabras). Si el objetivo no cabe en una llamada, el capítulo se escribe en dos partes; la segunda recibe el final de la primera.
| `unir` | `guion/*.md` | `guion-final.md` + `reparto.md`; comprueba el guion con `POST /audiobook/plan` | ninguna |
| `renderizar` | `guion-final.md` + mapa voz→perfil | audiolibro vía `POST /audiobook`, seguimiento con `GET /audiobook/jobs`, retomar con `POST /audiobook/resume/{id}` | ninguna |

**Render en VoiceStudio (decisión del usuario: automático).** API local en `127.0.0.1:3900` (autenticación: ver `require_consumer_reads_admin_writes`, a comprobar). `renderizar` solo se lanza cuando el usuario confirma que ha creado las voces del reparto; antes libera la GPU (descarga el modelo de Ollama con `keep_alive: 0`) porque ambos no caben a la vez en 12 GB. Respeta también la detección de juegos.

Códigos de salida como el resto del proyecto: 0 ok, 20 denegado (p. ej. hay un juego abierto), 21 error.

### Motores y etiquetas

Un perfil por motor en `config/parodia.json`. Si la API local de VoiceStudio responde, la lista de motores y sus etiquetas se leen de `GET /engines/tts` (`expression_caps`: `emotion` = graded/direction/none y `tags`); si no, se usan los perfiles estáticos. Perfiles iniciales (según `docs/expressive-speech.md` de VoiceStudio v0.5.8):

- **Comunes a todos:** `# Título` (capítulo), `[voice:Nombre]`, `[pause]` / `[pause 800ms]` (≤ 10 s), `[slow]…[/slow]`, `[fast]…[/fast]`, `[emphasis]…[/emphasis]`.
- **OmniVoice (por defecto):** además `[laughter]` y `[sigh]`. Sin `[emotion:]`.
- **IndexTTS2** (instalado en `E:/VoiceStudio/engines/indextts2/index-tts-2.5/`; el parser longform de Audiobook sí interpreta `[emotion:]` y nunca lo lee en voz alta): además `[emotion:TEXTO]` al principio de línea o frase (se reduce a 8 emociones: happy, angry, sad, afraid, disgusted, melancholic, surprised, calm; escribirlas en inglés). Etiquetas de reacción: las que declare su `expression_caps` (el usuario está instalando IndexTTS 2.5; comprobar).

El prompt de `parodiar` recibe solo las etiquetas del motor elegido, más consejos de la guía: la puntuación (puntos suspensivos, guiones, exclamaciones) da expresividad en todos los motores; `[pause]` antes de los remates; una emoción por línea, no a media frase.

### Validador (después de cada capítulo)

- Quita toda etiqueta `[…]` que no esté en el perfil del motor y lo apunta como aviso.
- Comprueba que cada `[voice:X]` está en el reparto de la biblia; si no, aviso.
- Comprueba que el capítulo empieza por `# ` con su título y que no hay `#` sueltos dentro.
- Si `[emotion:]` es de más de 200 caracteres o contiene corchetes, lo recorta.

### Juegos

Antes de cada llamada al modelo comprueba si hay un juego abierto con la misma detección que `aviso_juego`/`vigia`. Si lo hay, guarda el progreso y espera (o sale con código 20 si se lanzó sin espera) en vez de cargar el modelo en la GPU.

### Modelo

Por defecto `hf.co/huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF:Q4_K_M` (el usuario prefiere calidad aunque sea más lento); alternativa rápida `defiant-fable-uncensored:9b-q6_K`. Configurable en `config/parodia.json` y por proyecto. `num_ctx` explícito en cada llamada.

### Repo público

El repo es público: el código, la skill y este documento no nombran libros, personas ni contenido concreto. Los proyectos de parodia viven en `estado/`, que no se sube.

## Lo que queda al constructor

- Lectura del libro: preferir `POST /audiobook/import` de VoiceStudio (convierte `.txt/.md/.epub/.pdf` en un guion con `# ` por capítulo) si la API está levantada; si no, librerías propias y heurística de capítulos. *(Decisión del asistente.)*
- Puerto de la API local de VoiceStudio y formato real de `GET /engines/tts`.
- Cómo lanza Hermes un proceso largo en segundo plano y te avisa al terminar (Hermes se está actualizando; comprobar la versión nueva).
- Tamaño de `num_ctx`, troceo de capítulos largos y textos exactos de los prompts.
- Tests con un modelo falso inyectado, como en `correo_auto`.
