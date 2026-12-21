"""Ficha pública del negocio en Google Maps: la segunda fuente del diagnóstico.

Para un negocio de barrio la ficha de Maps es lo primero que ve el cliente, y
muchas MYPE no tienen web. Los datos salen de la búsqueda pública de Maps (por
ejemplo, el proveedor firecrawl-maps) y se cargan con `desde_dict`.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class FichaMaps:
    nombre: str | None = None
    id: str | None = None
    """place_id o feature_id de Maps, para no confundir negocios con el mismo nombre."""
    telefono: str | None = None
    """Como lo muestra Maps, p. ej. "(01) 5709743" o "998 186 179"."""
    telefono_e164: str | None = None
    nota: float | None = None
    resenas: int | None = None
    sitio_web: str | None = None
    tiene_horario: bool | None = None
    """None si no se sabe (la búsqueda se hizo sin horarios)."""
    categorias: tuple[str, ...] = ()
    url: str | None = None

    @property
    def encontrada(self) -> bool:
        """Hay una ficha real: sin nombre ni enlace no se afirma nada sobre ella."""

        return bool(self.nombre or self.url)

    def __post_init__(self) -> None:
        if self.nota is not None and not 0 <= self.nota <= 5:
            raise ValueError("nota debe estar entre 0 y 5")
        if self.resenas is not None and self.resenas < 0:
            raise ValueError("resenas no puede ser negativo")

    @classmethod
    def desde_dict(cls, datos: Mapping[str, Any]) -> "FichaMaps":
        """Acepta un resultado de firecrawl-maps (businesses/search) o claves en español."""

        def campo(*claves: str) -> Any:
            for clave in claves:
                if datos.get(clave) not in (None, ""):
                    return datos[clave]
            return None

        horario = datos.get("opening_hours", datos.get("horario"))
        tiene_horario = campo("tiene_horario")
        if tiene_horario is None and isinstance(horario, list | tuple):
            # Lista vacía = Maps no publica horario. null es ambiguo (también sale
            # cuando la búsqueda se pidió sin horarios), así que no se afirma nada.
            tiene_horario = bool(horario)
        nota = campo("rating", "nota")
        resenas = campo("review_count", "resenas")
        return cls(
            nombre=campo("name", "nombre"),
            id=campo("place_id", "feature_id", "id"),
            telefono=campo("phone", "telefono"),
            telefono_e164=campo("phone_e164", "telefono_e164"),
            nota=float(nota) if nota is not None else None,
            resenas=int(resenas) if resenas is not None else None,
            sitio_web=campo("website", "sitio_web", "web"),
            tiene_horario=tiene_horario,
            categorias=tuple(campo("categories", "categorias") or ()),
            url=campo("maps_url", "url"),
        )
