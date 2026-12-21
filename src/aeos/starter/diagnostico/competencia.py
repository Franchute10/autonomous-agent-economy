"""El negocio frente a sus competidores de la zona, con datos públicos de Google Maps.

Los competidores salen de la misma búsqueda de Maps que trae la ficha del
negocio ("ferretería en Los Olivos"). Solo se compara lo que se ve en el mapa:
nota, cantidad de reseñas, si tienen celular y si enlazan a algo.
"""

import re
import statistics
from collections.abc import Iterable
from dataclasses import dataclass

from aeos.starter.diagnostico.inspeccion import es_movil_pe
from aeos.starter.diagnostico.maps import FichaMaps

MINIMO_COMPETIDORES = 3
"""Con menos competidores no se saca ninguna conclusión."""


_GRANDES = re.compile(
    r"centro comercial|supermercado|hipermercado|grandes almacenes|tienda departamental"
    r"|shopping|mall\b",
    re.I,
)


def es_grande(c: FichaMaps, propia: FichaMaps) -> bool:
    """Cadenas y centros comerciales: no son la competencia real de una MYPE."""

    if (c.resenas or 0) > 300 and any(_GRANDES.search(cat) for cat in c.categorias):
        return True
    return (c.resenas or 0) > max(1000, 5 * (propia.resenas or 0))


def _clave(nombre: str | None) -> str:
    return re.sub(r"\W+", "", (nombre or "").lower())


@dataclass(frozen=True, slots=True)
class Comparacion:
    propia: FichaMaps
    competidores: tuple[FichaMaps, ...]
    zona: str

    @property
    def suficiente(self) -> bool:
        return len(self.competidores) >= MINIMO_COMPETIDORES

    @property
    def mediana_resenas(self) -> float:
        return statistics.median(c.resenas or 0 for c in self.competidores)

    @property
    def mediana_nota(self) -> float | None:
        notas = [c.nota for c in self.competidores if c.nota is not None]
        return statistics.median(notas) if notas else None

    @property
    def lider(self) -> FichaMaps:
        """El competidor con más reseñas."""

        return max(self.competidores, key=lambda c: c.resenas or 0)

    @property
    def puesto_resenas(self) -> int:
        """1 = el que más reseñas tiene de la zona, contando al propio negocio."""

        propias = self.propia.resenas or 0
        return 1 + sum((c.resenas or 0) > propias for c in self.competidores)

    @property
    def total(self) -> int:
        return len(self.competidores) + 1

    @property
    def con_celular(self) -> int:
        return sum(
            1
            for c in self.competidores
            if (c.telefono_e164 or c.telefono)
            and es_movil_pe(c.telefono_e164 or c.telefono or "")
        )

    def filas(self, maximo: int = 5) -> tuple[FichaMaps, ...]:
        """Los competidores con más reseñas más el propio negocio, de mayor a menor."""

        top = sorted(self.competidores, key=lambda c: -(c.resenas or 0))[:maximo]
        return tuple(sorted((*top, self.propia), key=lambda c: -(c.resenas or 0)))


def comparar(
    propia: FichaMaps, candidatos: Iterable[FichaMaps], zona: str
) -> Comparacion:
    """Quita al propio negocio, los duplicados y las cadenas grandes."""

    vistos = {propia.id, _clave(propia.nombre)} - {None, ""}
    competidores: list[FichaMaps] = []
    for c in candidatos:
        claves = {c.id, _clave(c.nombre)} - {None, ""}
        if not claves or claves & vistos or es_grande(c, propia):
            continue
        vistos |= claves
        competidores.append(c)
    return Comparacion(propia, tuple(competidores), zona)
