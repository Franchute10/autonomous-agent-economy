"""Inspección objetiva del sitio web, reutilizando el auditor del Commercial Lead Engine.

Solo registra lo que se observa en la página de inicio. Si el sitio no carga,
lo dice; nunca inventa señales. Distingue una web caída (el servidor respondió
con error) de una que no pudimos abrir (sin respuesta), y no audita como web
las páginas de redes sociales o de enlaces que muchos negocios ponen en su ficha.
"""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit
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
    AJENA = "ajena"
    """La web muestra contenido de otro sitio (casino, dominio en venta)."""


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
_PASSWORD_TIPO = re.compile(r"(<input[^>]*?type\s*=\s*[\"']?)password", re.I)
_RUTA_LOGIN = re.compile(
    r"/(login|signin|sign-in|ingreso|acceso|wp-login)(\.php)?(/|$|\?)", re.I
)


# Botones que abren WhatsApp con JavaScript o enlaces a wa.me dentro de scripts:
# el auditor solo ve enlaces <a href>, y estos casos son comunes en webs peruanas.
# También los widgets flotantes de WordPress y similares (Chaty, Joinchat, Click to
# Chat, GetButton…) y el número escrito junto a la palabra WhatsApp.
_WHATSAPP_EXTRA = re.compile(
    r"data-whatsapp|wa\.me/|api\.whatsapp\.com|whatsapp://"
    r"|<(?:a|button)\b[^>]*>[^<]{0,80}whatsapp"
    r"|chaty-widget|joinchat|ht[-_]ctc|qlwapp|getbutton\.io|wa-chat-box|wh-widget"
    r"|whatsapp[^<]{0,20}\b9\d{2}[\s.-]?\d{3}[\s.-]?\d{3}\b",
    re.I,
)


# Direcciones y horarios como se escriben en webs peruanas (sin etiqueta "Dirección").
_DIRECCION_PE = re.compile(
    r"\b(?:av(?:enida)?\.?|jr\.?|jir[oó]n|calle|ca\.|psje\.?|pasaje|mz\.?|manzana"
    r"|carretera|panamericana|urb\.?|urbanizaci[oó]n)\s+[^\n]{2,60}?(?:\d{1,5}|\blt\.?|\blote\b)",
    re.I,
)
_DIA = r"(?:lun(?:es)?|mar(?:tes)?|mi[eé](?:rcoles)?|jue(?:ves)?|vie(?:rnes)?|s[aá]b(?:ado)?|dom(?:ingo)?)"
_HORARIO_PE = re.compile(
    rf"\b{_DIA}\.?\s*(?:a|al|-|–|hasta)\s*{_DIA}\b"
    r"|\b\d{1,2}(?::\d{2})?\s*(?:am|a\.\s?m\.|hrs?|h)\s*(?:a|-|–|hasta)\s*\d{1,2}(?::\d{2})?\s*(?:pm|p\.\s?m\.|hrs?|h)\b"
    r"|\b(?:atenci[oó]n|abierto)\s+las\s+24\s+horas\b",
    re.I,
)
_AJENA = re.compile(
    r"\b(?:casino|apuestas?|tragamonedas|slots?|1win|1xbet|betano|bet365|póker|poker"
    r"|domain (?:is )?for sale|dominio (?:est[aá] )?en venta|buy this domain|parked)\b",
    re.I,
)
_WA_NUMERO = re.compile(
    r"(?:wa\.me/|api\.whatsapp\.com/send/?\?phone=|whatsapp://send\?phone=)\+?(\d{7,15})",
    re.I,
)
_TEXTO_OCULTO = re.compile(
    r"<(script|style|noscript|template)\b[^>]*>.*?</\1\s*>", re.I | re.S
)
_ETIQUETA = re.compile(r"<[^>]+>")

# Páginas que no son una web propia: se reportan como tales y no se auditan.
PLATAFORMAS = {
    "instagram.com": "Instagram",
    "facebook.com": "Facebook",
    "fb.com": "Facebook",
    "m.facebook.com": "Facebook",
    "tiktok.com": "TikTok",
    "linktr.ee": "Linktree",
    "beacons.ai": "Beacons",
    "linkin.bio": "una página de enlaces",
    "taplink.cc": "Taplink",
    "wa.link": "un enlace de WhatsApp",
    "wa.me": "un enlace de WhatsApp",
    "api.whatsapp.com": "un enlace de WhatsApp",
    "whatsapp.com": "un enlace de WhatsApp",
    "business.google.com": "la página para crear un perfil de Google",
}


def plataforma_de(url: str) -> str | None:
    """Nombre de la red o servicio si la dirección no es una web propia."""

    host = (urlsplit(url if "://" in url else "https://" + url).hostname or "").lower()
    for dominio, nombre in PLATAFORMAS.items():
        if host == dominio or host.endswith("." + dominio):
            return nombre
    return None


