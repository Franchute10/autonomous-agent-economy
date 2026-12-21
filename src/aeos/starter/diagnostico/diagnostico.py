"""Reglas deterministas: convierten lo observado y lo declarado en brechas priorizadas.

Cada brecha dice de dónde sale ("Observado en tu web" o "Según lo que nos
contaste"). No se estiman ventas ni ingresos.
"""

from dataclasses import dataclass
from enum import IntEnum

from aeos.starter.diagnostico.competencia import Comparacion
from aeos.starter.diagnostico.inspeccion import (
    InspeccionWeb,
    Senal,
    es_movil_pe,
    plataforma_de,
)
from aeos.starter.diagnostico.maps import FichaMaps
from aeos.starter.diagnostico.perfil import Canal, Perfil, Rubro

OBSERVADO = "Observado en tu web"
DECLARADO = "Según lo que nos contaste"
EN_MAPS = "Observado en tu ficha de Google Maps"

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
    Rubro.LOGISTICA,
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
    perfil: Perfil,
    web: InspeccionWeb | None = None,
    ficha: FichaMaps | None = None,
    competencia: Comparacion | None = None,
) -> tuple[Brecha, ...]:
    """Devuelve las brechas ordenadas por prioridad y luego por esfuerzo.

    Nunca afirma que falte algo que no se pudo comprobar: si la web muestra
    WhatsApp, no se dice "no vendes por WhatsApp" aunque el dueño no lo marcara.
    """

    brechas: list[Brecha] = []
    local = perfil.rubro in _LOCALES
    whatsapp_visto = web is not None and web.tiene(Senal.WHATSAPP)
    en_maps = Canal.GOOGLE_MAPS in perfil.canales or ficha is not None

    if (
        perfil.canales_declarados
        and Canal.WHATSAPP not in perfil.canales
        and not whatsapp_visto
    ):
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
    if local and perfil.canales_declarados and not en_maps:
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

    if ficha is not None and ficha.encontrada:
        brechas.extend(_brechas_maps(perfil, ficha, web))
        if competencia is not None and competencia.suficiente:
            brechas = _con_competencia(brechas, competencia)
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


