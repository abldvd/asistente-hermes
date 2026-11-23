---
name: guiones-voicestudio
description: "Guiones expresivos para VoiceStudio: parodia de un libro con un personaje propuesto, audiolibro fiel de un libro, discurso o presentación (desde un texto del usuario o desde notas). Resume y escribe con un modelo local de Ollama, capítulo a capítulo, y genera el audio en VoiceStudio."
version: 1.0.0
platforms: [windows]
metadata:
  hermes:
    tags: [VoiceStudio, Audiolibro, Guion, Parodia, TTS]
---

# Guiones para VoiceStudio

## Herramientas

- `PY` = `E:\asistente-hermes\.venv\Scripts\python.exe`. Ejecuta siempre con `E:\asistente-hermes` como directorio de trabajo.
- `SKILL` = la carpeta de esta skill (`skill_dir` en `skill_view`).
- `PY SKILL\scripts\llamar.py --modelo M --prompt P.txt --salida S.md [--num-ctx 32768]`: una llamada aislada a Ollama. Cada capítulo va en **su propia llamada**: así el texto del libro no pasa nunca por tu contexto.
- `PY SKILL\scripts\vs.py <subcomando>`: VoiceStudio. Subcomandos: `motores`, `importar`, `validar`, `plan`, `perfiles`, `unir`, `comparar`, `renderizar`, `trabajos`, `reanudar` (el detalle está en la cabecera del script).
- Lee `references/expresividad.md` y `references/prompts.md` con `skill_view` antes de escribir cualquier prompt.
- Códigos de salida de los scripts: 0 ok; 20 denegado (juego abierto, o motor activo distinto): díselo al usuario y espera, no reintentes; 21 error: enséñale el mensaje.

## Reglas

