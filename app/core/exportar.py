"""
Exportaciones comunes: CSV (para hojas de cálculo) e informes PDF con tablas, indicadores
y gráficos, generados en el servidor con ReportLab para poder enviarlos a terceros
(inspecciones, veterinarios externos…). El PDF lleva cabecera con la empresa, el título,
los filtros aplicados, la fecha de generación y el número de página.

    return pdf_respuesta("pesos", _("Pesos"), [
        Kpis([(_("Individuos"), "12"), (_("Media"), "41,2 kg")]),
        Grafico(_("Evolución"), etiquetas, [Serie("Luna", valores)]),
        Tabla([_("Fecha"), _("Peso")], filas),
    ], request=request, filtros=[(_("Equipo"), "Delfines")])
"""
import csv
import datetime as dt
import io
from dataclasses import dataclass, field
from decimal import Decimal

from django.http import HttpResponse
from django.utils import formats, timezone
from django.utils.text import slugify
from django.utils.translation import gettext as _

MAX_FILAS_CSV = 100_000
MAX_FILAS_PDF = 5_000
PALETA = ["#0d8078", "#f59f00", "#1c7ed6", "#ae3ec9", "#f76707", "#2f9e44", "#d63939", "#1098ad", "#74b816",
          "#868e96"]


def texto(valor):
    """Valor legible y localizado para una celda."""
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return _("Sí") if valor else _("No")
    if isinstance(valor, Decimal):
        valor = int(valor) if valor == valor.to_integral_value() else valor.normalize()
    if isinstance(valor, (dt.datetime, dt.date, dt.time, Decimal, float, int)):
        if isinstance(valor, dt.datetime) and timezone.is_aware(valor):
            valor = timezone.localtime(valor)
        return formats.localize(valor, use_l10n=True)
    return str(valor)


def nombre_fichero(base, extension):
    return f"geszoo-{slugify(str(base)) or 'informe'}-{timezone.localdate():%Y%m%d}.{extension}"


# ---------------------------------------------------------------------------------- CSV
def csv_respuesta(base, cabeceras, filas):
    """CSV con BOM y «;» como separador: se abre bien en Excel/LibreOffice en español."""
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre_fichero(base, "csv")}"'
    respuesta.write("﻿")
    escritor = csv.writer(respuesta, delimiter=";")
    escritor.writerow([str(c) for c in cabeceras])
    for i, fila in enumerate(filas):
        if i >= MAX_FILAS_CSV:
            break
        escritor.writerow([texto(v) for v in fila])
    return respuesta


# ---------------------------------------------------------------------------------- PDF
@dataclass
class Tabla:
    cabeceras: list
    filas: list
    titulo: str = ""
    anchos: list | None = None      # proporciones relativas por columna


@dataclass
class Serie:
    nombre: str
    valores: list                   # números o None (hueco)
    color: str | None = None
    discontinua: bool = False       # p. ej. límites mínimo/máximo


@dataclass
class Grafico:
    titulo: str
    etiquetas: list                 # eje X (textos)
    series: list = field(default_factory=list)
    tipo: str = "lineas"            # lineas | barras
    unidad: str = ""
    alto: int = 190
    clave: str = ""                 # = data-grafico-pdf del <canvas> que lo muestra en pantalla


@dataclass
class Kpis:
    valores: list                   # [(etiqueta, valor)]


@dataclass
class Parrafo:
    texto: str
    estilo: str = "Normal"


def _color(hexa):
    from reportlab.lib import colors

    return colors.HexColor(hexa)


