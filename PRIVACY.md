# Política de privacidad — Asistente Hermes

Última actualización: 31 de diciembre de 2026.

Asistente Hermes es una aplicación de **uso personal**: la usa únicamente su propietario, con sus propias cuentas de Google. No se ofrece al público ni tiene otros usuarios.

## Datos a los que accede

Con la autorización OAuth del propietario, la aplicación accede a:

- **Gmail** (`gmail.modify`): leer correos para resumirlos, poner y quitar etiquetas, y crear borradores solo si el propietario lo pide. La aplicación **no envía correo**.
- **Google Calendar** (`calendar.events`): consultar eventos y crearlos, moverlos o borrarlos solo tras confirmación del propietario.

## Cómo se usan

- Los datos se procesan **solo en las máquinas de casa del propietario**: un servidor, donde corre el asistente, y un PC con GPU, donde corren los modelos de lenguaje locales. El contenido de correos y eventos no se envía a servicios de inteligencia artificial en la nube.
- OpenRouter, un servicio de modelos de lenguaje en la nube, solo se usa para tareas sin datos privados: nunca recibe correo, calendario ni archivos personales. Cada mensaje necesita permiso expreso del propietario, con dos excepciones:
  - **Resumen de noticias**: si el modelo local no está disponible, se hace sin preguntar con modelos gratuitos de OpenRouter. Se envían las noticias recogidas de fuentes públicas, los titulares de días anteriores y las instrucciones del resumen, que describen en general los intereses del propietario. No se envía nada de su wiki ni de sus cuentas.
  - **Tema «OpenRouter» del chat de Telegram**: escribir en él ya cuenta como permiso. Se envían el mensaje y, como contexto, la pregunta y la respuesta anteriores de ese tema (recortadas). El propietario puede elegir allí un modelo de pago. El filtro previo solo rechaza algunos formatos conocidos de credenciales, los valores de las credenciales guardadas del asistente, las direcciones de correo y las cabeceras de correo. No reconoce contraseñas, otras claves ni datos personales: todo lo que el filtro no detecte sale a OpenRouter.
- Los resultados (resúmenes y sugerencias de eventos) se envían solo al propietario, por un bot privado de Telegram restringido a su cuenta.
- Los tokens de acceso se guardan cifrados en el servidor, fuera del repositorio, y nunca se publican.

## Lo que no se hace

- No se venden, comparten ni ceden datos a terceros.
- No se usan para publicidad ni para entrenar modelos de inteligencia artificial.
- No hay analítica ni seguimiento.

El uso de la información recibida de las APIs de Google cumple la [Política de datos de usuario de los servicios de API de Google](https://developers.google.com/terms/api-services-user-data-policy), incluidos los requisitos de uso limitado.

## Revocar el acceso

El propietario puede revocar el acceso en cualquier momento desde <https://myaccount.google.com/permissions>.

## Contacto

Para cualquier consulta, abre un *issue* en este repositorio.
