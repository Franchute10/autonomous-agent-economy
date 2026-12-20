"""Inspección objetiva del sitio web, reutilizando el auditor del Commercial Lead Engine.

Solo registra lo que se observa en la página de inicio. Si el sitio no carga,
lo dice; nunca inventa señales.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from lead_engine.application.website import AuditSettings, FetchResult, HtmlAnalysis
from lead_engine.domain.audit import FindingType


class Senal(StrEnum):
    HTTPS = "https"
    MOVIL = "movil"
    WHATSAPP = "whatsapp"
    TELEFONO = "telefono"
    CORREO = "correo"
    FORMULARIO = "formulario"
    RESERVA = "reserva"
    COTIZACION = "cotizacion"
    TIENDA = "tienda"
    CATALOGO = "catalogo"
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    MAPA = "mapa"
    DIRECCION = "direccion"
    HORARIO = "horario"
    DESCRIPCION_GOOGLE = "descripcion_google"
    TITULO = "titulo"
    LOGIN = "login"


_MAPA = {
    FindingType.HTTPS_ENABLED: Senal.HTTPS,
    FindingType.MOBILE_VIEWPORT_PRESENT: Senal.MOVIL,
    FindingType.WHATSAPP_LINK_PRESENT: Senal.WHATSAPP,
    FindingType.PHONE_LINK_PRESENT: Senal.TELEFONO,
    FindingType.EMAIL_LINK_PRESENT: Senal.CORREO,
    FindingType.CONTACT_FORM_PRESENT: Senal.FORMULARIO,
    FindingType.BOOKING_CTA_PRESENT: Senal.RESERVA,
    FindingType.RESERVATION_PROVIDER_PRESENT: Senal.RESERVA,
    FindingType.QUOTE_CTA_PRESENT: Senal.COTIZACION,
    FindingType.ECOMMERCE_PRESENT: Senal.TIENDA,
    FindingType.CATALOG_PRESENT: Senal.CATALOGO,
    FindingType.PRODUCTS_PAGE_PRESENT: Senal.CATALOGO,
    FindingType.SERVICES_PAGE_PRESENT: Senal.CATALOGO,
    FindingType.INSTAGRAM_LINK_PRESENT: Senal.INSTAGRAM,
    FindingType.FACEBOOK_LINK_PRESENT: Senal.FACEBOOK,
    FindingType.MAP_LINK_PRESENT: Senal.MAPA,
    FindingType.ADDRESS_PRESENT: Senal.DIRECCION,
    FindingType.BUSINESS_HOURS_PRESENT: Senal.HORARIO,
    FindingType.META_DESCRIPTION_PRESENT: Senal.DESCRIPCION_GOOGLE,
    FindingType.PAGE_TITLE_PRESENT: Senal.TITULO,
}


_PASSWORD = re.compile(r"<input[^>]+type\s*=\s*[\"']?password", re.I)
_RUTA_LOGIN = re.compile(
    r"/(login|signin|sign-in|ingreso|acceso|wp-login)(\.php)?(/|$|\?)", re.I
)


# Botones que abren WhatsApp con JavaScript o enlaces a wa.me dentro de scripts:
# el auditor solo ve enlaces <a href>, y estos casos son comunes en webs peruanas.
_WHATSAPP_EXTRA = re.compile(
    r"data-whatsapp|wa\.me/|api\.whatsapp\.com|whatsapp://"
    r"|<(?:a|button)\b[^>]*>[^<]{0,80}whatsapp",
    re.I,
)


class Fetcher(Protocol):
    def fetch(self, url: str) -> FetchResult: ...

    def close(self) -> None: ...


class Analyzer(Protocol):
    def analyze(self, html: str, page_url: str) -> HtmlAnalysis: ...


@dataclass(frozen=True, slots=True)
class InspeccionWeb:
    url: str
    cargo: bool
    senales: frozenset[Senal]
    url_final: str | None = None
    estado_http: int | None = None
    tiempo_ms: float | None = None
    titulo: str | None = None
    error: str | None = None

    def tiene(self, senal: Senal) -> bool:
        return senal in self.senales


def inspeccionar(
    url: str, fetcher: Fetcher | None = None, analyzer: Analyzer | None = None
) -> InspeccionWeb:
    """Lee la página de inicio y devuelve las señales observadas."""

    propio = fetcher is None
    if fetcher is None:
        from lead_engine.infrastructure.website.http_fetcher import (
            HttpxFetcher,
        )

        fetcher = HttpxFetcher(AuditSettings())
    if analyzer is None:
        from lead_engine.infrastructure.website.html_analyzer import (
            BeautifulSoupHtmlAnalyzer,
        )

        analyzer = BeautifulSoupHtmlAnalyzer()
    try:
        resultado = fetcher.fetch(url)
    finally:
        if propio:
            fetcher.close()
    carga = (
        resultado.http_status is not None
        and 200 <= resultado.http_status < 300
        and bool(resultado.body)
    )
    if not carga:
        return InspeccionWeb(
            url=url,
            cargo=False,
            senales=frozenset(),
            url_final=resultado.final_url,
            estado_http=resultado.http_status,
            tiempo_ms=resultado.response_time_ms,
            error=resultado.error_message
            or resultado.error_code
            or "La página no cargó",
        )
    analisis = analyzer.analyze(resultado.body, resultado.final_url or url)
    senales = {_MAPA[f.kind] for f in analisis.findings if f.kind in _MAPA}
    final = resultado.final_url or url
    if final.startswith("https://"):
        senales.add(Senal.HTTPS)
    if _WHATSAPP_EXTRA.search(resultado.body):
        senales.add(Senal.WHATSAPP)
    if _PASSWORD.search(resultado.body) or _RUTA_LOGIN.search(final):
        senales.add(Senal.LOGIN)
    return InspeccionWeb(
        url=url,
        cargo=True,
        senales=frozenset(senales),
        url_final=final,
        estado_http=resultado.http_status,
        tiempo_ms=resultado.response_time_ms,
        titulo=analisis.title,
    )