def texto_visible(html: str) -> str:
    return " ".join(_ETIQUETA.sub(" ", _TEXTO_OCULTO.sub(" ", html)).split())


def es_movil_pe(numero: str) -> bool:
    """Celular peruano (+51 9XXXXXXXX): el único que puede tener WhatsApp."""

    digitos = re.sub(r"\D", "", numero)
    if digitos.startswith("51") and len(digitos) == 11:
        digitos = digitos[2:]
    return len(digitos) == 9 and digitos.startswith("9")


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
    plataforma: str | None = None
    """Red social o página de enlaces en lugar de una web propia."""
    numeros_whatsapp: tuple[str, ...] = field(default_factory=tuple)
    copia: bool = False
    """Se revisó una copia guardada: no se sabe el tiempo de carga ni si redirige a https."""

    @property
    def caida(self) -> bool:
        """El servidor respondió con error: la web está caída de verdad."""

        return not self.cargo and self.estado_http is not None

    @property
    def sin_revisar(self) -> bool:
        """No hubo respuesta: puede ser la web o nuestra conexión; no se afirma nada."""

        return not self.cargo and self.estado_http is None and self.plataforma is None

    def tiene(self, senal: Senal) -> bool:
        return senal in self.senales


def inspeccionar(
    url: str,
    fetcher: Fetcher | None = None,
    analyzer: Analyzer | None = None,
    *,
    nombre: str | None = None,
    html: str | None = None,
) -> InspeccionWeb:
    """Lee la página de inicio y devuelve las señales observadas.

    `html` permite pasar una copia de la portada ya descargada (por ejemplo,
    cuando se corre desde un entorno sin salida libre a internet).
    `nombre` es el del negocio: sirve para detectar un dominio que muestra otro sitio.
    """

    plataforma = plataforma_de(url)
    if plataforma:
        return InspeccionWeb(
            url=url, cargo=False, senales=frozenset(), plataforma=plataforma
        )
    if html is not None:
        resultado = FetchResult(url, url, 200, None, html, len(html))
    else:
        propio = fetcher is None
        if fetcher is None:
            from lead_engine.infrastructure.website.http_fetcher import (
                HttpxFetcher,
            )

            fetcher = HttpxFetcher(AuditSettings())
        try:
            resultado = fetcher.fetch(url)
        finally:
            if propio:
                fetcher.close()
    if analyzer is None:
        from lead_engine.infrastructure.website.html_analyzer import (
            BeautifulSoupHtmlAnalyzer,
        )

        analyzer = BeautifulSoupHtmlAnalyzer()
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
    final = resultado.final_url or url
    cuerpo = resultado.body
    texto = texto_visible(cuerpo)
    es_login = _es_login(cuerpo, texto, final)
    analisis = analyzer.analyze(cuerpo, final)
    if analisis.access_blocked and not es_login:
        # El auditor se detiene ante cualquier campo de contraseña. En una tienda
        # online es solo el popup de "Mi cuenta": se quita y se analiza el resto.
        analisis = analyzer.analyze(_PASSWORD_TIPO.sub(r"\1text", cuerpo), final)
    senales = {_MAPA[f.kind] for f in analisis.findings if f.kind in _MAPA}
    if final.startswith("https://"):
        senales.add(Senal.HTTPS)
    if _WHATSAPP_EXTRA.search(cuerpo):
        senales.add(Senal.WHATSAPP)
    if es_login:
        senales.add(Senal.LOGIN)
    if _DIRECCION_PE.search(texto):
        senales.add(Senal.DIRECCION)
    if _HORARIO_PE.search(texto):
        senales.add(Senal.HORARIO)
    titulo = analisis.title
    if _es_ajena(titulo or "", texto, nombre):
        senales.add(Senal.AJENA)
    numeros = tuple(dict.fromkeys(_WA_NUMERO.findall(cuerpo)))
    return InspeccionWeb(
        url=url,
        cargo=True,
        senales=frozenset(senales),
        url_final=final,
        estado_http=resultado.http_status,
        tiempo_ms=resultado.response_time_ms,
        titulo=titulo,
        numeros_whatsapp=numeros,
        copia=html is not None,
    )


def _es_login(cuerpo: str, texto: str, final: str) -> bool:
    """La portada es (casi) solo un formulario de acceso, no una web con popup."""

    if _RUTA_LOGIN.search(final):
        return True
    return bool(_PASSWORD.search(cuerpo)) and len(texto) < 600


def _es_ajena(titulo: str, texto: str, nombre: str | None) -> bool:
    if _AJENA.search(titulo):
        return True
    if len(_AJENA.findall(texto)) < 5:
        return False
    if not nombre:
        return True
    palabras = [w for w in re.findall(r"\w{4,}", nombre.lower())]
    return not any(w in titulo.lower() for w in palabras)
