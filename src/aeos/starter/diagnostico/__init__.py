"""Diagnóstico comercial y plan de marketing de 30 días para MYPE (versión gratuita)."""

from aeos.starter.diagnostico.diagnostico import Brecha, Prioridad, diagnosticar
from aeos.starter.diagnostico.inspeccion import InspeccionWeb, Senal, inspeccionar
from aeos.starter.diagnostico.perfil import Canal, Perfil, Rubro
from aeos.starter.diagnostico.plan import PlanMarketing, armar_plan

__all__ = [
    "Brecha",
    "Canal",
    "InspeccionWeb",
    "Perfil",
    "PlanMarketing",
    "Prioridad",
    "Rubro",
    "Senal",
    "armar_plan",
    "diagnosticar",
    "inspeccionar",
]
