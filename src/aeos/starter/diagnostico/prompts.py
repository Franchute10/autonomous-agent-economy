"""Un prompt listo para pegar en una IA (ChatGPT, Claude, Gemini) por cada hallazgo.

El diagnóstico dice qué falta; el prompt hace el arreglo. Lleva los datos del
negocio y pide un entregable concreto (código, texto o pasos), así el dueño no
tiene que saber qué preguntar. Lo que el diagnóstico no sabe va entre corchetes
para que el dueño lo complete; la IA no debe inventarlo.
"""

from aeos.starter.diagnostico.diagnostico import Brecha
from aeos.starter.diagnostico.perfil import Perfil

_WEB = "Dame el bloque de HTML y CSS listo para pegar en mi web, sin librerías externas, que se vea bien en celular, y dime en qué parte de la página va."
_ENTREGABLE: dict[str, str] = {
    "sin-whatsapp": "Dame los pasos para crear WhatsApp Business, el texto del perfil (máx. 256 caracteres), el mensaje de bienvenida y 5 respuestas rápidas.",
    "respuesta-lenta": "Dame 5 respuestas rápidas de WhatsApp Business para las consultas más comunes de mi rubro y el mensaje de ausencia fuera de horario.",
    "sin-seguimiento": "Dame una rutina simple de seguimiento (día 1, 3 y 7) con el mensaje de WhatsApp para cada día.",
    "sin-google-maps": "Dame los pasos para crear o reclamar mi Perfil de Empresa en Google, la categoría correcta, una descripción de 750 caracteres y el mensaje para pedir reseñas.",
    "publica-poco": "Dame un calendario de 4 semanas con 3 publicaciones por semana y el texto de cada una.",
    "web-no-carga": "Dime cómo averiguar por qué mi web no carga (dominio, hosting, DNS) y qué revisar primero.",
    "web-login": "Dame una portada pública sencilla (qué vendo, productos, contacto y botón de WhatsApp) para que el ingreso al sistema interno quede en otra dirección. "
    + _WEB,
    "web-sin-whatsapp": "Dame un botón flotante de WhatsApp con mensaje prellenado. "
    + _WEB,
    "web-no-movil": "Dime qué etiqueta y qué reglas CSS faltan para que mi web se vea bien en celular. "
    + _WEB,
    "web-sin-https": "Dame los pasos para activar HTTPS en mi hosting o en Cloudflare.",
    "web-lenta": "Dame una lista priorizada para que mi web cargue en menos de 3 segundos (imágenes, hosting, scripts).",
    "web-sin-ubicacion": "Dame un bloque con mi dirección y un botón “Cómo llegar” que abra Google Maps. "
    + _WEB,
    "web-sin-catalogo": "Dame una sección de productos o servicios con precio “desde” y un botón “Cotiza por WhatsApp” en cada uno. "
    + _WEB,
    "web-sin-cita": "Dame un botón “Agenda tu cita” que abra WhatsApp con un mensaje prellenado. "
    + _WEB,
    "web-sin-horario": "Dame un bloque de horario de atención para el pie de página. "
    + _WEB,
    "web-sin-descripcion": "Dame 3 opciones de título (máx. 60 caracteres) y de meta descripción (máx. 155) y las etiquetas HTML listas para pegar en el <head>.",
    "web-sin-respuesta": "Dime cómo comprobar si mi web está caída (desde el celular, con datos) y qué revisar con mi proveedor de dominio y hosting.",
    "web-ajena": "Mi dominio muestra otro sitio (posible hackeo o dominio vencido). Dame los pasos, en orden, para recuperarlo y protegerlo, y el mensaje para pedirle ayuda a quien me hizo la web.",
    "whatsapp-a-fijo": "Dame el enlace wa.me correcto con un mensaje prellenado y el bloque HTML del botón. "
    + _WEB,
    "sin-web-propia": "Dame la estructura y los textos de una web de una sola página (qué vendo, productos con precio “desde”, ubicación, horario y botón de WhatsApp). "
    + _WEB,
    "maps-sin-telefono": "Dame los pasos para agregar mi celular con WhatsApp a mi Perfil de Empresa en Google.",
    "maps-telefono-fijo": "Dame los pasos para poner mi celular con WhatsApp como teléfono principal en mi Perfil de Empresa en Google y dejar el fijo como secundario.",
    "maps-enlace-roto": "Dame los pasos para corregir el sitio web de mi Perfil de Empresa en Google y el enlace wa.me con mensaje prellenado que puedo usar si no tengo web.",
    "maps-sin-enlace": "Dame el enlace wa.me con mensaje prellenado para poner como sitio web en mi Perfil de Empresa en Google y los pasos para agregarlo.",
    "maps-nota-baja": "Dame 3 respuestas modelo para reseñas negativas (amables, sin discutir y ofreciendo solución) y el mensaje de WhatsApp para pedir reseña a clientes contentos.",
    "maps-pocas-resenas": "Dame el mensaje de WhatsApp para pedir una reseña en Google (corto y con el enlace) y cuándo enviarlo después de cada venta.",
    "maps-sin-horario": "Dame los pasos para agregar mi horario, incluidos feriados, en mi Perfil de Empresa en Google.",
    "web-sin-redes": "Dame los íconos con enlace a mis redes para el pie de página, en SVG dentro del mismo código. "
    + _WEB,
}
_GENERICO = "Dame el arreglo listo para aplicar, paso a paso."


def prompt_arreglo(brecha: Brecha, perfil: Perfil) -> str:
    """Arma el prompt para una brecha con los datos del negocio."""

    datos = brecha.datos

    entregable = brecha.prompt or _ENTREGABLE.get(brecha.id, _GENERICO)
    web = perfil.sitio_web or "[mi web, si tengo]"
    return (
        f"Tengo un negocio en Perú: {perfil.nombre}, en {perfil.ciudad}. "
        f"Vendo {perfil.producto_principal.lower()} a {perfil.cliente_ideal}. "
        f"Mi web es {web}.\n"
        f"Problema: {brecha.titulo}. {brecha.por_que}\n"
        f"Lo que quiero lograr: {brecha.accion}\n"
        + (f"Datos que ya tengo: {datos}\n" if datos else "")
        + f"{entregable}\n"
        "Escribe en español peruano sencillo. No inventes datos: si te falta "
        "algo (dirección, teléfono, precios, enlaces), déjalo entre corchetes "
        "para que yo lo complete."
    )
