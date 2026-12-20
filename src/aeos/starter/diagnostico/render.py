"""Convierte el plan en una página HTML autocontenida, lista para imprimir o enviar."""

from datetime import date
from html import escape

from aeos.starter.diagnostico.inspeccion import InspeccionWeb
from aeos.starter.diagnostico.plan import PlanMarketing
from aeos.starter.diagnostico.prompts import prompt_arreglo

_COLOR = {3: "#C2410C", 2: "#B45309", 1: "#4B5563"}


def a_html(
    plan: PlanMarketing,
    web: InspeccionWeb | None = None,
    *,
    fecha: date | None = None,
    llamado: str | None = None,
) -> str:
    p = plan.perfil
    e = escape
    fecha = fecha or date.today()
    if web is None:
        estado_web = "No se revisó una web."
    elif web.cargo:
        estado_web = f"Revisamos {e(web.url_final or web.url)}: cargó correctamente."
    else:
        estado_web = f"Intentamos revisar {e(web.url)} y no cargó ({e(web.error or 'sin respuesta')})."
    filas = (
        "".join(
            f"<tr><td><span class='pill' style='background:{_COLOR[b.prioridad.value]}'>"
            f"{b.prioridad.etiqueta}</span></td><td><b>{e(b.titulo)}</b><br><span class='muted'>"
            f"{e(b.por_que)}</span></td><td>{e(b.accion)}</td><td class='nowrap'>{e(b.esfuerzo)}</td>"
            f"<td class='muted small'>{e(b.fuente)}</td></tr>"
            for b in plan.brechas
        )
        or "<tr><td colspan='5'>No encontramos brechas con la información disponible.</td></tr>"
    )
    prompts = "".join(
        f"<div class='card prompt'><div class='kicker'>{i}. {e(b.titulo)}</div>"
        f"<pre>{e(prompt_arreglo(b, p))}</pre>"
        "<button type='button' class='copiar'>Copiar prompt</button></div>"
        for i, b in enumerate(plan.brechas, 1)
    )
    semanas = "".join(
        f"<div class='card'><div class='kicker'>Semana {s.numero}</div><h3>{e(s.objetivo)}</h3>"
        "<ul>" + "".join(f"<li>{e(t)}</li>" for t in s.tareas) + "</ul></div>"
        for s in plan.semanas
    )
    calendario = "".join(
        f"<tr><td class='nowrap'>{e(c.dia)}</td><td class='nowrap'>{e(c.formato)}</td><td>{e(c.idea)}</td></tr>"
        for c in plan.calendario
    )
    mensajes = "".join(
        f"<div class='card'><div class='kicker'>{e(m.momento)}</div>"
        f"<p class='muted small'>{e(m.cuando_usar)}</p>"
        f"<div class='msg'>{e(m.texto).replace(chr(10), '<br>')}</div></div>"
        for m in plan.mensajes
    )
    metricas = "".join(f"<li>{e(m)}</li>" for m in plan.metricas)
    ia = (
        " Ideas de contenido personalizadas con IA."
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
<title>Diagnóstico y plan de 30 días · {e(p.nombre)}</title>
<style>
:root{{--ink:#111827;--muted:#6B7280;--line:#E5E7EB;--accent:#0F766E;--bg:#F9FAFB}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--ink);background:var(--bg)}}
main{{max-width:960px;margin:0 auto;padding:32px 20px 64px}}
header{{border-bottom:3px solid var(--accent);padding-bottom:16px;margin-bottom:24px}}
h1{{font-size:28px;margin:0 0 4px}}h2{{font-size:20px;margin:32px 0 12px}}h3{{font-size:16px;margin:4px 0 8px}}
.muted{{color:var(--muted)}}.small{{font-size:12px}}.nowrap{{white-space:nowrap}}
.kicker{{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--accent);font-weight:600}}
table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);border-radius:8px;overflow:hidden}}
th,td{{text-align:left;vertical-align:top;padding:10px 12px;border-bottom:1px solid var(--line)}}th{{font-size:12px;color:var(--muted);font-weight:600;background:#F3F4F6}}
.pill{{color:#fff;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600;white-space:nowrap}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}}
.card{{background:#fff;border:1px solid var(--line);border-radius:8px;padding:14px 16px}}.card ul{{padding-left:18px;margin:0}}
.msg{{background:#ECFDF5;border-left:4px solid var(--accent);padding:12px 16px;border-radius:6px}}
.cta{{margin-top:32px;background:var(--accent);color:#fff;border-radius:10px;padding:20px 24px}}.cta h2{{margin-top:0}}
pre{{white-space:pre-wrap;font:13px/1.5 ui-monospace,Menlo,Consolas,monospace;background:#F3F4F6;border-radius:6px;padding:10px 12px;margin:8px 0}}
.prompt{{margin-bottom:12px}}.copiar{{border:1px solid var(--accent);color:var(--accent);background:#fff;border-radius:6px;padding:6px 12px;font:inherit;cursor:pointer}}
@media print{{.copiar{{display:none}}}}
footer{{margin-top:32px;font-size:12px;color:var(--muted)}}
p,td{{overflow-wrap:anywhere}}
@media (max-width:640px){{h1{{font-size:24px}}table,tbody,tr,td{{display:block;width:100%}}thead{{display:none}}tr{{padding:10px 0;border-bottom:1px solid var(--line)}}td{{border:none;padding:4px 14px}}.nowrap{{white-space:normal}}}}
@media print{{body{{background:#fff}}.cta{{break-inside:avoid}}}}
</style></head><body><main>
<header><div class="kicker">Diagnóstico gratuito · {fecha:%d/%m/%Y}</div>
<h1>{e(p.nombre)}</h1>
<div class="muted">{e(p.producto_principal)} · {e(p.ciudad)} · Cliente ideal: {e(p.cliente_ideal)}</div></header>
<p>{estado_web}</p>
<h2>Lo que hoy te puede estar costando ventas</h2>
<table><thead><tr><th>Prioridad</th><th>Hallazgo</th><th>Qué hacer</th><th>Tiempo</th><th>Fuente</th></tr></thead><tbody>{filas}</tbody></table>
<h2>Arréglalo tú mismo con IA</h2>
<p class="muted">Copia cada prompt y pégalo en ChatGPT, Claude o Gemini. Ya lleva los datos de tu negocio y pide el arreglo listo para usar.</p>
{prompts}
<h2>Tu plan de 30 días</h2><div class="grid">{semanas}</div>
<h2>Calendario de contenido</h2>
<table><thead><tr><th>Cuándo</th><th>Formato</th><th>Idea</th></tr></thead><tbody>{calendario}</tbody></table>
<h2>Tus 4 mensajes de WhatsApp</h2><p class="muted">Cópialos y completa lo que está entre corchetes.</p><div class="grid">{mensajes}</div>
<h2>Qué medir cada semana</h2><ul>{metricas}</ul>
{cta}
<footer>Este diagnóstico usa solo lo que se observa en la portada de tu web y lo que nos contaste.{ia} No estima ventas ni garantiza resultados.</footer>
</main><script>
document.querySelectorAll('.copiar').forEach(function(b){{b.addEventListener('click',function(){{
var t=b.previousElementSibling.textContent;navigator.clipboard.writeText(t).then(function(){{b.textContent='Copiado';setTimeout(function(){{b.textContent='Copiar prompt'}},1500)}})}})}});
</script></body></html>"""
