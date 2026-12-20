"""Plan de marketing de 30 días: semanas, calendario de contenido y métricas."""

from dataclasses import dataclass, replace
from typing import Protocol

from aeos.starter.diagnostico.diagnostico import Brecha, Prioridad
from aeos.starter.diagnostico.mensajes import MensajeWhatsApp, mensajes_para
from aeos.starter.diagnostico.perfil import Perfil, Rubro


@dataclass(frozen=True, slots=True)
class Semana:
    numero: int
    objetivo: str
    tareas: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Publicacion:
    dia: str
    formato: str
    idea: str


@dataclass(frozen=True, slots=True)
class PlanMarketing:
    perfil: Perfil
    brechas: tuple[Brecha, ...]
    semanas: tuple[Semana, ...]
    calendario: tuple[Publicacion, ...]
    metricas: tuple[str, ...]
    mensajes: tuple[MensajeWhatsApp, ...]
    personalizado_con_ia: bool = False


_IDEAS: dict[Rubro, tuple[str, ...]] = {
    Rubro.RESTAURANTE: (
        "Video de 15 s preparando el plato más pedido",
        "Menú del día con precio y hora límite para pedir",
        "Cliente frecuente contando qué pide siempre",
        "Detrás de cámaras: compra de insumos frescos en el mercado",
        "Combo familiar del fin de semana con precio cerrado",
        "Encuesta: ¿qué plato agregamos al menú?",
    ),
    Rubro.BODEGA: (
        "Ofertas de la semana en 3 productos que todos compran",
        "Pedido por WhatsApp y entrega en la zona: cómo funciona",
        "Llegaron productos nuevos (foto en anaquel)",
        "Combo para lonchera o desayuno con precio",
        "Vecino cliente recomendando la bodega",
        "Horario extendido o delivery en fechas especiales",
    ),
    Rubro.FERRETERIA: (
        "Cuánto material necesitas para un baño de 2×2 m: cálculo rápido",
        "Comparación de dos marcas: cuándo conviene cada una",
        "Pedido grande saliendo a obra (foto real)",
        "Error común al comprar materiales y cómo evitarlo",
        "Precio por volumen para maestros de obra",
        "Testimonio de un maestro de obra que compra contigo",
    ),
    Rubro.CONSTRUCCION: (
        "Cuántos ladrillos entran en 1 m² de muro: explicación simple",
        "Avance de obra de un cliente (con permiso)",
        "Diferencias entre tipos de ladrillo y para qué sirve cada uno",
        "Cómo pedir una cotización completa por WhatsApp",
        "Entrega en obra: tiempos y zonas",
        "Consejo de un maestro de obra con experiencia",
    ),
    Rubro.SALUD: (
        "Pregunta frecuente de pacientes respondida en 30 s (p. ej., ¿duele una curación?)",
        "Qué esperar en la primera consulta, paso a paso",
        "Presentación del equipo y su especialidad",
        "Caso explicado con permiso del paciente (antes y después si aplica)",
        "Mito común del rubro y la explicación correcta",
        "Cómo agendar por WhatsApp y horarios disponibles",
    ),
    Rubro.LOGISTICA: (
        "Cómo cotizar un envío en 1 mensaje: origen, destino, peso y fecha",
        "Carga saliendo hoy (foto real de la unidad, sin datos del cliente)",
        "Qué documentos necesitas para enviar mercadería (guía de remisión)",
        "Error común al embalar y cómo evitar daños",
        "Rutas y días fijos de salida a provincia",
        "Testimonio de un cliente que envía con ustedes cada semana",
    ),
    Rubro.COMERCIO: (
        "Producto más vendido del mes con precio “desde”",
        "Precio por volumen: cuánto ahorras comprando por caja o docena",
        "Llegó mercadería nueva (video abriendo la caja)",
        "Despachos del día a provincia o a distritos",
        "Cliente revendedor contando por qué te compra",
        "Cómo hacer tu pedido por WhatsApp y formas de pago",
    ),
    Rubro.BELLEZA: (
        "Transformación antes y después (con permiso)",
        "Tendencia de la temporada aplicada en el local",
        "Cuidados en casa después del servicio",
        "Promoción de lunes a miércoles para llenar la agenda",
        "Clienta contando su experiencia",
        "Cómo reservar tu turno en 1 mensaje",
    ),
    Rubro.MODA: (
        "3 formas de combinar la prenda más vendida",
        "Llegó colección nueva: video probándola",
        "Guía de tallas en 20 segundos",
        "Clienta usando la prenda (contenido de cliente)",
        "Envíos a provincia: cómo funciona y costo",
        "Oferta de cierre de temporada con fecha límite",
    ),
    Rubro.SERVICIOS: (
        "Problema típico de tus clientes y cómo lo resuelves",
        "Caso real: situación, qué hiciste y resultado",
        "Cuánto cuesta y de qué depende el precio",
        "Presentación tuya: experiencia y forma de trabajar",
        "Error frecuente que cometen los clientes antes de contratarte",
        "Cómo pedir una propuesta por WhatsApp",
    ),
    Rubro.EDUCACION: (
        "Clase muestra de 60 segundos",
        "Testimonio de un alumno o padre de familia",
        "Qué aprenderá el alumno en el primer mes",
        "Horarios y vacantes disponibles",
        "Consejo práctico del profesor",
        "Cómo inscribirse paso a paso",
    ),
    Rubro.AUTOMOTRIZ: (
        "Señal de alerta del auto que no debes ignorar",
        "Trabajo del día: antes y después",
        "Cuánto cuesta un mantenimiento y qué incluye",
        "Presentación del técnico y su especialidad",
        "Promoción de revisión gratuita con mantenimiento",
        "Cómo agendar tu turno por WhatsApp",
    ),
}
_GENERICAS = (
    "Tu producto principal en uso, explicado en 20 segundos",
    "Cliente contento contando su experiencia",
    "Detrás de cámaras de un día de trabajo",
    "Pregunta frecuente respondida",
    "Oferta de la semana con fecha límite",
    "Cómo comprarte por WhatsApp paso a paso",
)
_DIAS = ("Lunes", "Miércoles", "Viernes")
_FORMATOS = ("Video corto", "Carrusel", "Historia + estado de WhatsApp")


