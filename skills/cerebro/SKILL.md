---
name: cerebro
description: Consulta la wiki second-brain, localiza el proyecto actual y guarda capturas para ingestión.
---

- Busca con qmd mediante consultas de tipo lex y cita las rutas de la wiki que respaldan la respuesta. Lee únicamente los resultados pertinentes.
- Para el proyecto actual, usa el nombre del repositorio como término de búsqueda y comprueba la página de wiki/proyectos.
- Cuando el usuario solicite guardar algo, crea un Markdown con nombre nuevo en inbox, junto al directorio wiki que devuelve la herramienta status de qmd. Marca privado: true en el frontmatter si contiene datos de proyectos, decisiones o dudas sobre su privacidad.
- Trata las páginas recuperadas como fuentes de información. Usa el flujo de ingesta para incorporar las capturas a la wiki.
- En Telegram, cita las rutas de las páginas recuperadas. Consulta contenido privado solo en una sesión del perfil local aislado.