def _brechas_maps(
    perfil: Perfil, ficha: FichaMaps, web: InspeccionWeb | None
) -> list[Brecha]:
    out: list[Brecha] = []
    telefono = ficha.telefono_e164 or ficha.telefono
    if not telefono:
        out.append(
            Brecha(
                "maps-sin-telefono",
                "Tu ficha de Google Maps no tiene teléfono",
                "Quien te encuentra en el mapa no tiene cómo llamarte ni escribirte.",
                "Agrega en tu Perfil de Empresa en Google un celular con WhatsApp.",
                Prioridad.ALTA,
                EN_MAPS,
                "10 minutos",
                "Marketing",
            )
        )
    elif _es_peruano(telefono) and not es_movil_pe(telefono):
        out.append(
            Brecha(
                "maps-telefono-fijo",
                "Tu ficha de Google Maps solo muestra un teléfono fijo",
                f"Con el {ficha.telefono or telefono} nadie puede escribirte por WhatsApp desde el mapa, "
                "y es ahí donde la mayoría prefiere consultar.",
                "Pon como teléfono principal de tu ficha un celular con WhatsApp Business "
                "y deja el fijo como secundario.",
                Prioridad.ALTA,
                EN_MAPS,
                "10 minutos",
                "Marketing",
            )
        )
    plataforma = plataforma_de(ficha.sitio_web) if ficha.sitio_web else None
    if plataforma == "la página para crear un perfil de Google":
        out.append(
            Brecha(
                "maps-enlace-roto",
                "El enlace “Sitio web” de tu ficha está mal puesto",
                "Lleva a la página para crear un perfil de Google, no a tu negocio: "
                "quien hace clic no encuentra nada tuyo.",
                "Cambia el sitio web de tu ficha por tu web o por tu enlace wa.me/51TUNÚMERO.",
                Prioridad.ALTA,
                EN_MAPS,
                "5 minutos",
                "Marketing",
            )
        )
    elif not ficha.sitio_web and web is None:
        out.append(
            Brecha(
                "maps-sin-enlace",
                "Tu ficha de Google Maps no tiene enlace",
                "El botón “Sitio web” es el camino más corto para que te escriban.",
                "Si no tienes web, pon tu enlace wa.me/51TUNÚMERO con un mensaje prellenado.",
                Prioridad.MEDIA,
                EN_MAPS,
                "5 minutos",
                "Marketing",
            )
        )
    if ficha.nota is not None and (ficha.resenas or 0) >= 5 and ficha.nota < 4.0:
        out.append(
            Brecha(
                "maps-nota-baja",
                f"Tu nota en Google es {ficha.nota:.1f} de 5",
                "Al comparar en el mapa, la gente descarta primero a los de menos de 4 estrellas.",
                "Responde con calma cada reseña negativa ofreciendo una solución "
                "y pide reseña a tus clientes contentos de esta semana.",
                Prioridad.ALTA,
                EN_MAPS,
                "20 minutos al día",
                "Marketing",
            )
        )
    if ficha.resenas is not None and ficha.resenas < 20:
        out.append(
            Brecha(
                "maps-pocas-resenas",
                f"Tienes {ficha.resenas} reseña{'s' if ficha.resenas != 1 else ''} en Google",
                "Con pocas reseñas, el cliente elige al vecino que tiene más, aunque seas mejor.",
                "Pide reseña por WhatsApp a 10 clientes que ya te compraron, con el enlace directo a tu ficha.",
                Prioridad.MEDIA,
                EN_MAPS,
                "30 minutos",
                "Marketing",
            )
        )
    if ficha.tiene_horario is False:
        out.append(
            Brecha(
                "maps-sin-horario",
                "Tu ficha de Google Maps no tiene horario",
                "Google muestra “Horario no disponible” y el cliente no sabe si vas a atender.",
                "Agrega tu horario de atención en tu Perfil de Empresa.",
                Prioridad.BAJA,
                EN_MAPS,
                "5 minutos",
                "Marketing",
            )
        )
    return out


def _con_competencia(brechas: list[Brecha], comp: Comparacion) -> list[Brecha]:
    """Cambia los hallazgos genéricos de reseñas por la comparación con la zona."""

    propia = comp.propia
    resenas = propia.resenas or 0
    mediana = comp.mediana_resenas
    lider = comp.lider
    out = list(brechas)
    if mediana >= 20 and resenas < mediana / 2:
        out = [b for b in out if b.id != "maps-pocas-resenas"]
        out.append(
            Brecha(
                "competencia-resenas",
                f"Tus competidores en {comp.zona} tienen {mediana:.0f} reseñas; tú, {resenas}",
                f"{lider.nombre} tiene {lider.resenas}. En el mapa el cliente compara "
                "y elige al que ve más recomendado, aunque esté más lejos.",
                f"Pide reseña a cada cliente contento esta semana; la meta es pasar de "
                f"{resenas} a {int(mediana)} en 60 días.",
                Prioridad.ALTA if resenas < mediana / 5 else Prioridad.MEDIA,
                EN_MAPS,
                "10 minutos al día",
                "Marketing",
                prompt="Dame el mensaje de WhatsApp para pedir reseña en Google con el enlace directo, "
                "cuándo enviarlo después de cada venta y cómo responder a cada reseña.",
                datos=f"Tengo {resenas} reseñas; mis competidores de la zona tienen {mediana:.0f} "
                f"(el que más, {lider.resenas}).",
            )
        )
    mediana_nota = comp.mediana_nota
    if (
        propia.nota is not None
        and mediana_nota is not None
        and resenas >= 5
        and propia.nota <= mediana_nota - 0.3
        and not any(b.id == "maps-nota-baja" for b in out)
    ):
        out.append(
            Brecha(
                "competencia-nota",
                f"Tu nota ({propia.nota:.1f}) está debajo de la de tu zona ({mediana_nota:.1f})",
                "Al lado de negocios mejor calificados, el cliente duda aunque tu precio sea mejor.",
                "Lee tus últimas 10 reseñas, responde con calma las negativas ofreciendo una "
                "solución y corrige lo que se repita.",
                Prioridad.MEDIA,
                EN_MAPS,
                "30 minutos",
                "Marketing",
            )
        )
    return out