- **No leas los capítulos ni el libro.** Trabaja con rutas. Tú solo lees el índice, los resúmenes cuando hagan falta para la biblia, la biblia, las recapitulaciones y las salidas JSON.
- Proyecto en `E:\asistente-hermes\estado\guiones\<nombre-corto>\`. Guarda en `progreso.json` las respuestas iniciales y el último paso terminado. **Retomar:** si el proyecto ya existe, lee `progreso.json` y continúa; un archivo de salida que ya existe es un paso hecho, salvo que el usuario pida rehacerlo.
- Prompts en `prompts\<paso>-NN.txt` dentro del proyecto. Escribe cada prompt completo: el modelo no ve nada más.
- Después de cada guion o capítulo escrito por el modelo: `vs.py validar --guion F --motor ID --voces "Narrador,..."`. Apunta los avisos en `progreso.json` y resúmelos al final.
- Durante los bucles largos, avisa al usuario cada 5 capítulos con una línea («Capítulo 10/26 hecho»).
- El modelo por defecto para resumir y escribir es `hf.co/huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF:Q4_K_M` (mejor, más lento). El rápido es `defiant-fable-uncensored:9b-q6_K`. Ofrece los dos.
- Contenido: sin límites de tono ni de tema, salvo **una regla**: si el protagonista es una persona real, incluye la [REGLA PERSONA REAL] de `prompts.md` en la biblia y en cada capítulo.

## Paso 0: preguntas (un solo mensaje)

1. Tipo: **parodia de un libro**, **audiolibro fiel**, **discurso** o **presentación**.
2. Motor de VoiceStudio: ejecuta `vs.py motores` y ofrece los disponibles (`activo` es el que está seleccionado ahora en la app).
3. Modelo (por defecto el 27B).
4. Según el tipo:
   - Parodia: ruta del libro; protagonista (nombre, cómo es: manías, frases típicas); a qué personaje sustituye (o «elige tú»); si es una persona real.
   - Audiolibro fiel: ruta del libro; idioma de salida (por defecto el del original).
   - Discurso o presentación: el texto del usuario (pegado o en una ruta) **o** sus notas o tema, y si debes ceñirte a las notas o puedes inventar; además público, tono, duración e idioma. En una presentación, la ruta de las diapositivas si las tiene.

## Parodia de un libro

1. **Dividir:** `vs.py importar --libro RUTA --carpeta PROYECTO`. Enseña el índice (número, título, palabras) y espera la confirmación. Si los capítulos están mal cortados, pide al usuario que te diga dónde y rehaz `indice.json` y `capitulos\` moviendo el texto con la terminal.
2. **Resumir:** para cada `capitulos\NN.txt` → `resumenes\NN.md` (plantilla 1). Con más de 6000 palabras, trocea y fusiona.
3. **Biblia:** plantilla 2 con todos los resúmenes → `biblia.md`. **Enséñasela al usuario y espera su aprobación.** Si pide cambios, rehazla con sus indicaciones (o él la edita a mano).
4. **Escribir:** para cada capítulo, plantilla 3 → `guion\NN.md`.
   - Objetivo de palabras = 0,6 × palabras del original (mínimo 300). Si pasa de 2500, escribe en partes de unas 2500 palabras (`guion\NN-parteK.md`), pasando el final de la parte anterior, y júntalas en `guion\NN.md`.
   - Valida con las voces de la sección Reparto de la biblia.
   - Recapitulación → `recaps\NN.md`. El capítulo siguiente la recibe.
5. **Unir:** `vs.py unir --carpeta PROYECTO\guion --salida PROYECTO\guion-final.md`, luego `vs.py validar` sobre el resultado y `vs.py plan --guion ...`. Comprueba que el número de capítulos coincide con el índice.
6. **Voces:** enseña el reparto (nombre y cómo suena) y los consejos de `expresividad.md`. Pide al usuario que cree en VoiceStudio una voz con **exactamente** cada nombre y que deje activo el motor elegido. `vs.py perfiles` te dice cuáles faltan.
7. **Generar el audio**, cuando el usuario lo confirme:
   - `PY SKILL\scripts\llamar.py --modelo M --descargar` (libera la GPU: Ollama y VoiceStudio no caben a la vez).
   - `vs.py renderizar --guion PROYECTO\guion-final.md --motor ID`, **con la herramienta terminal en segundo plano** (`background=true`, `notify_on_complete=true`).
   - Al terminar, da la ruta del audio (`salida`). Si se corta, `vs.py trabajos` y `vs.py reanudar --id ...`.

## Audiolibro fiel

1. Dividir, como en la parodia.
2. Reparto: resume los capítulos (plantilla 1) y saca de los resúmenes los personajes con diálogo. Propón cuáles llevan voz propia y cuáles lee el Narrador; espera la confirmación.
3. (Opcional) Traducir, trozo a trozo, → `traducido\NN.txt`.
4. Marcar: cada capítulo, en trozos de unas 2500 palabras cortados por párrafos (plantilla 4) → `guion\NN.md`. Después de cada trozo, `vs.py comparar --original TROZO --marcado SALIDA`. Si no es idéntico, repítelo una vez; si sigue sin serlo, usa el trozo sin marcar con `[voice:Narrador]` al principio y apúntalo como aviso.
5. Unir, voces y generar el audio, como en la parodia (pasos 5 a 7).

## Discurso o presentación

- Desde notas o tema: plantilla 5 → `guion-final.md` (en una presentación, también `diapositivas.md`).
- Desde un texto del usuario: plantilla 6, y después `vs.py comparar` para enseñarle qué palabras han cambiado (solo deberían ser números, siglas y símbolos).
- `vs.py validar` (sin `--voces`) y `vs.py plan`. Enséñale el guion: es corto, así que aquí sí puedes leerlo entero.
- Una sola voz: pídele que elija una de `vs.py perfiles` y renderiza con `--opciones '{"default_voice": "<id>"}'`. El id sale en `vs.py perfiles`. Una presentación sale con un audio por diapositiva (capítulos de VoiceStudio).
