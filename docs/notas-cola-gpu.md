# Notas: cola de GPU (spike de la Task 1)

Fecha: 2026-11-24. Sin IPs ni dominios: `<ip-servidor>` es el servidor doméstico, `BAZARR_URL` la base de la API de Bazarr (hasta ahora solo está escrita en `subs-auto.ps1`; la variable de usuario `BAZARR_URL` todavía NO existe, hay que crearla). La clave está en la variable de usuario `BAZARR_API_KEY`.

## Resultado

**Ningún método sin administrador corta una traducción de Lingarr en curso.** Según el briefing, hay que parar y consultar al usuario antes de la Task 4. El único método con opciones reales (b, regla de Firewall) necesita admin y está sin probar.

## Quién llama a Ollama

- Modelo cargado durante la traducción: `gemma4:12b` (runner `llamacpp`, contexto 16384, `llama-server.exe` hijo de `ollama.exe serve`).
- Las peticiones llegan desde `<ip-servidor>` a `<ip-pc>:11434` (conexión ESTABLISHED con `ollama serve`, PID del servidor Ollama). El puerto de origen cambia entre peticiones (Lingarr abre una conexión nueva por lote de líneas), así que no hay una conexión larga única.
- Job de Bazarr: `Translating from EN to ES using Lingarr`, estado `running`.

## Probado

### a) Cancelar desde la API de Bazarr: NO funciona
- `GET {BAZARR_URL}/swagger.json`: `/system/jobs` ofrece GET (listar), DELETE (`id`, "Delete a job from the queue"), PATCH (`queueName` = pending|failed|completed, vaciar cola) y POST (`id`, `action` = force_start|move_top|move_bottom). No hay acción de cancelar un job en ejecución.
- DELETE `system/jobs?id=<job_id>` sobre el job en `running`: respuesta 400 `"Job ID not provided"` (query o cuerpo form), el job siguió `running` y la conexión a Ollama intacta. Solo sirve para jobs `pending`.
- Utilidad residual: `PATCH system/jobs?queueName=pending` vacía los jobs pendientes (evita que arranquen más traducciones al jugar). No probado.

### Variante: descargar el modelo con keep_alive 0 a mitad de petición: NO corta
- `POST http://127.0.0.1:11434/api/generate` con `{"model":"gemma4:12b","keep_alive":0}` respondió al instante `done_reason: unload`, pero el modelo siguió en `/api/ps` y la conexión siguió viva (el unload se aplaza hasta que acaba la petición en curso).
- ~30 s después el runner desapareció (terminó el lote), Lingarr abrió una conexión nueva (otro puerto de origen) y el job siguió `running`: Ollama recargó el modelo y la traducción continuó. Es decir, solo se pierde un lote como mucho, pero no se detiene el trabajo y se reocupa la VRAM. Inútil como corte.

### Variante: matar `llama-server.exe` (runner): NO probada
- El clasificador de permisos del entorno denegó `Stop-Process`; no se intentó eludir. Hipótesis: Ollama devuelve error a Lingarr y Lingarr/Bazarr reintentan (que recarga el modelo), igual que con keep_alive 0. Sin verificar.

### b) Regla de Firewall + tareas elevadas: NO probada (requiere admin)
El usuario debe ejecutar esto una vez en PowerShell como administrador (sustituir `<ip-servidor>`):

```powershell
New-NetFirewallRule -DisplayName 'Cola GPU: bloquear Lingarr' -Direction Inbound -Protocol TCP -LocalPort 11434 -RemoteAddress <ip-servidor> -Action Block -Enabled False -Profile Any

$ps = 'powershell.exe'
$a1 = New-ScheduledTaskAction -Execute $ps -Argument '-NoProfile -WindowStyle Hidden -Command "Enable-NetFirewallRule -DisplayName ''Cola GPU: bloquear Lingarr''"'
$a2 = New-ScheduledTaskAction -Execute $ps -Argument '-NoProfile -WindowStyle Hidden -Command "Disable-NetFirewallRule -DisplayName ''Cola GPU: bloquear Lingarr''"'
$p  = New-ScheduledTaskPrincipal -UserId $env:USERNAME -RunLevel Highest -LogonType Interactive
$s  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'Cola GPU bloquear'   -Action $a1 -Principal $p -Settings $s
Register-ScheduledTask -TaskName 'Cola GPU desbloquear' -Action $a2 -Principal $p -Settings $s
```

