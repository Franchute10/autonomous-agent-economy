import os
from pathlib import Path
from typing import Any

import pytest
from lead_engine.application.website import FetchResult

from aeos.starter.diagnostico import (
    Canal,
    InspeccionWeb,
    Perfil,
    Prioridad,
    Rubro,
    Senal,
    armar_plan,
    diagnosticar,
    inspeccionar,
)
from aeos.starter.diagnostico.__main__ import main
from aeos.starter.diagnostico.plan import personalizar
from aeos.starter.diagnostico.render import a_html

HTML_BUENO = """<html><head><title>Ferretería Sol</title>
<meta name="viewport" content="width=device-width"><meta name="description" content="Materiales en Lima">
</head><body><h1>Ferretería Sol</h1>
<a href="https://wa.me/51999999999?text=Hola">WhatsApp</a>
<a href="https://www.instagram.com/ferresol">Instagram</a>
<a href="https://maps.google.com/?q=Av+Peru+123">Cómo llegar</a>
<a href="/productos">Productos</a>
</body></html>"""


class FetcherFalso:
    def __init__(self, resultado: FetchResult) -> None:
        self.resultado = resultado
        self.cerrado = False

    def fetch(self, url: str) -> FetchResult:
        return self.resultado

    def close(self) -> None:
        self.cerrado = True


def perfil(**cambios: Any) -> Perfil:
    datos: dict[str, Any] = dict(
        nombre="Ferretería Sol",
        rubro=Rubro.FERRETERIA,
        ciudad="Lima",
        producto_principal="Materiales de construcción",
        cliente_ideal="maestros de obra",
        canales=frozenset({Canal.WHATSAPP}),
    )
    datos.update(cambios)
    return Perfil(**datos)


def test_perfil_normaliza_y_valida() -> None:
    p = perfil(nombre="  Ferretería   Sol ", sitio_web="ferresol.pe")
    assert p.nombre == "Ferretería Sol"
    assert p.sitio_web == "https://ferresol.pe"
    with pytest.raises(ValueError):
        perfil(ciudad=" ")
    with pytest.raises(ValueError):
        perfil(ticket_promedio_soles=-1)


def test_inspeccion_traduce_hallazgos_del_motor_comercial() -> None:
    web = inspeccionar(
        "https://ferresol.pe",
        fetcher=FetcherFalso(
            FetchResult(
                "https://ferresol.pe", "https://ferresol.pe", 200, 800, HTML_BUENO, 400
            )
        ),
    )
    assert web.cargo
    assert {
        Senal.WHATSAPP,
        Senal.MOVIL,
        Senal.INSTAGRAM,
        Senal.MAPA,
        Senal.HTTPS,
    } <= web.senales
    assert web.titulo == "Ferretería Sol"


def test_web_caida_es_brecha_alta_y_no_inventa_senales() -> None:
    web = inspeccionar(
        "https://caido.pe",
        fetcher=FetcherFalso(
            FetchResult("https://caido.pe", "https://caido.pe", 503, 200, "", 0)
        ),
    )
    assert not web.cargo and not web.senales and web.caida
    brechas = diagnosticar(perfil(), web)
    caida = next(b for b in brechas if b.id == "web-no-carga")
    assert caida.prioridad is Prioridad.ALTA and "503" in caida.titulo


def test_sin_respuesta_no_se_afirma_que_la_web_este_caida() -> None:
    web = inspeccionar(
        "https://caido.pe",
        fetcher=FetcherFalso(
            FetchResult("https://caido.pe", error_code="CONNECTION_ERROR")
        ),
    )
    assert web.sin_revisar and not web.caida
    ids = {b.id: b for b in diagnosticar(perfil(), web)}
    assert "web-no-carga" not in ids
    assert ids["web-sin-respuesta"].prioridad is Prioridad.MEDIA


