"""Diagnóstico comercial y plan de marketing de 30 días para MYPE (versión gratuita)."""

from aeos.starter.diagnostico.competencia import Comparacion, comparar
from aeos.starter.diagnostico.diagnostico import Brecha, Prioridad, diagnosticar
from aeos.starter.diagnostico.inspeccion import InspeccionWeb, Senal, inspeccionar
from aeos.starter.diagnostico.maps import FichaMaps
from aeos.starter.diagnostico.mensajes import MensajeWhatsApp, mensajes_para
from aeos.starter.diagnostico.perfil import Canal, Perfil, Rubro
from aeos.starter.diagnostico.prompts import prompt_arreglo
from aeos.starter.diagnostico.plan import PlanMarketing, armar_plan

__all__ = [
    "Brecha",
    "Canal",
    "Comparacion",
    "FichaMaps",
    "InspeccionWeb",
    "MensajeWhatsApp",
    "Perfil",
    "PlanMarketing",
    "Prioridad",
    "Rubro",
    "Senal",
    "armar_plan",
    "comparar",
    "diagnosticar",
    "inspeccionar",
    "mensajes_para",
    "prompt_arreglo",
]