class ModeloTexto(Protocol):
    """Puerto opcional para personalizar el plan con un modelo de lenguaje."""

    def completar(self, instrucciones: str, contenido: str) -> str: ...


def armar_plan(perfil: Perfil, brechas: tuple[Brecha, ...]) -> PlanMarketing:
    altas = [b for b in brechas if b.prioridad is Prioridad.ALTA]
    basicas = tuple(
        f"Resolver: {b.titulo.lower()}." for b in (altas or list(brechas))[:3]
    ) or ("Revisa que tu WhatsApp Business tenga catálogo, horario y ubicación.",)
    semanas = (
        Semana(1, "Arreglar lo básico que hoy te hace perder ventas", basicas),
        Semana(
            2,
            "Aparecer seguido frente a tu cliente ideal",
            (
                "Publica las 3 piezas de esta semana del calendario.",
                f"Pide a 3 clientes un testimonio corto sobre {perfil.producto_principal}.",
                "Sube un estado de WhatsApp diario con producto, precio o trabajo realizado.",
            ),
        ),
        Semana(
            3,
            "Generar consultas nuevas",
            (
                f"Lanza una oferta con fecha límite pensada para {perfil.cliente_ideal}.",
                "Ofrece un beneficio por referido a tus clientes actuales.",
                "Envía la oferta a tu lista de contactos que ya te compraron (no a desconocidos).",
            ),
        ),
        Semana(
            4,
            "Cerrar ventas y medir",
            (
                "Escribe a quienes preguntaron y no compraron este mes.",
                "Contacta a clientes que no compran hace más de 60 días.",
                "Anota las métricas del mes y decide qué repetir.",
            ),
        ),
    )
    ideas = _IDEAS.get(perfil.rubro, _GENERICAS)
    calendario = tuple(
        Publicacion(
            f"Semana {1 + i // 3} · {_DIAS[i % 3]}",
            _FORMATOS[i % 3],
            (ideas + _GENERICAS)[i % (len(ideas) + len(_GENERICAS))],
        )
        for i in range(12)
    )
    metricas: tuple[str, ...] = (
        "Consultas por WhatsApp a la semana",
        "Tiempo promedio en responder (objetivo: menos de 15 minutos en horario)",
        "Cotizaciones o propuestas enviadas",
        "Ventas cerradas y monto",
        "Clientes que volvieron a comprar",
    )
    if perfil.ticket_promedio_soles:
        metricas += (
            f"Ventas extra necesarias para cubrir una inversión de S/ 100: "
            f"{_ventas_para_cubrir(100, perfil.ticket_promedio_soles)} "
            f"(con ticket promedio de S/ {perfil.ticket_promedio_soles:,.0f})",
        )
    return PlanMarketing(
        perfil, brechas, semanas, calendario, metricas, mensajes_para(perfil)
    )


def _ventas_para_cubrir(monto: float, ticket: float) -> int:
    if ticket <= 0:
        return 0
    return max(1, int(-(-monto // ticket)))


def personalizar(plan: PlanMarketing, modelo: ModeloTexto) -> PlanMarketing:
    """Reescribe las ideas del calendario para el negocio concreto.

    Si el modelo falla o responde con algo inutilizable, devuelve el plan sin cambios.
    """

    p = plan.perfil
    instrucciones = (
        "Eres estratega de marketing para MYPE peruanas. Reescribe cada idea de "
        "publicación para este negocio concreto, en español peruano sencillo, "
        "máximo 110 caracteres por idea. No inventes premios, cifras, clientes "
        "ni promociones que el negocio no mencionó. Responde solo con una idea por "
        "línea, en el mismo orden y con la misma cantidad de líneas."
    )
    contenido = (
        f"Negocio: {p.nombre}\nRubro: {p.rubro.value}\nCiudad: {p.ciudad}\n"
        f"Producto principal: {p.producto_principal}\nCliente ideal: {p.cliente_ideal}\n"
        f"Meta: {p.meta or 'vender más'}\n\nIdeas:\n"
        + "\n".join(item.idea for item in plan.calendario)
    )
    try:
        respuesta = modelo.completar(instrucciones, contenido)
    except Exception:
        return plan
    lineas = [t.strip(" -•\t") for t in respuesta.splitlines() if t.strip(" -•\t")]
    if len(lineas) != len(plan.calendario) or any(len(t) > 200 for t in lineas):
        return plan
    calendario = tuple(
        replace(item, idea=linea)
        for item, linea in zip(plan.calendario, lineas, strict=True)
    )
    return replace(plan, calendario=calendario, personalizado_con_ia=True)