def test_reglas_declaradas_y_observadas() -> None:
    web = inspeccionar(
        "https://ferresol.pe",
        fetcher=FetcherFalso(
            FetchResult(
                "http://ferresol.pe",
                "http://ferresol.pe",
                200,
                4200,
                "<html><body><h1>Hola</h1></body></html>",
                40,
            )
        ),
    )
    ids = [
        b.id
        for b in diagnosticar(
            perfil(
                canales=frozenset(),
                responde_en_menos_de_1_hora=False,
                hace_seguimiento=False,
                publica_por_semana=0,
            ),
            web,
        )
    ]
    for esperado in (
        "sin-whatsapp",
        "respuesta-lenta",
        "sin-seguimiento",
        "sin-google-maps",
        "publica-poco",
        "web-sin-whatsapp",
        "web-no-movil",
        "web-sin-https",
        "web-lenta",
        "web-sin-ubicacion",
        "web-sin-catalogo",
    ):
        assert esperado in ids
    prioridades = [b.prioridad for b in diagnosticar(perfil(canales=frozenset()), web)]
    assert prioridades == sorted(prioridades, reverse=True)


def test_web_completa_no_genera_brechas_altas_de_web() -> None:
    web = inspeccionar(
        "https://ferresol.pe",
        fetcher=FetcherFalso(
            FetchResult(
                "https://ferresol.pe", "https://ferresol.pe", 200, 500, HTML_BUENO, 400
            )
        ),
    )
    brechas = diagnosticar(
        perfil(canales=frozenset({Canal.WHATSAPP, Canal.GOOGLE_MAPS})), web
    )
    assert all(b.prioridad is not Prioridad.ALTA for b in brechas)


def test_plan_tiene_cuatro_semanas_y_doce_publicaciones() -> None:
    p = perfil(ticket_promedio_soles=40)
    plan = armar_plan(p, diagnosticar(p))
    assert [s.numero for s in plan.semanas] == [1, 2, 3, 4]
    assert len(plan.calendario) == 12
    assert any("3 (con ticket promedio de S/ 40)" in m for m in plan.metricas)


class ModeloFalso:
    def __init__(self, respuesta: str | Exception) -> None:
        self.respuesta = respuesta

    def completar(self, instrucciones: str, contenido: str) -> str:
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


def test_personalizar_aplica_respuesta_valida_y_descarta_la_invalida() -> None:
    p = perfil()
    plan = armar_plan(p, diagnosticar(p))
    bueno = personalizar(plan, ModeloFalso("\n".join(f"- Idea {i}" for i in range(12))))
    assert bueno.personalizado_con_ia and bueno.calendario[0].idea == "Idea 0"
    assert personalizar(plan, ModeloFalso("solo una línea")) == plan
    assert personalizar(plan, ModeloFalso(RuntimeError("caído"))) == plan


def test_html_escapa_datos_del_usuario() -> None:
    p = perfil(nombre="<script>alert(1)</script>")
    html = a_html(armar_plan(p, diagnosticar(p)), llamado="Prueba S/ 19")
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html and "Prueba S/ 19" in html


def test_cli_genera_html_sin_web(tmp_path: Path) -> None:
    salida = tmp_path / "plan.html"
    codigo = main(
        [
            "--nombre",
            "Bodega Rosita",
            "--rubro",
            "bodega",
            "--ciudad",
            "Chiclayo",
            "--producto",
            "Abarrotes",
            "--cliente",
            "familias del barrio",
            "--canales",
            "whatsapp",
            "--responde-rapido",
            "no",
            "--posts",
            "1",
            "-o",
            str(salida),
        ]
    )
    assert codigo == 0
    contenido = salida.read_text(encoding="utf-8")
    assert "Bodega Rosita" in contenido and "Semana 4" in contenido
    assert (
        main(
            [
                "--nombre",
                "x",
                "--rubro",
                "bodega",
                "--ciudad",
                " ",
                "--producto",
                "a",
                "--cliente",
                "b",
                "-o",
                str(salida),
            ]
        )
        == 2
    )


def test_detecta_portada_que_es_un_login() -> None:
    html = "<html><head><title>Ingreso</title></head><body><form><input type='password' name='p'></form></body></html>"
    web = inspeccionar(
        "https://marca.pe",
        fetcher=FetcherFalso(
            FetchResult(
                "https://marca.pe",
                "https://marca.pe/app/login.php",
                200,
                300,
                html,
                100,
            )
        ),
    )
    assert Senal.LOGIN in web.senales
    brecha = next(b for b in diagnosticar(perfil(), web) if b.id == "web-login")
    assert brecha.prioridad is Prioridad.ALTA


