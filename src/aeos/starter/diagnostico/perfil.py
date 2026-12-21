"""Datos que el dueño del negocio declara en el formulario."""

from dataclasses import dataclass, field
from enum import StrEnum


class Rubro(StrEnum):
    RESTAURANTE = "restaurante"
    BODEGA = "bodega"
    FERRETERIA = "ferreteria"
    CONSTRUCCION = "construccion"
    SALUD = "salud"
    BELLEZA = "belleza"
    MODA = "moda"
    SERVICIOS = "servicios"
    EDUCACION = "educacion"
    AUTOMOTRIZ = "automotriz"
    LOGISTICA = "logistica"
    COMERCIO = "comercio"
    """Compra y venta: distribuidoras, mayoristas, importadores y tiendas."""
    OTRO = "otro"


class Canal(StrEnum):
    WHATSAPP = "whatsapp"
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    TIKTOK = "tiktok"
    GOOGLE_MAPS = "google_maps"
    WEB = "web"
    LOCAL = "local"
    REFERIDOS = "referidos"
    MARKETPLACE = "marketplace"


@dataclass(frozen=True, slots=True)
class Perfil:
    nombre: str
    rubro: Rubro
    ciudad: str
    producto_principal: str
    cliente_ideal: str
    canales: frozenset[Canal] = field(default_factory=frozenset)
    sitio_web: str | None = None
    ticket_promedio_soles: float | None = None
    meta: str | None = None
    responde_en_menos_de_1_hora: bool | None = None
    hace_seguimiento: bool | None = None
    publica_por_semana: int | None = None
    canales_declarados: bool = True
    """False si el dueño no contó qué canales usa (p. ej., prospección en frío):
    entonces no se afirma que le falte un canal; solo se reporta lo observado."""

    def __post_init__(self) -> None:
        for nombre in ("nombre", "ciudad", "producto_principal", "cliente_ideal"):
            valor = getattr(self, nombre)
            if not isinstance(valor, str) or not valor.strip():
                raise ValueError(f"{nombre} es obligatorio")
            object.__setattr__(self, nombre, " ".join(valor.split()))
        if not isinstance(self.rubro, Rubro):
            raise ValueError("rubro no válido")
        if not isinstance(self.canales, frozenset) or any(
            not isinstance(c, Canal) for c in self.canales
        ):
            raise ValueError("canales debe ser un frozenset de Canal")
        if self.ticket_promedio_soles is not None and self.ticket_promedio_soles < 0:
            raise ValueError("ticket_promedio_soles no puede ser negativo")
        if self.publica_por_semana is not None and self.publica_por_semana < 0:
            raise ValueError("publica_por_semana no puede ser negativo")
        if self.sitio_web is not None:
            sitio: str | None = self.sitio_web.strip()
            if not sitio:
                sitio = None
            elif "://" not in sitio:
                sitio = "https://" + sitio
            object.__setattr__(self, "sitio_web", sitio)
