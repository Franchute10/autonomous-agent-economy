"""Reglas deterministas: convierten lo observado y lo declarado en brechas priorizadas.

Cada brecha dice de dónde sale ("Observado en tu web" o "Según lo que nos
contaste"). No se estiman ventas ni ingresos.
"""

from dataclasses import dataclass
from enum import IntEnum

from aeos.starter.diagnostico.inspeccion import InspeccionWeb, Senal
from aeos.starter.diagnostico.perfil import Canal, Perfil, Rubro

OBSERVADO = "Observado en tu web"
DECLARADO = "Según lo que nos contaste"

_LOCALES = {
    Rubro.RESTAURANTE,
    Rubro.BODEGA,
    Rubro.FERRETERIA,
    Rubro.CONSTRUCCION,
    Rubro.SALUD,
    Rubro.BELLEZA,
    Rubro.AUTOMOTRIZ,
    Rubro.EDUCACION,
    Rubro.COMERCIO,
}
_CON_CATALOGO = {
    Rubro.FERRETERIA,
    Rubro.CONSTRUCCION,
    Rubro.MODA,
    Rubro.BODEGA,
    Rubro.RESTAURANTE,
    Rubro.COMERCIO,
    Rubro.LOGISTICA,
}
_CON_CITA = {
    Rubro.SALUD,
    Rubro.BELLEZA,
    Rubro.AUTOMOTRIZ,
    Rubro.SERVICIOS,
    Rubro.EDUCACION,
}


class Prioridad(IntEnum):
    ALTA = 3
    MEDIA = 2
    BAJA = 1

    @property
    def etiqueta(self) -> str:
        return {3: "Alta", 2: "Media", 1: "Baja"}[self.value]


@dataclass(frozen=True, slots=True)
class Brecha:
    id: str
    titulo: str
    por_que: str
    accion: str
    prioridad: Prioridad
    fuente: str
    esfuerzo: str
    area: str = "Ventas"
    prompt: str | None = None
    """Entregable que se pide a la IA, si difiere del estándar para este id."""
    datos: str | None = None
    """Datos ya conocidos que el prompt debe usar."""


def diagnosticar(
    perfil: Perfil, web: InspeccionWeb | None = None
) -> tuple[Brecha, ...]:
    """Devuelve las brechas ordenadas por prioridad y luego por esfuerzo."""

    brechas: list[Brecha] = []
    local = perfil.rubro in _LOCALES

    if Canal.WHATSAPP not in perfil.canales:
        brechas.append(
            Brecha(
                "sin-whatsapp",
                "No vendes por WhatsApp",
                "En Perú la mayoría de clientes prefiere escribir antes que llamar o llenar formularios.",
                "Crea una cuenta de WhatsApp Business con catálogo, horario y un mensaje de bienvenida.",
                Prioridad.ALTA,
                DECLARADO,
                "1 hora",
            )
        )
    if perfil.responde_en_menos_de_1_hora is False:
        brechas.append(
            Brecha(
                "respuesta-lenta",
                "Respondes tarde a las consultas",
                "Quien pregunta suele escribir a varios negocios a la vez y le compra al primero que responde bien.",
                "Configura respuestas rápidas en WhatsApp Business para precio, horario, ubicación y formas de pago (Yape, Plin, transferencia).",
                Prioridad.ALTA,
                DECLARADO,
                "45 minutos",
            )
        )
    if perfil.hace_seguimiento is False:
        brechas.append(
            Brecha(
                "sin-seguimiento",
                "No haces seguimiento a quien preguntó y no compró",
                "Muchas ventas se pierden por olvido, no por precio.",
                "Etiqueta en WhatsApp a cada interesado y escríbele a las 24 horas y a los 3 días con una pregunta concreta.",
                Prioridad.ALTA,
                DECLARADO,
                "15 minutos al día",
            )
        )
    if local and Canal.GOOGLE_MAPS not in perfil.canales:
        brechas.append(
            Brecha(
                "sin-google-maps",
                "No apareces bien en Google Maps",
                "Quien busca “"
                + _busqueda(perfil)
                + "” ve primero los negocios con ficha completa y reseñas.",
                "Crea o reclama tu Perfil de Empresa en Google con fotos, horario, teléfono de WhatsApp y categoría correcta; pide reseñas a 5 clientes contentos.",
                Prioridad.ALTA,
                DECLARADO,
                "2 horas",
                "Marketing",
            )
        )
    if perfil.publica_por_semana is not None and perfil.publica_por_semana < 2:
        brechas.append(
            Brecha(
                "publica-poco",
                "Publicas muy poco en redes",
                "Si no apareces seguido, el cliente se acuerda de tu competencia cuando necesita comprar.",
                "Publica 3 veces por semana con el calendario de este plan; graba 2 videos cortos con el celular.",
                Prioridad.MEDIA,
                DECLARADO,
                "3 horas por semana",
                "Marketing",
            )
        )

    if web is not None:
        brechas.extend(_brechas_web(perfil, web))
    elif Canal.WEB in perfil.canales:
        brechas.append(
            Brecha(
                "web-sin-revisar",
                "No pudimos revisar tu web",
                "Sin la dirección no podemos comprobar si convierte visitas en consultas.",
                "Agrega la dirección de tu web y vuelve a generar el diagnóstico.",
                Prioridad.BAJA,
                DECLARADO,
                "1 minuto",
                "Marketing",
            )
        )

    unicas = list({b.id: b for b in reversed(brechas)}.values())[::-1]
    return tuple(sorted(unicas, key=lambda b: -b.prioridad))