@pytest.mark.parametrize(
    ("rubro", "palabra"),
    [
        (Rubro.CONSTRUCCION, "distrito"),
        (Rubro.SALUD, "horario"),
        (Rubro.LOGISTICA, "pesa"),
        (Rubro.COMERCIO, "cantidad"),
        (Rubro.OTRO, "para cuándo"),
    ],
)
def test_cuatro_mensajes_de_whatsapp_por_rubro(rubro: Rubro, palabra: str) -> None:
    p = perfil(rubro=rubro)
    plan = armar_plan(p, diagnosticar(p))
    assert [m.momento for m in plan.mensajes] == [
        "Bienvenida",
        "Cotización",
        "Seguimiento",
        "Cobro",
    ]
    assert palabra in plan.mensajes[0].texto
    assert "Ferretería Sol" in plan.mensajes[0].texto
    assert "Yape" in plan.mensajes[3].texto
    assert not any(c.isdigit() for c in plan.mensajes[2].texto)


def test_rubros_de_compra_y_venta_piden_catalogo_o_cotizacion() -> None:
    web = inspeccionar(
        "https://ejemplo.pe",
        FetcherFalso(
            FetchResult(
                "https://ejemplo.pe",
                "https://ejemplo.pe",
                200,
                200,
                "<html><head><title>Ejemplo</title></head><body>Hola</body></html>",
                60,
            )
        ),
    )
    for rubro in (Rubro.COMERCIO, Rubro.LOGISTICA):
        p = perfil(rubro=rubro, sitio_web="ejemplo.pe")
        assert "web-sin-catalogo" in {b.id for b in diagnosticar(p, web)}


def test_html_muestra_los_cuatro_mensajes() -> None:
    p = perfil(rubro=Rubro.LOGISTICA)
    html = a_html(armar_plan(p, diagnosticar(p)))
    assert "Tus 4 mensajes de WhatsApp" in html
    assert html.count("class='msg'") == 4


def test_detecta_whatsapp_abierto_con_javascript() -> None:
    html = (
        "<html><head><title>Ladrillos</title></head><body>"
        '<button class="wa-float" type="button" data-whatsapp="">Consultar</button>'
        "</body></html>"
    )
    web = inspeccionar(
        "https://ladrillos.pe",
        FetcherFalso(
            FetchResult(
                "https://ladrillos.pe", "https://ladrillos.pe", 200, 300, html, 90
            )
        ),
    )
    assert web.tiene(Senal.WHATSAPP)


def test_cada_brecha_trae_un_prompt_con_los_datos_del_negocio() -> None:
    from aeos.starter.diagnostico import prompt_arreglo

    p = perfil(canales=frozenset(), sitio_web="ferresol.pe")
    brechas = diagnosticar(p)
    assert brechas
    for b in brechas:
        texto = prompt_arreglo(b, p)
        assert "Ferretería Sol" in texto and "Lima" in texto
        assert b.titulo in texto and "corchetes" in texto
    html = a_html(armar_plan(p, brechas))
    assert "Arréglalo tú mismo con IA" in html
    assert html.count("Copiar prompt") >= len(brechas)


def test_html_tiene_resumen_y_horizonte_de_30_dias() -> None:
    from datetime import date

    p = perfil(canales=frozenset())
    html = a_html(armar_plan(p, diagnosticar(p)), fecha=date(2026, 12, 20))
    assert "Empieza hoy" in html and "Tu hoja de ruta de 30 días" in html
    assert "Volvemos a revisar el 19/01/2027" in html
    assert "Al día 30 deberías tener" in html


