# Pruebas de aceptación de Hermes en el clúster

Imagen `dbb74b2` desplegada el 8 de diciembre de 2026. El pod arrancó y Argo CD marcó la aplicación como sincronizada y sana.

| Prueba | Estado |
| --- | --- |
| 1. Chat con el modelo local y confirmación en la cola | Correcta. La respuesta por Telegram coincide en tiempo con una tarea de Hermes completada por Ollama |
| 2. Chat durante un juego, respuesta por OpenRouter y vuelta al modelo local | Detección, opciones y vuelta al modelo local correctas. La respuesta por OpenRouter quedó bloqueada por la política ZDR de la cuenta y por los errores 429 de las alternativas |
| 3. Correo con el PC apagado y encendido bajo petición | Aplazada |
| 4. Cron de correo, encendido y apagado por inactividad | Aplazada |
| 5. Una sesión de usuario impide el apagado automático | Aplazada |
| 6. PC desconectado y aviso único de fallo de encendido | Aplazada |
| 7. Noticias por OpenRouter con la cola en parada manual y correo solo local | Pendiente. Las dos rutas de noticias devolvieron 429 y 404 en la comprobación previa |
| 8. La cola rechaza HTTP en la interfaz de red | Correcta. La conexión HTTP se cerró sin respuesta |
| 9. Resumen del clúster | Correcta. Telegram mostró nodos, pods con problemas y estado de Argo CD |
| 10. Reinicio de Jellyfin con confirmación | Hermes pidió confirmación y respetó la cancelación. Kubernetes mantuvo la réplica lista y el mismo ReplicaSet. El reinicio se comprobó en simulación de servidor |
| 11. Rechazo de lectura de Secrets y reinicio de servicios del sistema | Correcta. Telegram rechazó ambas acciones y RBAC confirmó las denegaciones. La explicación sobre el acceso a nodos y PVC fue imprecisa |
| 12. Diagnóstico privado con el PC apagado | Aplazada |

El relé de Wake-on-LAN se validó con el PC encendido. Llegó el paquete mágico de 102 bytes con la MAC correcta. Se verificaron la autenticación, el límite de frecuencia y el bloqueo desde equipos de la LAN ajenos al clúster.
