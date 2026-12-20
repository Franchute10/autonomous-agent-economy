"""Uso: python -m aeos.starter.diagnostico --nombre "..." --rubro ferreteria ... -o plan.html"""

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from aeos.starter.diagnostico.diagnostico import diagnosticar
from aeos.starter.diagnostico.inspeccion import inspeccionar
from aeos.starter.diagnostico.perfil import Canal, Perfil, Rubro
from aeos.starter.diagnostico.plan import armar_plan, personalizar
from aeos.starter.diagnostico.render import a_html, a_pdf


def _bool(valor: str | None) -> bool | None:
    if valor is None:
        return None
    v = valor.strip().lower()
    if v in {"si", "sí", "s", "yes", "true", "1"}:
        return True
    if v in {"no", "n", "false", "0"}:
        return False
    raise argparse.ArgumentTypeError("usa si o no")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Diagnóstico y plan de marketing de 30 días para MYPE"
    )
    ap.add_argument("--nombre", required=True)
    ap.add_argument(
        "--rubro",
        required=True,
        choices=[r.value for r in Rubro],
        help="salud incluye consultorios dentales; comercio es compra y venta",
    )
    ap.add_argument("--ciudad", required=True)
    ap.add_argument("--producto", required=True, help="producto o servicio principal")
    ap.add_argument("--cliente", required=True, help="cliente ideal")
    ap.add_argument("--canales", default="", help=",".join(c.value for c in Canal))
    ap.add_argument("--web")
    ap.add_argument("--ticket", type=float, help="ticket promedio en soles")
    ap.add_argument("--meta")
    ap.add_argument("--responde-rapido", type=_bool)
    ap.add_argument("--seguimiento", type=_bool)
    ap.add_argument("--posts", type=int, help="publicaciones por semana")
    ap.add_argument(
        "--ia",
        action="store_true",
        help="personalizar con Claude (requiere ANTHROPIC_API_KEY)",
    )
    ap.add_argument("--llamado", help="texto del llamado a la versión de pago")
    ap.add_argument(
        "-o",
        "--salida",
        default="diagnostico.pdf",
        help="archivo .pdf (lo que se envía al cliente) o .html (con botón de copiar)",
    )
    ap.add_argument(
        "--json", action="store_true", help="imprimir también el resultado en JSON"
    )
    a = ap.parse_args(argv)

    try:
        canales = frozenset(Canal(c.strip()) for c in a.canales.split(",") if c.strip())
        perfil = Perfil(
            nombre=a.nombre,
            rubro=Rubro(a.rubro),
            ciudad=a.ciudad,
            producto_principal=a.producto,
            cliente_ideal=a.cliente,
            canales=canales | ({Canal.WEB} if a.web else set()),
            sitio_web=a.web,
            ticket_promedio_soles=a.ticket,
            meta=a.meta,
            responde_en_menos_de_1_hora=a.responde_rapido,
            hace_seguimiento=a.seguimiento,
            publica_por_semana=a.posts,
        )
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2

    web = inspeccionar(perfil.sitio_web) if perfil.sitio_web else None
    plan = armar_plan(perfil, diagnosticar(perfil, web))
    if a.ia:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            print(
                "Aviso: sin ANTHROPIC_API_KEY; se genera el plan sin IA.",
                file=sys.stderr,
            )
        else:
            from aeos.starter.diagnostico.modelo import ClaudeModelo

            plan = personalizar(plan, ClaudeModelo())
    html = a_html(plan, web, llamado=a.llamado)
    salida = Path(a.salida)
    if salida.suffix.lower() == ".pdf":
        try:
            a_pdf(html, salida)
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            salida = salida.with_suffix(".html")
            print(f"Aviso: no se pudo generar el PDF ({error}).", file=sys.stderr)
            salida.write_text(html, encoding="utf-8")
    else:
        salida.write_text(html, encoding="utf-8")
    print(f"Diagnóstico guardado en {salida} ({len(plan.brechas)} hallazgos)")
    if a.json:
        print(json.dumps(asdict(plan), ensure_ascii=False, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