def test_cli_sin_navegador_entrega_html(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AEOS_CHROME", str(tmp_path / "no-existe"))
    salida = tmp_path / "diag.pdf"
    args = ["--nombre", "Bodega Rosita", "--rubro", "comercio", "--ciudad", "Chiclayo"]
    args += ["--producto", "Abarrotes", "--cliente", "bodegas", "-o", str(salida)]
    assert main(args) == 0
    assert not salida.exists()
    assert "Bodega Rosita" in salida.with_suffix(".html").read_text(encoding="utf-8")


def test_cli_genera_pdf_con_chrome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aeos.starter.diagnostico.render import buscar_navegador

    candidato = os.environ.get("AEOS_CHROME") or buscar_navegador()
    if not candidato or not Path(candidato).exists():
        pytest.skip("No hay Chrome ni Chromium en este entorno")
    salida = tmp_path / "diag.pdf"
    args = ["--nombre", "Clínica Sonrisa", "--rubro", "salud", "--ciudad", "Chiclayo"]
    args += ["--producto", "Ortodoncia", "--cliente", "familias", "-o", str(salida)]
    assert main(args) == 0
    assert salida.read_bytes().startswith(b"%PDF")


def _web(
    html: str, url: str = "https://negocio.pe", nombre: str | None = None
) -> InspeccionWeb:
    return inspeccionar(
        url,
        fetcher=FetcherFalso(FetchResult(url, url, 200, 500, html, len(html))),
        nombre=nombre,
    )


def test_no_dice_que_no_vende_por_whatsapp_si_la_web_lo_muestra() -> None:
    web = _web(HTML_BUENO)
    ids = [b.id for b in diagnosticar(perfil(canales=frozenset()), web)]
    assert "sin-whatsapp" not in ids


def test_sin_canales_declarados_no_se_afirma_que_falten() -> None:
    p = perfil(canales=frozenset(), canales_declarados=False)
    ids = [b.id for b in diagnosticar(p)]
    assert "sin-whatsapp" not in ids and "sin-google-maps" not in ids


def test_popup_de_login_en_tienda_no_bloquea_el_analisis() -> None:
    relleno = "<p>Refrigeradora 300 litros, lavadora 18 kg y televisores. </p>" * 30
    html = (
        "<html><head><title>Tienda Rubí</title>"
        "<meta name='viewport' content='width=device-width'></head><body>"
        "<form class='popup'><input type='email'><input type='password' name='p'></form>"
        f"<a href='/productos'>Productos</a>{relleno}"
        "<a href='https://wa.me/51987654321'>WhatsApp</a></body></html>"
    )
    web = _web(html)
    assert Senal.LOGIN not in web.senales
    assert {Senal.MOVIL, Senal.WHATSAPP} <= web.senales


def test_reconoce_direccion_y_horario_peruanos_sin_etiqueta() -> None:
    html = (
        "<html><head><title>Dental Sol</title></head><body>"
        "<p>📍 Av. Próceres de la Independencia 2240, SJL</p>"
        "<p>Lunes a Sábado de 9am a 8pm</p></body></html>"
    )
    web = _web(html)
    assert {Senal.DIRECCION, Senal.HORARIO} <= web.senales


def test_detecta_dominio_que_muestra_otro_sitio() -> None:
    html = (
        "<html><head><title>1win Perú: Casino y Apuestas Online</title></head>"
        "<body><p>Casino</p></body></html>"
    )
    web = _web(html, nombre="Almacenes Sol")
    assert Senal.AJENA in web.senales
    brechas = diagnosticar(
        perfil(canales=frozenset({Canal.WHATSAPP, Canal.GOOGLE_MAPS})), web
    )
    assert brechas[0].id == "web-ajena" and brechas[0].prioridad is Prioridad.ALTA
    assert not any(b.id == "web-sin-whatsapp" for b in brechas)


@pytest.mark.parametrize(
    ("url", "nombre"),
    [
        ("https://linktr.ee/ferresol", "Linktree"),
        ("https://www.instagram.com/ferresol/", "Instagram"),
        ("https://www.tiktok.com/@ferresol", "TikTok"),
        ("https://wa.link/abc123", "un enlace de WhatsApp"),
    ],
)
def test_redes_y_paginas_de_enlaces_no_se_auditan_como_web(
    url: str, nombre: str
) -> None:
    fetcher = FetcherFalso(FetchResult(url))
    web = inspeccionar(url, fetcher=fetcher)
    assert web.plataforma == nombre and not web.sin_revisar
    p = perfil(canales=frozenset({Canal.WHATSAPP, Canal.GOOGLE_MAPS}))
    ids = [b.id for b in diagnosticar(p, web)]
    assert ids == ["sin-web-propia"]


def test_boton_de_whatsapp_a_telefono_fijo() -> None:
    web = _web(
        "<html><body><a href='https://wa.me/5115709743'>WhatsApp</a></body></html>"
    )
    ids = [b.id for b in diagnosticar(perfil(), web)]
    assert "whatsapp-a-fijo" in ids


def test_ficha_de_maps_aporta_hallazgos_sin_web() -> None:
    from aeos.starter.diagnostico import FichaMaps

    ficha = FichaMaps.desde_dict(
        {
            "name": "Ferretería Sol",
            "maps_url": "https://maps.example/sol",
            "phone": "(01) 5709743",
            "phone_e164": "+5115709743",
            "rating": 3.6,
            "review_count": 14,
            "website": "https://business.google.com/u/0/create/new",
            "opening_hours": [],
        }
    )
    ids = [
        b.id
        for b in diagnosticar(
            perfil(canales=frozenset(), canales_declarados=False), None, ficha
        )
    ]
    for esperado in (
        "maps-telefono-fijo",
        "maps-enlace-roto",
        "maps-nota-baja",
        "maps-pocas-resenas",
        "maps-sin-horario",
    ):
        assert esperado in ids
    buena = FichaMaps.desde_dict(
        {
            "name": "Ferretería Sol",
            "phone_e164": "+51998186179",
            "rating": 4.8,
            "review_count": 120,
            "website": "https://sol.pe",
        }
    )
    assert diagnosticar(perfil(), None, buena) == ()


def test_cli_con_ficha_y_html_guardado(tmp_path: Path) -> None:
    ficha = tmp_path / "ficha.json"
    ficha.write_text(
        '{"name": "Ferretería Sol", "phone": "998 186 179", "phone_e164": "+51998186179",'
        ' "rating": 4.5, "review_count": 8, "website": "https://ferresol.pe"}',
        encoding="utf-8",
    )
    portada = tmp_path / "portada.html"
    portada.write_text(HTML_BUENO, encoding="utf-8")
    salida = tmp_path / "plan.html"
    codigo = main(
        [
            "--nombre",
            "Ferretería Sol",
            "--rubro",
            "construccion",
            "--ciudad",
            "Lima",
            "--producto",
            "Materiales",
            "--cliente",
            "maestros de obra",
            "--ficha",
            str(ficha),
            "--html",
            str(portada),
            "-o",
            str(salida),
        ]
    )
    assert codigo == 0
    contenido = salida.read_text(encoding="utf-8")
    assert "ficha de Google Maps" in contenido and "8 reseñas" in contenido
    assert "No vendes por WhatsApp" not in contenido


def test_detecta_widget_de_whatsapp_y_numero_escrito() -> None:
    widget = _web("<html><body><div id='chaty-widget-0'></div></body></html>")
    texto = _web("<html><body><p>Escríbenos al WhatsApp 990 209 871</p></body></html>")
    assert Senal.WHATSAPP in widget.senales and Senal.WHATSAPP in texto.senales


def test_copia_guardada_no_juzga_https_ni_velocidad() -> None:
    web = inspeccionar("http://ferresol.pe", html=HTML_BUENO)
    assert web.copia
    ids = [b.id for b in diagnosticar(perfil(), web)]
    assert "web-sin-https" not in ids and "web-lenta" not in ids


def test_ficha_vacia_extranjera_o_con_pocas_resenas_no_exagera() -> None:
    from aeos.starter.diagnostico import FichaMaps

    p = perfil(canales=frozenset(), canales_declarados=False)
    assert diagnosticar(p, None, FichaMaps.desde_dict({})) == ()
    ids = [
        b.id
        for b in diagnosticar(
            p,
            None,
            FichaMaps.desde_dict(
                {
                    "name": "Sol",
                    "phone_e164": "+14155550100",
                    "rating": 1.0,
                    "review_count": 1,
                    "website": "https://sol.pe",
                }
            ),
        )
    ]
    assert "maps-telefono-fijo" not in ids and "maps-nota-baja" not in ids
    assert "maps-pocas-resenas" in ids


def _ficha(nombre: str, resenas: int, nota: float = 4.6, **extra: Any) -> Any:
    from aeos.starter.diagnostico import FichaMaps

    return FichaMaps.desde_dict(
        {
            "name": nombre,
            "place_id": nombre,
            "phone_e164": "+51998186179",
            "rating": nota,
            "review_count": resenas,
            "website": "https://x.pe",
            **extra,
        }
    )


def test_comparacion_quita_al_propio_duplicados_y_cadenas() -> None:
    from aeos.starter.diagnostico import comparar

    propia = _ficha("Ferretería Sol", 12)
    comp = comparar(
        propia,
        [
            propia,
            _ficha("Ferretería Luna", 80),
            _ficha("Ferretería Luna", 80),
            _ficha("Mega Plaza", 5000, categories=["Centro comercial"]),
            _ficha("Hiper Ahorro", 3000),
            _ficha("Ferretería Estrella", 60),
            _ficha("Ferretería Norte", 40, nota=4.9),
        ],
        "Los Olivos",
    )
    assert [c.nombre for c in comp.competidores] == [
        "Ferretería Luna",
        "Ferretería Estrella",
        "Ferretería Norte",
    ]
    assert comp.suficiente and comp.puesto_resenas == 4 and comp.mediana_resenas == 60
    ids = {b.id: b for b in diagnosticar(perfil(), None, propia, comp)}
    brecha = ids["competencia-resenas"]
    assert "Los Olivos" in brecha.titulo and "Ferretería Luna" in brecha.por_que
    assert "maps-pocas-resenas" not in ids
    html = a_html(
        armar_plan(perfil(), tuple(ids.values())), ficha=propia, competencia=comp
    )
    assert "Tú frente a tu competencia" in html and "(tú)" in html
    assert "Mega Plaza" not in html


def test_lider_de_la_zona_y_pocos_competidores() -> None:
    from aeos.starter.diagnostico import comparar

    propia = _ficha("Ferretería Sol", 300)
    comp = comparar(propia, [_ficha(f"F{i}", 20 + i) for i in range(4)], "Comas")
    assert comp.puesto_resenas == 1
    assert not any(
        b.id.startswith("competencia")
        for b in diagnosticar(perfil(), None, propia, comp)
    )
    assert "con más reseñas" in a_html(
        armar_plan(perfil(), ()), ficha=propia, competencia=comp
    )
    corta = comparar(propia, [_ficha("F1", 900), _ficha("F2", 900)], "Comas")
    assert not corta.suficiente
    assert "Tú frente" not in a_html(
        armar_plan(perfil(), ()), ficha=propia, competencia=corta
    )


def test_cli_con_competidores(tmp_path: Path) -> None:
    import json as _json

    ficha = tmp_path / "ficha.json"
    ficha.write_text(
        _json.dumps(
            {
                "name": "Ferretería Sol",
                "place_id": "sol",
                "phone_e164": "+51998186179",
                "rating": 4.5,
                "review_count": 5,
                "website": "https://ferresol.pe",
            }
        ),
        encoding="utf-8",
    )
    comp = tmp_path / "comp.json"
    comp.write_text(
        _json.dumps(
            {
                "results": [
                    {
                        "name": f"F{i}",
                        "place_id": f"f{i}",
                        "review_count": 50 + i,
                        "rating": 4.6,
                    }
                    for i in range(5)
                ]
            }
        ),
        encoding="utf-8",
    )
    portada = tmp_path / "portada.html"
    portada.write_text(HTML_BUENO, encoding="utf-8")
    salida = tmp_path / "plan.html"
    assert (
        main(
            [
                "--nombre",
                "Ferretería Sol",
                "--rubro",
                "construccion",
                "--ciudad",
                "Lima",
                "--zona",
                "Los Olivos",
                "--producto",
                "Materiales",
                "--cliente",
                "maestros",
                "--ficha",
                str(ficha),
                "--competidores",
                str(comp),
                "--html",
                str(portada),
                "-o",
                str(salida),
            ]
        )
        == 0
    )
    contenido = salida.read_text(encoding="utf-8")
    assert "Tus competidores en Los Olivos tienen 52 reseñas; tú, 5" in contenido
