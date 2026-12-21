"""Los 4 mensajes de WhatsApp del ciclo de venta, listos para copiar.

Bienvenida, seguimiento, cotización y cobro. Lo que va entre corchetes lo
completa el dueño en cada caso; no se inventan precios ni promociones.
"""

from dataclasses import dataclass

from aeos.starter.diagnostico.perfil import Perfil, Rubro


@dataclass(frozen=True, slots=True)
class MensajeWhatsApp:
    momento: str
    cuando_usar: str
    texto: str


@dataclass(frozen=True, slots=True)
class _Vocabulario:
    pregunta: str
    """Lo que hay que preguntar en la bienvenida para poder cotizar o agendar."""
    cotiza: str
    """Detalle típico de la cotización del rubro."""
    cierre: str
    """Siguiente paso concreto para cerrar."""


_VOCABULARIO: dict[Rubro, _Vocabulario] = {
    Rubro.CONSTRUCCION: _Vocabulario(
        "¿Qué material necesitas, en qué cantidad (o las medidas de la obra) y a qué distrito se entrega?",
        "[material] x [cantidad] a S/ [precio] c/u. Flete a [distrito]: S/ [flete]",
        "Si me confirmas hoy, separo el material y coordinamos la entrega en obra.",
    ),
    Rubro.FERRETERIA: _Vocabulario(
        "¿Qué productos necesitas, en qué cantidad y lo recoges o te lo enviamos?",
        "[producto] x [cantidad] a S/ [precio] c/u",
        "Si me confirmas, te lo separo y te aviso cuando esté listo.",
    ),
    Rubro.SALUD: _Vocabulario(
        "¿Qué molestia o tratamiento te interesa y qué día y horario te acomoda?",
        "[tratamiento o consulta]: S/ [precio]. Incluye [qué incluye]",
        "Si me confirmas, te reservo la cita del [día] a las [hora].",
    ),
    Rubro.LOGISTICA: _Vocabulario(
        "¿Qué necesitas trasladar, desde dónde, hacia dónde, cuánto pesa o mide y para qué fecha?",
        "Servicio [origen] → [destino], [peso/volumen]: S/ [precio]. Recojo el [fecha]",
        "Si me confirmas hoy, programo el recojo y te envío los datos de la unidad.",
    ),
    Rubro.COMERCIO: _Vocabulario(
        "¿Qué producto buscas, en qué cantidad y a qué distrito o ciudad te lo enviamos?",
        "[producto] x [cantidad] a S/ [precio] c/u. Envío a [destino]: S/ [envío]",
        "Si me confirmas, separo el stock y despachamos el [día].",
    ),
}
_GENERICO = _Vocabulario(
    "¿Qué necesitas y para cuándo?",
    "[producto o servicio] x [cantidad]: S/ [precio]",
    "Si me confirmas, lo dejamos programado.",
)


def mensajes_para(perfil: Perfil) -> tuple[MensajeWhatsApp, ...]:
    v = _VOCABULARIO.get(perfil.rubro, _GENERICO)
    nombre = perfil.nombre
    return (
        MensajeWhatsApp(
            "Bienvenida",
            "Respuesta automática o primer mensaje a quien escribe por primera vez.",
            f"Hola, gracias por escribir a {nombre}. Te ayudo con "
            f"{perfil.producto_principal.lower()}. {v.pregunta} "
            "Con eso te respondo con precio y disponibilidad.",
        ),
        MensajeWhatsApp(
            "Cotización",
            "Cuando ya tienes los datos. Envíala el mismo día.",
            f"Hola [nombre], te paso la cotización de {nombre}:\n"
            f"• {v.cotiza}\n"
            "• Total: S/ [total] (incluye IGV / emitimos [boleta o factura])\n"
            "• Precio válido hasta el [fecha]\n"
            f"{v.cierre}",
        ),
        MensajeWhatsApp(
            "Seguimiento",
            "A las 48 horas si la persona no respondió a la cotización.",
            "Hola [nombre], ¿pudiste revisar la cotización que te envié el [día]? "
            "Si quieres ajustamos cantidades o fechas. Avísame y lo vemos.",
        ),
        MensajeWhatsApp(
            "Cobro",
            "Cuando hay un saldo pendiente. Amable y con los datos de pago a la mano.",
            f"Hola [nombre], te escribo de {nombre} para recordarte el saldo de "
            "S/ [monto] del [pedido o servicio] del [fecha]. Puedes pagar por "
            "Yape o Plin al [número] o por transferencia a [cuenta]. Envíanos la "
            "captura y te mandamos tu comprobante. ¡Gracias por tu confianza!",
        ),
    )
