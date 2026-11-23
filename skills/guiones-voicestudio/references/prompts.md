# Plantillas de prompt

Rellena lo que va entre {llaves}, guarda el prompt en un archivo y pásaselo a `llamar.py`. Escribe cada prompt **completo**: el modelo no ve nada más.

La línea **[REGLA PERSONA REAL]** se añade solo si el protagonista es una persona real:
> El protagonista es una persona real. Puedes ser picante, absurdo e insinuante, pero sin escenas sexuales explícitas con él: cuando una escena vaya a llegar a eso, córtala con un gag.

## 1. Resumen de capítulo (parodia y audiolibro fiel)

```
Resume en español el capítulo {n} («{titulo}») del libro que viene abajo, en 300-600 palabras.
Incluye: qué pasa, en orden; qué personajes aparecen y cómo se comportan; el tono; y una lista final
"Momentos parodiables" con 3-6 escenas, frases o clichés que se presten a la burla.
No copies frases del original. Solo el resumen, sin introducción.

--- CAPÍTULO ---
{texto del capítulo, o de un trozo de él}
```

Si el capítulo tiene más de 6000 palabras, divídelo en trozos de unas 6000 palabras, cortando por párrafos. Haz un resumen por trozo y luego uno de fusión:
```
Junta estos resúmenes parciales del capítulo {n} («{titulo}») en un único resumen de 300-600 palabras,
con el mismo formato (incluida la lista "Momentos parodiables").
{resúmenes parciales}
```

## 2. Biblia de la parodia

```
Vas a preparar la biblia de una parodia cómica en español del libro resumido abajo.
Protagonista de la parodia: {nombre}. Cómo es: {rasgos}. Sustituye a: {personaje original o "elige tú"}.
{indicaciones extra del usuario, si las hay}
{[REGLA PERSONA REAL], si aplica}

Escribe exactamente estas secciones:
## Premisa (3-4 líneas: el giro cómico de toda la parodia)
## Personajes (una línea por personaje: original → nombre en la parodia: rasgo exagerado)
## Protagonista (ficha de {nombre}: manías, frases típicas, cómo reacciona)
## Chistes recurrentes (5-8, para repetir y escalar a lo largo del libro)
## Reparto (una línea por voz: "- Nombre: cómo suena". La primera es "- Narrador: …")

--- RESÚMENES ---
{todos los resúmenes, con su número}
```

## 3. Capítulo de parodia

```
Escribe el capítulo {n} de una parodia cómica en español para un audiolibro. Texto original:
no traduzcas ni copies frases del libro; parodia sus clichés.
Objetivo: unas {objetivo} palabras (parte {k} de {partes}).
{[REGLA PERSONA REAL], si aplica}

Formato obligatorio:
- {si es la parte 1:} Primera línea: "# {n}. {título cómico}"
- Una intervención por línea, empezando por [voice:Nombre], con un nombre del Reparto.
- Etiquetas permitidas, y ninguna más: {lista de vs.py motores + comunes}.
{bloque "Ritmo y énfasis" de expresividad.md}
{si el motor tiene emoción:} Empieza las líneas con carga emocional con [emotion:X] (en inglés).

--- BIBLIA ---
{biblia.md}
--- LO QUE PASÓ EN EL CAPÍTULO ANTERIOR DE LA PARODIA ---
{recaps/(n-1).md, o "Es el primer capítulo."}
--- RESUMEN DEL CAPÍTULO ORIGINAL {n} ---
{resumenes/NN.md}
{si es la parte 2 o posterior:} --- FINAL DE LA PARTE ANTERIOR (continúa desde aquí, sin repetir) ---
{últimas ~300 palabras}
```

Recapitulación (después de cada capítulo):
```
En 5-10 líneas: qué pasó en este capítulo de la parodia, qué chistes se usaron y cómo quedó cada personaje.
{guion/NN.md}
```

## 4. Audiolibro fiel: marcar un trozo

```
Prepara este texto para un audiolibro. NO cambies, quites ni añadas ninguna palabra ni signo de puntuación.
Solo puedes insertar etiquetas:
- [voice:Nombre] al principio de cada diálogo (nombres del reparto: {reparto}), y [voice:Narrador] al volver a la narración.
  Separa en líneas distintas los diálogos y la narración que los rodea.
- Etiquetas permitidas, y ninguna más: {lista}. Úsalas con moderación.
{si es el primer trozo del capítulo:} La primera línea es "# {titulo}".
--- TEXTO ---
{trozo de unas 2500 palabras}
```
Traducción opcional (antes de marcar): «Traduce al {idioma} este texto literario, fiel al original y natural, sin resumir ni añadir nada. Solo la traducción.»

## 5. Discurso o presentación desde notas

```
Escribe en {idioma} un {discurso|guion de presentación} para leer en voz alta.
Tema / notas: {notas}. {"Cíñete a las notas" | "Puedes inventar y ampliar lo que haga falta"}.
Público: {público}. Tono: {tono}. Duración: {minutos} minutos (unas {minutos × 140} palabras).
{discurso:} Primera línea "# {título}". Párrafos cortos, frases que se digan bien en voz alta.
{presentación:} Un bloque por diapositiva, cada uno empezando por "# Diapositiva {k}: {título}".
  {si hay diapositivas:} Sigue este orden y contenido: {títulos/textos de las diapositivas}.
Etiquetas permitidas, y ninguna más: {lista}.
{bloque "Ritmo y énfasis" de expresividad.md}
Todo con una sola voz: no uses [voice:].
```
Para una presentación, pide además en otra llamada «para cada diapositiva: título y 3-5 viñetas cortas», y guárdalo en `diapositivas.md`.

## 6. Discurso o presentación desde un texto del usuario

```
Prepara este texto para leerlo en voz alta. NO cambies las palabras, salvo para escribir como se dicen
los números, siglas, símbolos y abreviaturas (2026 → dos mil veintiséis). Inserta solo estas etiquetas, con
moderación: {lista}.
{presentación:} Divide en bloques "# Diapositiva {k}: {título}" donde cambie de tema o donde el usuario lo indique.
--- TEXTO ---
{texto}
```
Después, enséñale al usuario las palabras que han cambiado (sin contar las etiquetas).