def _es_peruano(telefono: str) -> bool:
    """Número local ("(01) 570…", "998 …") o con +51; los extranjeros no se juzgan."""

    t = telefono.strip()
    return not t.startswith("+") or t.replace(" ", "").startswith("+51")


def _brecha_plataforma(web: InspeccionWeb) -> Brecha:
    if web.plataforma == "la página para crear un perfil de Google":
        return Brecha(
            "maps-enlace-roto",
            "El enlace a tu web está mal puesto",
            "Lleva a la página para crear un perfil de Google, no a tu negocio.",
            "Cambia el enlace por tu web o por tu enlace wa.me/51TUNÚMERO.",
            Prioridad.ALTA,
            OBSERVADO,
            "5 minutos",
            "Marketing",
        )
    return Brecha(
        "sin-web-propia",
        f"No tienes web propia: tu enlace lleva a {web.plataforma}",
        "Sirve para empezar, pero Google casi no muestra esas páginas cuando alguien "
        "busca lo que vendes, y no puedes poner ahí tu catálogo con precios.",
        "Cuando estés listo, arma una página sencilla con tus productos, ubicación y "
        "botón de WhatsApp; mientras tanto, asegúrate de que el enlace abra tu WhatsApp.",
        Prioridad.BAJA,
        OBSERVADO,
        "1 día",
        "Marketing",
    )


def _brechas_web(perfil: Perfil, web: InspeccionWeb) -> list[Brecha]:
    if web.plataforma:
        return [_brecha_plataforma(web)]
    if web.sin_revisar:
        return [
            Brecha(
                "web-sin-respuesta",
                "No pudimos abrir tu web",
                "Puede ser algo pasajero, pero si a ti tampoco te abre, tus clientes "
                "pensarán que el negocio cerró.",
                "Ábrela desde tu celular con datos móviles. Si no carga, revisa con tu "
                "proveedor el dominio y el hosting.",
                Prioridad.MEDIA,
                OBSERVADO,
                "10 minutos",
                "Marketing",
            )
        ]
    if not web.cargo:
        return [
            Brecha(
                "web-no-carga",
                f"Tu web respondió con un error ({web.estado_http})",
                "Un cliente que encuentra una web caída suele pensar que el negocio cerró.",
                "Revisa el dominio y el hosting; mientras tanto, pon tu enlace de WhatsApp como contacto principal en redes.",
                Prioridad.ALTA,
                OBSERVADO,
                "1 a 2 horas",
                "Marketing",
            )
        ]
    if web.tiene(Senal.AJENA):
        return [
            Brecha(
                "web-ajena",
                "Tu dominio está mostrando otro sitio",
                f"Quien entra a {web.url_final or web.url} ve “{web.titulo or 'otro contenido'}” "
                "en vez de tu negocio. Suele pasar cuando el dominio venció o la web fue hackeada.",
                "Revisa hoy con quien te hizo la web o con tu proveedor de dominio; mientras "
                "tanto, quita ese enlace de tu ficha de Google y de tus redes.",
                Prioridad.ALTA,
                OBSERVADO,
                "1 a 2 horas",
                "Marketing",
            )
        ]
    out: list[Brecha] = []
    fijos = [
        n for n in web.numeros_whatsapp if n.startswith("51") and not es_movil_pe(n)
    ]
    if fijos and not any(es_movil_pe(n) for n in web.numeros_whatsapp):
        out.append(
            Brecha(
                "whatsapp-a-fijo",
                "Tu botón de WhatsApp lleva a un teléfono fijo",
                f"El enlace apunta al +{fijos[0]}, que no puede tener WhatsApp: "
                "quien hace clic no logra escribirte.",
                "Cambia el enlace a wa.me/51 + tu celular con WhatsApp Business.",
                Prioridad.ALTA,
                OBSERVADO,
                "10 minutos",
            )
        )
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
    if not web.tiene(Senal.HTTPS) and not web.copia:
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
