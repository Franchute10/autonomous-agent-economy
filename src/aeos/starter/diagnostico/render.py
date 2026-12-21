"""Convierte el plan en el documento que recibe el dueño.

La fuente es una página HTML autocontenida pensada para imprimirse en A4; el
entregable es el PDF que sale de ella (`a_pdf`). El HTML solo se entrega si el
dueño quiere el botón de copiar los prompts.
"""

import os
import shutil
import subprocess
from collections.abc import Callable
import tempfile
from datetime import date
from html import escape
from pathlib import Path

from aeos.starter.diagnostico.diagnostico import Brecha, Prioridad
from aeos.starter.diagnostico.inspeccion import InspeccionWeb, Senal, es_movil_pe
from aeos.starter.diagnostico.competencia import Comparacion
from aeos.starter.diagnostico.maps import FichaMaps
from aeos.starter.diagnostico.plan import PlanMarketing
from aeos.starter.diagnostico.prompts import prompt_arreglo

_COLOR = {3: "#C2410C", 2: "#B45309", 1: "#4B5563"}
_NAVEGADORES = (
    "chromium",
    "chromium-browser",
    "google-chrome",
    "google-chrome-stable",
    "chrome",
    "msedge",
)


def _pill(b: Brecha) -> str:
    return (
        f"<span class='pill' style='background:{_COLOR[b.prioridad.value]}'>"
        f"{b.prioridad.etiqueta}</span>"
    )


