# Spike: Hermes Agent v0.23.6 en contenedor

Spike desechable (6-dic-2026). Veredicto: **SIGUE**, con un punto abierto (Wake-on-LAN desde el clúster) y uno pendiente del usuario (Telegram).

## Instalación (Step 1)
- Base `python:3.12-slim` + `git curl ca-certificates xz-utils procps libatomic1`; usuario no root (uid 1000) `hermes`.
- Se revisó `scripts/install.sh` del tag v0.23.6 antes de ejecutarlo: solo hace `git clone`, descarga un `uv` fijado (0.13.5) y sincroniza dependencias; no hay `curl | sh` ni sudo salvo para `libatomic` en terminal. Se copió el fichero revisado a la imagen (no se descargó en el build).
- Comando: `bash install.sh --channel stable --non-interactive --skip-browser --skip-computer-use`. El canal `stable` resolvió v0.23.6 (hay que revisar que siga siéndolo al construir; `hermes --version` lo confirma).
- `HERMES_HOME` = `~/.hermes` (`/home/hermes/.hermes`); código en `~/.hermes/hermes-agent`; Python 3.14 gestionado por Hermes dentro de `~/.hermes/tools`, aunque la imagen base sea 3.12.
- Tamaño: la imagen ronda 4.57GB; `~/.hermes` pesa unos 2,9 GB (entornos, TUI y web UI compilados). El repo trae además un `Dockerfile` oficial (Debian trixie, s6-overlay, volumen de datos en `/opt/data`) que puede servir de base para la imagen definitiva.
- Una llamada a `hermes chat` arranca por su cuenta un proceso `gateway run` en segundo plano; el chat se ejecuta dentro de él. Importa para el entorno (ver CA).

## CA propia y token (Step 2)
Backend de pega: servidor falso compatible con OpenAI tras TLS con una CA generada para la prueba y exigencia de `Authorization: Bearer`.
- `hermes config set model.provider custom`, `model.base_url https://<host>:8443/v1`, `model.default <modelo>`.
- `hermes config set model.api_key <token>` guarda el secreto en `~/.hermes/.env` (`HERMES_MODEL_API_KEY`) y deja en `config.yaml` la referencia `${HERMES_MODEL_API_KEY}`. La cabecera enviada es `Authorization: Bearer <token>` (verificado en el backend).
- Sin CA: falla con `CERTIFICATE_VERIFY_FAILED` y reintenta 3 veces (el turno tarda más de un minuto en rendirse).
- CA, dos vías que funcionan:
  1. **Por proveedor (recomendada)**: entrada en `providers:` de `config.yaml` con el mismo `base_url` y `ssl_ca_cert: <ruta>`; también admite `extra_headers` (probado) y `ssl_verify: false`. Se casa por URL con `model.provider custom`.
  2. `SSL_CERT_FILE`: funciona, pero debe estar en el entorno del proceso `gateway`, no solo del cliente que lanza el chat (primer intento fallido por esto).
- `REQUESTS_CA_BUNDLE` no se probó para el cliente de modelo; la documentación dice que solo lo leen herramientas basadas en `requests`.

## Respuestas del Step 3
- `pre_llm_call` puede cortar el turno: **sí**. Un hook de shell (`hooks.pre_llm_call` en config, JSON por stdin) que imprime `{"action":"block","message":"..."}` termina el turno sin llamada al modelo; el mensaje llega como respuesta. Verificado: respuesta del hook y el backend no recibió ninguna petición de chat. Mismo protocolo que usa `aviso_juego`. Con el gateway hace falta `--accept-hooks` o aprobación la primera vez.
- Responder un mensaje con otro proveedor: **sí**, con `/model <alias|custom:nombre:modelo> --once` (aplica solo al siguiente turno); también alias de modelos definidos por el usuario y `/model reset`. Cambiar el modelo invalida la caché de prompt. La skill que llama a `asistente.openrouter` sigue siendo alternativa.
- Crons `--no-agent`: **siguen existiendo** (`hermes cron create --no-agent --script ...`; el script debe estar en `~/.hermes/scripts/` y su salida es el mensaje).

## Telegram (Step 4)
**Pendiente de probar por el usuario** (no hay bot de prueba). Configuración prevista: crear el bot con BotFather, poner en `~/.hermes/.env` `TELEGRAM_BOT_TOKEN` y `TELEGRAM_ALLOWED_USERS` (ID numérico), y ejecutar `hermes gateway run` en el contenedor. El token va en un Secret de Kubernetes, nunca en el repo.

## Wake-on-LAN desde un pod (Step 5)
- El namespace de pruebas aplica PodSecurity `restricted`: un pod con `runAsNonRoot`, `drop ALL`, `seccompProfile RuntimeDefault` es admisible; **`hostNetwork: true` está prohibido** y no se probó (relajar la política se descartó en el spike).
- Sin `sudo` para `tcpdump`, se usó un receptor UDP en el PC (puerto 40009 en vez de 9). Pod normal: ni el broadcast de la subred ni un envío unicast de control al PC llegaron. El receptor se validó con un contenedor en la red del host (recibe el unicast).
- Conclusión: el broadcast desde la red de pods no sale a la LAN (esperado) y queda sin probar `hostNetwork`, que exigiría un namespace con PodSecurity `privileged`/`baseline` relajado. El unicast del control tampoco llegó, posible filtro del cortafuegos del PC, sin comprobar.
- **Vía que funciona: ninguna demostrada.** Candidatas: (a) pod `hostNetwork` en un namespace dedicado con PodSecurity que lo permita, (b) paquete mágico enviado desde un servicio ya en la LAN con acceso a esa red (el servidor, por SSH), (c) ruta de WoL en el router. Task 15 y 18 deben decidir una antes de depender de WoL.

## RAM (Step 6)
- Contenedor recién arrancado sin gateway: ~40 MiB.
- Con el gateway de Hermes en marcha (reposo): ~310 MiB; tras dos turnos con el backend de pega: ~343 MiB (RSS del proceso del gateway ~343 MB). Pico del cgroup incluyendo la instalación y caché de página: ~595 MiB.
- Referencia para límites: pedir ~512 MiB y limitar ~1 GiB; el modelo real no corre aquí, así que los turnos con herramientas y contexto largo pueden subir algo más.

## Veredicto
**Sigue.** Instalación reproducible, CA y Bearer configurables por proveedor, `pre_llm_call` bloquea, `--once` cubre el cambio de proveedor puntual, los crons `--no-agent` existen y la RAM es modesta. Ajustes para Task 15 y 18: usar `ssl_ca_cert` por proveedor y `api_key` desde Secret; cuidar que el gateway reciba el entorno; resolver WoL antes de apoyarse en él; planear imagen de ~3 GB o partir del Dockerfile oficial. Task 7 (puerta) queda para el usuario.