def _grafico(g, ancho):
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.charts.legends import Legend
    from reportlab.graphics.charts.linecharts import HorizontalLineChart
    from reportlab.graphics.shapes import Drawing, String

    n = len(g.etiquetas)
    alto_leyenda = 16 * ((len(g.series) + 2) // 3) if len(g.series) > 1 else 0
    d = Drawing(ancho, g.alto + 30 + alto_leyenda)
    d.add(String(0, g.alto + 16 + alto_leyenda, g.titulo, fontName="Helvetica-Bold", fontSize=10))
    grafico = VerticalBarChart() if g.tipo == "barras" else HorizontalLineChart()
    grafico.x, grafico.y = 34, 24 + alto_leyenda
    grafico.width, grafico.height = ancho - 44, g.alto - 30
    datos = [[(v if v is not None else None) for v in s.valores] for s in g.series] or [[0]]
    if g.tipo == "barras":
        datos = [[v or 0 for v in fila] for fila in datos]
    grafico.data = datos
    paso = max(1, n // 12)
    grafico.categoryAxis.categoryNames = [str(e) if i % paso == 0 else "" for i, e in enumerate(g.etiquetas)]
    grafico.categoryAxis.labels.fontSize = 6.5
    grafico.categoryAxis.labels.angle = 30 if n > 8 else 0
    grafico.categoryAxis.labels.boxAnchor = "ne" if n > 8 else "n"
    grafico.valueAxis.labels.fontSize = 7
    grafico.valueAxis.visibleGrid = True
    grafico.valueAxis.gridStrokeColor = _color("#e6ecea")
    valores = [v for fila in datos for v in fila if v is not None]
    if valores:
        minimo, maximo = min(valores), max(valores)
        if g.tipo == "barras" or minimo >= 0 and minimo < maximo * 0.4:
            minimo = 0
        margen = (maximo - minimo) * 0.08 or 1
        grafico.valueAxis.valueMin = minimo - (0 if minimo == 0 else margen)
        grafico.valueAxis.valueMax = maximo + margen
    for i, s in enumerate(g.series):
        color = _color(s.color or PALETA[i % len(PALETA)])
        if g.tipo == "barras":
            grafico.bars[i].fillColor = color
            grafico.bars[i].strokeColor = None
        else:
            grafico.lines[i].strokeColor = color
            grafico.lines[i].strokeWidth = 1.2 if s.discontinua else 1.6
            if s.discontinua:
                grafico.lines[i].strokeDashArray = (4, 3)
    d.add(grafico)
    if len(g.series) > 1:
        ley = Legend()
        ley.x, ley.y = 34, alto_leyenda
        ley.columnMaximum = (len(g.series) + 2) // 3 or 1
        ley.deltax = (ancho - 44) / 3
        ley.fontSize = 7.5
        ley.alignment = "right"
        ley.colorNamePairs = [(_color(s.color or PALETA[i % len(PALETA)]), str(s.nombre)[:40])
                              for i, s in enumerate(g.series)]
        d.add(ley)
    return d


# ------------------------------------------------------- gráficos tal y como se ven en pantalla
MAX_GRAFICOS_PANTALLA = 40
MAX_BYTES_GRAFICO = 3 * 1024 * 1024


@dataclass
class GraficoPantalla:
    """Imagen de un gráfico tal y como lo ve el usuario (con las series que haya ocultado,
    el rango elegido…), enviada por el navegador al pedir el PDF (static/js/app.js)."""
    png: bytes
    ancho: int
    alto: int
    ocultas: list = field(default_factory=list)


def graficos_de_pantalla(request):
    """{clave: GraficoPantalla} del POST «graficos». Cada imagen se valida y se vuelve a
    codificar con Pillow (nunca se incrusta lo recibido tal cual). Lo no válido se ignora."""
    import base64
    import json

    if request is None or request.method != "POST":
        return {}
    try:
        lista = json.loads(request.POST.get("graficos") or "[]")
    except ValueError:
        return {}
    salida = {}
    if not isinstance(lista, list):
        return salida
    for g in lista[:MAX_GRAFICOS_PANTALLA]:
        if not isinstance(g, dict):
            continue
        clave = str(g.get("clave") or "")[:80]
        datos = str(g.get("png") or "")
        ocultas = [str(x)[:100] for x in (g.get("ocultas") or []) if isinstance(x, (str, int, float))][:50]
        png = None
        if datos.startswith("data:image/png;base64,"):
            try:
                crudo = base64.b64decode(datos.split(",", 1)[1], validate=True)
                if len(crudo) <= MAX_BYTES_GRAFICO:
                    png = _png_limpio(crudo)
            except (ValueError, OSError):
                png = None
        if clave and png:
            salida[clave] = GraficoPantalla(png[0], png[1], png[2], ocultas)
        elif clave and ocultas:
            salida[clave] = GraficoPantalla(b"", 0, 0, ocultas)
    return salida


def _png_limpio(crudo):
    """(png, ancho, alto) re-codificado sobre fondo blanco, o None si no es una imagen válida."""
    from PIL import Image

    with Image.open(io.BytesIO(crudo)) as img:
        img.verify()
    with Image.open(io.BytesIO(crudo)) as img:
        if img.format != "PNG" or img.width > 6000 or img.height > 6000 or img.width < 10 or img.height < 10:
            return None
        img = img.convert("RGBA")
        fondo = Image.new("RGB", img.size, "white")
        fondo.paste(img, mask=img.getchannel("A"))
        salida = io.BytesIO()
        fondo.save(salida, "PNG", optimize=True)
        return salida.getvalue(), img.width, img.height


def _grafico_pantalla(g, pantalla, ancho):
    """Título + imagen del gráfico como se ve, a todo el ancho y sin pasar de 10 cm de alto."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph

    alto = ancho * pantalla.alto / pantalla.ancho
    tope = 100 * mm
    w, h = (ancho, alto) if alto <= tope else (ancho * tope / alto, tope)
    titulo = Paragraph(f"<b>{_escapar(g.titulo)}</b>", ParagraphStyle("gt", fontName="Helvetica-Bold", fontSize=10,
                                                                      leading=13, spaceAfter=3))
    return [titulo, Image(io.BytesIO(pantalla.png), width=w, height=h)]


def _escapar(texto):
    return str(texto).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pdf_bytes(titulo, bloques, empresa="", filtros=(), horizontal=False, pantalla=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    pagina = landscape(A4) if horizontal else A4
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=pagina, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=22 * mm,
                            bottomMargin=16 * mm, title=str(titulo), author="GesZoo")
    ancho = pagina[0] - 28 * mm
    estilos = getSampleStyleSheet()
    celda = ParagraphStyle("celda", parent=estilos["Normal"], fontSize=7.5, leading=9)
    cabecera_celda = ParagraphStyle("cab", parent=celda, fontName="Helvetica-Bold", textColor=colors.white)
    generado = timezone.localtime()
    verde = _color("#0d8078")

    def decorar(canvas, documento):
        canvas.saveState()
        canvas.setFillColor(_color("#0e2f2c"))
        canvas.rect(0, pagina[1] - 14 * mm, pagina[0], 14 * mm, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 11)
        canvas.drawString(14 * mm, pagina[1] - 9 * mm, "GesZoo")
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(pagina[0] - 14 * mm, pagina[1] - 9 * mm, str(empresa or ""))
        canvas.setFillColor(colors.grey)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(14 * mm, 9 * mm, _("Generado el %(fecha)s") % {
            "fecha": formats.date_format(generado, "SHORT_DATETIME_FORMAT")})
        canvas.drawRightString(pagina[0] - 14 * mm, 9 * mm, _("Página %(n)s") % {"n": documento.page})
        canvas.restoreState()

    historia = [Paragraph(str(titulo), ParagraphStyle("t", parent=estilos["Title"], alignment=0, fontSize=17,
                                                       textColor=_color("#0e2f2c"), spaceAfter=4))]
    if filtros:
        historia.append(Paragraph(" · ".join(f"<b>{k}:</b> {v}" for k, v in filtros if v not in (None, "")),
                                  ParagraphStyle("f", parent=estilos["Normal"], fontSize=8.5,
                                                 textColor=colors.HexColor("#555555"))))
    historia.append(Spacer(1, 6))
    for b in bloques:
        if isinstance(b, Parrafo):
            historia += [Paragraph(b.texto, estilos[b.estilo]), Spacer(1, 4)]
        elif isinstance(b, Kpis):
            n = max(1, len(b.valores))
            kpi = ParagraphStyle("kpi", parent=celda, leading=17)
            datos = [[Paragraph(f"<font size=7 color='#666666'>{str(e).upper()}</font><br/>"
                                f"<font size=14><b>{v}</b></font>", kpi) for e, v in b.valores]]
            t = Table(datos, colWidths=[ancho / n] * n)
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), _color("#eef6f4")),
                                   ("BOX", (0, 0), (-1, -1), 0.5, colors.white),
                                   ("INNERGRID", (0, 0), (-1, -1), 3, colors.white),
                                   ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            historia += [t, Spacer(1, 8)]
        elif isinstance(b, Grafico):
            vista = (pantalla or {}).get(b.clave) if b.clave else None
            if vista is not None and vista.png:
                historia += [KeepTogether(_grafico_pantalla(b, vista, ancho)), Spacer(1, 8)]
                continue
            if vista is not None and vista.ocultas:
                # Sin imagen válida: al menos sin las series que el usuario ocultó.
                b = Grafico(b.titulo, b.etiquetas, [x for x in b.series if str(x.nombre) not in vista.ocultas],
                            b.tipo, b.unidad, b.alto, b.clave)
            historia += [KeepTogether([_grafico(b, ancho)]), Spacer(1, 8)]
        elif isinstance(b, Tabla):
            if b.titulo:
                historia.append(Paragraph(f"<b>{b.titulo}</b>", estilos["Heading4"]))
            filas = list(b.filas)
            recortado = len(filas) > MAX_FILAS_PDF
            filas = filas[:MAX_FILAS_PDF]
            datos = [[Paragraph(str(c), cabecera_celda) for c in b.cabeceras]]
            datos += [[Paragraph(texto(v).replace("&", "&amp;").replace("<", "&lt;"), celda) for v in f]
                      for f in filas]
            prop = b.anchos or [1] * len(b.cabeceras)
            total = sum(prop)
            t = Table(datos, colWidths=[ancho * p / total for p in prop], repeatRows=1)
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), verde),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, _color("#f4f8f7")]),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, _color("#dfe7e5")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            historia += [t, Spacer(1, 8)]
            if recortado:
                historia.append(Paragraph(_("Se muestran las primeras %(n)s filas; usa CSV para el listado completo.")
                                          % {"n": MAX_FILAS_PDF}, estilos["Italic"]))
            if not filas:
                historia.append(Paragraph(_("Sin datos para los filtros elegidos."), estilos["Italic"]))
    doc.build(historia, onFirstPage=decorar, onLaterPages=decorar)
    return buf.getvalue()


def pdf_respuesta(base, titulo, bloques, request=None, filtros=(), horizontal=False):
    """PDF para descargar. Si el navegador envía los gráficos tal y como se ven (POST
    «graficos»), se usan en lugar de dibujarlos de nuevo en el servidor."""
    empresa = getattr(request, "empresa", None) if request is not None else None
    respuesta = HttpResponse(pdf_bytes(titulo, bloques, empresa or "", filtros, horizontal,
                                       pantalla=graficos_de_pantalla(request)),
                             content_type="application/pdf")
    respuesta["Content-Disposition"] = f'inline; filename="{nombre_fichero(base, "pdf")}"'
    return respuesta


def formato_pedido(request):
    """«csv», «pdf» o None según ?exportar=…"""
    valor = (request.GET.get("exportar") or "").lower()
    return valor if valor in ("csv", "pdf") else None