def a_html(
    plan: PlanMarketing,
    web: InspeccionWeb | None = None,
    *,
    fecha: date | None = None,
    llamado: str | None = None,
    ficha: FichaMaps | None = None,
    competencia: Comparacion | None = None,
) -> str:
    p = plan.perfil
    e = escape
    fecha = fecha or date.today()
    brechas = plan.brechas
    altas = [b for b in brechas if b.prioridad is Prioridad.ALTA]
    medias = [b for b in brechas if b.prioridad is Prioridad.MEDIA]
    bajas = [b for b in brechas if b.prioridad is Prioridad.BAJA]
    primero = (altas + medias + bajas)[:3]

    if web is None:
        estado_web = "No se revisó una web."
    elif web.plataforma:
        estado_web = f"Tu enlace lleva a {e(web.plataforma)}, así que no hay una web propia que revisar."
    elif web.tiene(Senal.AJENA):
        estado_web = f"Revisamos {e(web.url_final or web.url)} y muestra otro sitio, no tu negocio."
    elif web.sin_revisar:
        estado_web = f"Intentamos abrir {e(web.url)} y no obtuvimos respuesta."
    elif web.cargo:
        estado_web = f"Revisamos {e(web.url_final or web.url)} y cargó correctamente."
    else:
        estado_web = (
            f"Intentamos revisar {e(web.url)} y no cargó "
            f"({e(web.error or 'sin respuesta')})."
        )

    if ficha is not None:
        estado_web += " También revisamos tu ficha de Google Maps."
    if not altas and brechas:
        estado_web += (
            " No encontramos problemas graves: este plan se enfoca en convertir más "
            "consultas en ventas."
        )
    zona = _zona(competencia, e)
    hoy = (
        "".join(
            f"<li><b>{e(b.titulo)}.</b> {e(b.accion)} "
            f"<span class='muted'>({e(b.esfuerzo)})</span></li>"
            for b in primero
        )
        or "<li>No encontramos arreglos urgentes. Empieza por el calendario de contenido.</li>"
    )
    filas = (
        "".join(
            f"<tr><td class='nowrap'>{_pill(b)}</td><td><b>{i}. {e(b.titulo)}</b>"
            f"<div class='muted'>{e(b.por_que)}</div>"
            f"<div class='small muted'>{e(b.fuente)}</div></td>"
            f"<td>{e(b.accion)}<div class='small muted'>Tiempo: {e(b.esfuerzo)}</div></td></tr>"
            for i, b in enumerate(brechas, 1)
        )
        or "<tr><td colspan='3'>No encontramos brechas con la información disponible.</td></tr>"
    )
    prompts = "".join(
        f"<div class='card prompt'><div class='kicker'>Hallazgo {i} · {e(b.titulo)}</div>"
        f"<pre>{e(prompt_arreglo(b, p))}</pre>"
        "<button type='button' class='copiar'>Copiar prompt</button></div>"
        for i, b in enumerate(brechas, 1)
    )
    semanas = "".join(
        f"<div class='paso'><div class='kicker'>Semana {s.numero}</div>"
        f"<h3>{e(s.objetivo)}</h3><ul>"
        + "".join(f"<li>{e(t)}</li>" for t in s.tareas)
        + "</ul></div>"
        for s in plan.semanas
    )
    calendario = "".join(
        f"<tr><td class='nowrap'>{e(c.dia)}</td><td class='nowrap'>{e(c.formato)}</td><td>{e(c.idea)}</td></tr>"
        for c in plan.calendario
    )
    mensajes = "".join(
        f"<div class='card'><div class='kicker'>{e(m.momento)}</div>"
        f"<div class='small muted'>{e(m.cuando_usar)}</div>"
        f"<div class='msg'>{e(m.texto).replace(chr(10), '<br>')}</div></div>"
        for m in plan.mensajes
    )
    metricas = "".join(f"<li>{e(m)}</li>" for m in plan.metricas)
    ia = (
        " Las ideas de contenido se personalizaron con IA."
        if plan.personalizado_con_ia
        else ""
    )
    cta = (
        f"<section class='cta'><h2>¿Quieres que lo hagamos contigo?</h2><p>{e(llamado)}</p></section>"
        if llamado
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Diagnóstico gratuito · {e(p.nombre)}</title>
<style>
:root{{--ink:#111827;--muted:#6B7280;--line:#E5E7EB;--accent:#0F766E;--bg:#F9FAFB}}
@page{{size:A4;margin:14mm 12mm}}
*{{box-sizing:border-box}}body{{margin:0;font:14px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--ink);background:var(--bg)}}
main{{max-width:900px;margin:0 auto;padding:28px 20px 56px}}
header{{border-bottom:3px solid var(--accent);padding-bottom:14px;margin-bottom:18px}}
h1{{font-size:28px;margin:0 0 4px}}h2{{font-size:19px;margin:30px 0 6px;break-after:avoid}}h3{{font-size:15px;margin:2px 0 6px}}
.muted{{color:var(--muted)}}.small{{font-size:12px}}.nowrap{{white-space:nowrap}}.lead{{margin:0 0 12px}}
.kicker{{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--accent);font-weight:700}}
.resumen{{display:grid;grid-template-columns:1.4fr 1fr;gap:12px;margin:14px 0}}
.box{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px 16px}}.box ol,.box ul{{margin:6px 0 0;padding-left:18px}}
.cifras{{display:flex;gap:8px;margin-top:8px}}.cifra{{flex:1;text-align:center;border-radius:8px;padding:8px 4px;color:#fff;font-size:12px;font-weight:600}}.cifra b{{display:block;font-size:22px}}
table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line)}}
th,td{{text-align:left;vertical-align:top;padding:9px 11px;border-bottom:1px solid var(--line)}}th{{font-size:11px;color:var(--muted);font-weight:600;background:#F3F4F6}}
tr{{break-inside:avoid}}tr.propia td{{background:#ECFDF5;font-weight:600}}
.pill{{color:#fff;border-radius:999px;padding:2px 10px;font-size:11px;font-weight:700;white-space:nowrap}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px}}
.card,.paso{{background:#fff;border:1px solid var(--line);border-radius:8px;padding:12px 14px;break-inside:avoid}}.card ul,.paso ul{{padding-left:18px;margin:0}}
.ruta{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}}.paso{{border-top:4px solid var(--accent)}}
.meta30{{background:#ECFDF5;border:1px solid #A7F3D0;border-radius:8px;padding:12px 16px;margin-top:10px;break-inside:avoid}}
.msg{{background:#ECFDF5;border-left:4px solid var(--accent);padding:10px 12px;border-radius:6px;margin-top:6px}}
pre{{white-space:pre-wrap;font:12px/1.5 ui-monospace,Menlo,Consolas,monospace;background:#F3F4F6;border-radius:6px;padding:10px 12px;margin:6px 0}}
.copiar{{border:1px solid var(--accent);color:var(--accent);background:#fff;border-radius:6px;padding:6px 12px;font:inherit;cursor:pointer}}
.prompt{{margin-bottom:10px}}.bloque{{break-inside:avoid}}
.cta{{margin-top:28px;background:var(--accent);color:#fff;border-radius:10px;padding:18px 22px;break-inside:avoid}}.cta h2{{margin-top:0}}
footer{{margin-top:28px;font-size:11px;color:var(--muted)}}
p,td,li{{overflow-wrap:anywhere}}
@media (max-width:700px){{.resumen{{grid-template-columns:1fr}}.ruta{{grid-template-columns:1fr 1fr}}h1{{font-size:24px}}
table,tbody,tr,td{{display:block;width:100%}}thead{{display:none}}tr{{padding:8px 0;border-bottom:1px solid var(--line)}}td{{border:none;padding:3px 12px}}.nowrap{{white-space:normal}}}}
@media print{{body{{background:#fff;font-size:12.5px}}main{{padding:0;max-width:none}}.copiar{{display:none}}.paso{{font-size:11.5px}}}}
</style></head><body><main>
<header><div class="kicker">Diagnóstico comercial gratuito · {fecha:%d/%m/%Y}</div>
<h1>{e(p.nombre)}</h1>
<div class="muted">{e(p.producto_principal)} · {e(p.ciudad)} · Cliente ideal: {e(p.cliente_ideal)}</div></header>

<p class="lead">Este documento te dice qué te está haciendo perder clientes, qué arreglar primero y qué publicar durante los próximos <b>30 días</b>. {estado_web}</p>
<div class="resumen">
<div class="box"><div class="kicker">Empieza hoy</div><ol>{hoy}</ol></div>
<div class="box"><div class="kicker">Lo que encontramos</div>
<div class="cifras"><div class="cifra" style="background:{_COLOR[3]}"><b>{len(altas)}</b>Alta</div>
<div class="cifra" style="background:{_COLOR[2]}"><b>{len(medias)}</b>Media</div>
<div class="cifra" style="background:{_COLOR[1]}"><b>{len(bajas)}</b>Baja</div></div>
<p class="small muted" style="margin:8px 0 0">Horizonte: 30 días desde el {fecha:%d/%m/%Y}. Volvemos a revisar el {_mas_30(fecha):%d/%m/%Y}.</p></div>
</div>

<h2>1. Lo que hoy te puede estar costando clientes</h2>
<table><thead><tr><th>Prioridad</th><th>Hallazgo</th><th>Qué hacer</th></tr></thead><tbody>{filas}</tbody></table>

{zona}
<h2>2. Tu hoja de ruta de 30 días</h2>
<div class="ruta">{semanas}</div>
<div class="meta30"><b>Al día 30 deberías tener:</b> los hallazgos de prioridad alta resueltos, las 12 publicaciones hechas, los 4 mensajes de WhatsApp en uso y estas cifras anotadas cada semana:<ul>{metricas}</ul></div>

<section><h2>3. Arréglalo tú mismo con IA</h2>
<p class="muted">Copia cada prompt en ChatGPT, Claude o Gemini. Ya lleva los datos de tu negocio y pide el arreglo listo para usar: el código, el texto o los pasos. Lo que está entre corchetes lo completas tú.</p>
{prompts}</section>

<section><h2>4. Calendario de contenido</h2>
<table><thead><tr><th>Cuándo</th><th>Formato</th><th>Idea</th></tr></thead><tbody>{calendario}</tbody></table></section>

<div class="bloque"><h2>5. Tus 4 mensajes de WhatsApp</h2>
<p class="muted">Cópialos y completa lo que está entre corchetes.</p>
<div class="grid">{mensajes}</div></div>
{cta}
<footer>Este diagnóstico usa lo que se observa en tu ficha de Google Maps, en la portada de tu web y lo que nos contaste.{ia} No estima ventas ni garantiza resultados.</footer>
</main><script>
document.querySelectorAll('.copiar').forEach(function(b){{b.addEventListener('click',function(){{
var t=b.previousElementSibling.textContent;navigator.clipboard.writeText(t).then(function(){{b.textContent='Copiado';setTimeout(function(){{b.textContent='Copiar prompt'}},1500)}})}})}});
</script></body></html>"""


def _zona(comp: Comparacion | None, e: Callable[[str], str]) -> str:
    """Tabla con el negocio y sus competidores más reseñados de la zona."""

    if comp is None or not comp.suficiente:
        return ""
    propia = comp.propia
    puesto = comp.puesto_resenas
    if puesto == 1:
        frase = f"Eres el negocio con más reseñas de los {comp.total} que revisamos en {e(comp.zona)}. Cuida esa ventaja: responde cada reseña."
    else:
        frase = f"En reseñas estás en el puesto {puesto} de {comp.total} negocios de tu rubro en {e(comp.zona)}."

    def celda_tel(f: FichaMaps) -> str:
        t = f.telefono_e164 or f.telefono
        if not t:
            return "Sin teléfono"
        return "Celular" if es_movil_pe(t) else "Fijo"

    filas = "".join(
        f"<tr{' class=propia' if f is propia else ''}><td>{e(f.nombre or '—')}"
        f"{' <b>(tú)</b>' if f is propia else ''}</td>"
        f"<td>{'' if f.nota is None else f'{f.nota:.1f}'}</td><td>{f.resenas or 0}</td>"
        f"<td>{celda_tel(f)}</td><td>{'Sí' if f.sitio_web else 'No'}</td></tr>"
        for f in comp.filas()
    )
    return (
        f"<div class='bloque'><h2>Tú frente a tu competencia</h2><p class='muted'>{frase} "
        "Datos públicos de Google Maps.</p>"
        "<table><thead><tr><th>Negocio</th><th>Nota</th><th>Reseñas</th>"
        f"<th>Teléfono en Maps</th><th>Enlace</th></tr></thead><tbody>{filas}</tbody></table></div>"
    )


def _mas_30(fecha: date) -> date:
    return date.fromordinal(fecha.toordinal() + 30)


def buscar_navegador() -> str | None:
    """Ruta de un Chrome o Chromium para imprimir el PDF (AEOS_CHROME manda)."""

    propio = os.environ.get("AEOS_CHROME")
    if propio:
        return propio
    for nombre in _NAVEGADORES:
        ruta = shutil.which(nombre)
        if ruta:
            return ruta
    return None


def a_pdf(html: str, salida: Path, navegador: str | None = None) -> None:
    """Imprime el HTML a PDF con un Chrome sin interfaz. Falla si no hay navegador."""

    binario = navegador or buscar_navegador()
    if not binario:
        raise RuntimeError(
            "No encontré Chrome ni Chromium para generar el PDF. "
            "Instálalo o indica su ruta en AEOS_CHROME."
        )
    with tempfile.TemporaryDirectory() as tmp:
        fuente = Path(tmp) / "diagnostico.html"
        fuente.write_text(html, encoding="utf-8")
        subprocess.run(
            [
                binario,
                "--headless",
                "--no-sandbox",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={Path(salida).resolve()}",
                fuente.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
    if not Path(salida).exists() or Path(salida).stat().st_size == 0:
        raise RuntimeError("El navegador no generó el PDF.")