Uso desde el usuario normal: `schtasks /run /tn "Cola GPU bloquear"` y `schtasks /run /tn "Cola GPU desbloquear"`.

Puntos a verificar cuando exista (sin comprobar):
1. Una regla de bloqueo de entrada de Windows Firewall normalmente NO tumba conexiones TCP ya establecidas; solo impide nuevas. Como Lingarr abre una conexión por lote, el siguiente lote fallaría, pero el actual (hasta varios minutos) seguiría. Para cortar el actual: combinar con descargar el modelo (`keep_alive: 0`; el unload se aplica al terminar la petición) o matar el runner.
2. Qué hace Lingarr/Bazarr al fallar las peticiones (¿job fallido, reintento infinito, colgado?). Medirlo con una traducción real.
3. Que el bloqueo no afecte a Whisper (puerto 9000, otra regla) ni al uso local (127.0.0.1 no entra por esa regla).
4. Desbloquear siempre al terminar la sesión de juego, y que `subs-auto.ps1` no tire jobs creyendo que están fallando.

## Endpoints de Bazarr (verificados contra swagger.json y datos reales)

- Lanzar búsqueda de subtítulos que faltan: `POST {BAZARR_URL}/system/tasks?taskid=wanted_search_missing_subtitles_movies` y `...taskid=wanted_search_missing_subtitles_series` (cabecera `X-API-KEY`; 204). Otros ids: `update_series`, `update_movies`, `upgrade_subtitles`, `movies_full_scan_subtitles`, `series_full_scan_subtitles`. `GET /system/tasks` lista las tareas con `job_id`, `name` y `job_running` (ya devuelve `True` si la búsqueda de series está corriendo).
- Jobs: `GET /system/jobs?status=pending|running|failed|completed`. Campos: `job_id`, `job_name`, `status`, `progress_value`, `progress_max`, `progress_message`, `last_run_time`. Una traducción de Lingarr aparece como `Translating from EN to ES using Lingarr` (el progress_message es la ruta del .srt origen). La búsqueda de series aparece como `Searching for missing series subtitles`.
- Encolar traducción: `PATCH /subtitles?action=translate&language=<es|en>&type=movie|episode&id=<radarrId|sonarrEpisodeId>&forced=False&hi=<bool>&path=<srt externo>` (o `subtitles_id` si es incrustado), como hace `Send-Translate` en `subs-auto.ps1`.
- Historial: `GET /movies/history?start=0&length=N` y `GET /episodes/history?start=0&length=N` devuelven `{data:[...], total}`. Campos útiles de cada entrada: `provider` (`whisperai` para Whisper), `subs_id` (termina en `_transcribe_ja` o `_translate_<idioma>`), `action` (1 = descargado), `language.code2`, `subtitles_path`, `score`, `description`, `radarrId` / `sonarrEpisodeId` + `sonarrSeriesId`, `blacklisted`.
- Fechas: `parsed_timestamp` es absoluta, formato `MM/dd/yy HH:mm:ss` (hora local de Bazarr, p. ej. `11/24/26 07:27:29`); `timestamp` es relativa ("4 hours ago") y no sirve para filtrar. Para contar resultados de `whisperai` desde una fecha: filtrar `provider -eq 'whisperai'` y `[datetime]::ParseExact(parsed_timestamp,'MM/dd/yy HH:mm:ss',$null) -ge $desde`. El historial viene del más reciente al más antiguo: se puede cortar al pasar de la fecha.

## Notas de entorno

- Scripts `.ps1`: la política de ejecución del usuario bloquea `-File` sin `-ExecutionPolicy Bypass` (las tareas programadas ya lo usan).
- Durante el spike estaba corriendo la tarea de Bazarr `Searching for missing series subtitles` (progreso 106/583) y Whisper escuchaba en :9000; ambos se dejaron intactos.