def _busqueda(perfil: Perfil) -> str:
    return f"{perfil.producto_principal.lower()} en {perfil.ciudad}"


def _brechas_web(perfil: Perfil, web: InspeccionWeb) -> list[Brecha]:
    if not web.cargo:
        return [
            Brecha(
                "web-no-carga",
                "Tu web no cargó cuando la revisamos",
                "Un cliente que encuentra una web caída suele pensar que el negocio cerró.",
                "Revisa el dominio y el hosting; mientras tanto, pon tu enlace de WhatsApp como contacto principal en redes.",
                Prioridad.ALTA,
                OBSERVADO,
                "1 a 2 horas",
                "Marketing",
            )
        ]
    out: list[Brecha] = []
    if web.tiene(Senal.LOGIN):
        out.append(
            Brecha(
                "web-login",
                "Tu web abre una pantalla de inicio de sesión",
                "Un cliente nuevo no tiene usuario: ve un login en vez de tus productos y se va.",
                "Separa el sistema interno de la web pública (por ejemplo, sistema.tudominio.pe) "
                "y deja en la portada tus productos, ubicación y botón de WhatsApp.",
                Prioridad.ALTA,
                OBSERVADO,
                "1 día",
                "Marketing",
            )
        )
    if not web.tiene(Senal.WHATSAPP):
        out.append(
            Brecha(
                "web-sin-whatsapp",
                "Tu web no tiene botón de WhatsApp",
                "Quien visita tu web y quiere preguntar algo no tiene un camino rápido para escribirte.",
                "Agrega un botón visible con el enlace wa.me/51TUNÚMERO y un mensaje prellenado.",
                Prioridad.ALTA,
                OBSERVADO,
                "30 minutos",
            )
        )
    if not web.tiene(Senal.MOVIL):
        out.append(
            Brecha(
                "web-no-movil",
                "Tu web no parece adaptada a celular",
                "Casi todas las visitas llegan desde el celular; si se ve pequeña o desordenada, se van.",
                "Pide a quien hizo tu web activar el diseño adaptable (viewport) y prueba en tu propio celular.",
                Prioridad.ALTA,
                OBSERVADO,
                "2 a 4 horas",
                "Marketing",
            )
        )
    if not web.tiene(Senal.HTTPS):
        out.append(
            Brecha(
                "web-sin-https",
                "Tu web no usa conexión segura (https)",
                "El navegador la marca como “no segura” y eso resta confianza.",
                "Activa el certificado SSL gratuito en tu hosting.",
                Prioridad.MEDIA,
                OBSERVADO,
                "30 minutos",
                "Marketing",
            )
        )
    if web.tiempo_ms is not None and web.tiempo_ms > 3000:
        out.append(
            Brecha(
                "web-lenta",
                f"Tu web tardó {web.tiempo_ms / 1000:.1f} segundos en responder",
                "Cada segundo de espera hace que más visitas se vayan antes de ver tu oferta.",
                "Comprime las imágenes y revisa el plan de hosting.",
                Prioridad.MEDIA,
                OBSERVADO,
                "2 horas",
                "Marketing",
            )
        )
    if perfil.rubro in _LOCALES and not (
        web.tiene(Senal.MAPA) or web.tiene(Senal.DIRECCION)
    ):
        out.append(
            Brecha(
                "web-sin-ubicacion",
                "Tu web no muestra dónde estás",
                "Para un negocio local, la ubicación es de lo primero que busca el cliente.",
                "Agrega tu dirección y un enlace a Google Maps en la portada.",
                Prioridad.MEDIA,
                OBSERVADO,
                "20 minutos",
                "Marketing",
            )
        )
    if perfil.rubro in _CON_CATALOGO and not (
        web.tiene(Senal.CATALOGO)
        or web.tiene(Senal.TIENDA)
        or web.tiene(Senal.COTIZACION)
    ):
        out.append(
            Brecha(
                "web-sin-catalogo",
                "No encontramos catálogo, precios ni botón de cotizar",
                "Sin una referencia de productos o precios, el cliente no sabe si le conviene escribirte.",
                "Publica tus productos o servicios principales con precio “desde” y un botón “Cotiza por WhatsApp”.",
                Prioridad.MEDIA,
                OBSERVADO,
                "3 horas",
            )
        )
    if perfil.rubro in _CON_CITA and not (
        web.tiene(Senal.RESERVA) or web.tiene(Senal.WHATSAPP)
    ):
        out.append(
            Brecha(
                "web-sin-cita",
                "No hay forma de pedir cita desde tu web",
                "Quien está listo para agendar necesita hacerlo en un paso.",
                "Agrega un botón “Agenda tu cita” que abra WhatsApp con un mensaje prellenado.",
                Prioridad.MEDIA,
                OBSERVADO,
                "30 minutos",
            )
        )
    if not web.tiene(Senal.HORARIO):
        out.append(
            Brecha(
                "web-sin-horario",
                "Tu web no muestra horario de atención",
                "El cliente no sabe si le responderás hoy.",
                "Agrega tu horario en la portada y en tu ficha de Google.",
                Prioridad.BAJA,
                OBSERVADO,
                "10 minutos",
                "Marketing",
            )
        )
    if not web.tiene(Senal.DESCRIPCION_GOOGLE):
        out.append(
            Brecha(
                "web-sin-descripcion",
                "Tu web no tiene descripción para Google",
                "Google muestra un texto al azar debajo de tu nombre en vez de tu propuesta.",
                f"Escribe una descripción de 150 caracteres: qué vendes, en {perfil.ciudad} y por qué elegirte.",
                Prioridad.BAJA,
                OBSERVADO,
                "15 minutos",
                "Marketing",
            )
        )
    if not (web.tiene(Senal.INSTAGRAM) or web.tiene(Senal.FACEBOOK)):
        out.append(
            Brecha(
                "web-sin-redes",
                "Tu web no enlaza a tus redes sociales",
                "Las redes muestran actividad reciente y dan confianza.",
                "Agrega los íconos de Instagram, Facebook o TikTok en el pie de página.",
                Prioridad.BAJA,
                OBSERVADO,
                "10 minutos",
                "Marketing",
            )
        )
    return out
