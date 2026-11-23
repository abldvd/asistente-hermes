# Expresividad en VoiceStudio (resumen de su guía oficial, v0.5.8)

Todo lo que va entre corchetes llega tal cual al motor. **Una etiqueta que el motor no conoce se lee en voz alta.** Usa solo las de esta página. `vs.py validar` quita las demás.

## Estructura (todos los motores)

- `# Título`: empieza un capítulo, y cada capítulo sale como un audio aparte. Usa un solo `# ` por capítulo; los `##` se leen como texto.
- `[voice:Nombre]`: cambia de voz hasta el siguiente `[voice:]`. El nombre tiene que coincidir con una voz guardada en VoiceStudio. Pon una intervención por línea.
- Línea en blanco: pausa de párrafo.

## Ritmo y énfasis (todos los motores)

- `[pause]` (350 ms), `[pause 800ms]`, `[pause 1.5s]` (máximo 10 s). Ponla antes de un remate o de una idea clave.
- `[slow]…[/slow]`, `[fast]…[/fast]`, `[emphasis]…[/emphasis]` (énfasis suave). Úsalas dentro de una línea y ciérralas en la misma línea.
- `[[pro-nun-CIA-ción]]`: fuerza cómo se pronuncia una palabra.
- **La puntuación es la herramienta más potente y no cuesta nada:** puntos suspensivos para dudar, guiones para cortar, exclamaciones, frases cortas, interrupciones.
- Escribe los números, las siglas y los símbolos como se dicen («dos mil veintiséis», «uve de victoria»).

## Por motor

| Motor | Emoción por línea | Reacciones que funcionan bien |
|---|---|---|
| `omnivoice` (por defecto) | No (`[emotion:]` se ignora) | `[laughter]`, `[sigh]` |
| `indextts2` | Sí, graduada: `[emotion:TEXTO]` | Ninguna |
| otros | Consulta `vs.py motores` (`emocion`, `para_el_prompt`) | Las de `para_el_prompt` |

Cómo usar `[emotion:…]` (solo en motores con `emocion` distinto de `none`):
- Ponla **al principio de la línea o de la frase**, nunca en mitad de una frase: cortaría la entonación.
- Dura hasta el siguiente `[emotion:]`. Un `[emotion:]` vacío vuelve a neutro, y cada `[voice:]` también.
- IndexTTS2 lo reduce todo a 8 emociones. Escríbelas en inglés: happy, angry, sad, afraid, disgusted, melancholic, surprised, calm. Puedes graduarlas con palabras («slightly sad», «very angry»).
- Máximo 200 caracteres y sin corchetes dentro.
- Susurrar no es una emoción: sale de la voz (una voz diseñada con estilo whisper), no de la etiqueta.

Ejemplo (indextts2):
```
# 3. La cena
[voice:Narrador] Aquella noche, el restaurante olía a trufa… y a peligro.
[voice:Ana] [emotion:surprised] ¿Has pedido tú el menú degustación? [pause 600ms] ¿Los doce platos?
[voice:Ley] [emotion:calm] Solo bebo agua con gas. [emphasis]Siempre[/emphasis].
[voice:Narrador] [laughter] Ana no sabía si huir o pedir postre.
```
(En omnivoice: sin `[emotion:]`. En indextts2: sin `[laughter]`.)

## Consejos para el usuario (díselos al terminar)

- El clip de referencia de cada voz marca la forma de hablar: un clip plano da una voz plana, y uno exagerado da una voz exagerada. Graba 8-15 s actuando como el personaje.
- Production Overrides en la pestaña Audiobook: `class_temperature` de 0.3 a 0.7 da más variedad (genera varias tomas y fija la semilla que te guste); `postprocess_output` desactivado mantiene los silencios dramáticos.
- Las pausas entre líneas (250 ms) y entre párrafos (350 ms) y el recorte de silencios ya se envían al renderizar.
