"""Informe del individuo en PDF (para veterinarios externos, traslados o inspecciones):
datos e identificaciones, ficha médica, peso con gráfica, dieta vigente, consumo de los
últimos 30 días, medicación activa, lesiones y registros de salud recientes."""
import datetime as dt

from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from core.exportar import Grafico, Kpis, Parrafo, Serie, Tabla, pdf_respuesta


@login_required
def informe(request, pk):
    from alimentacion.models import Dieta, RegistroAlimentacion
    from salud.models import FichaMedica, Lesion, Pauta, Peso, RegistroSalud

    from .views import obtener

    ind = obtener(request, pk)
    u = request.user
    hoy = timezone.localdate()
    dias = int(request.GET.get("dias") or 365) if (request.GET.get("dias") or "365").isdigit() else 365
    desde = hoy - dt.timedelta(days=dias)
    bloques = []
    edad = ind.edad if getattr(ind, "edad", None) is not None else None
    datos = [[_("Especie"), f"{ind.especie}" + (f" ({ind.especie.nombre_cientifico})"
                                               if getattr(ind.especie, "nombre_cientifico", "") else "")],
             [_("Sexo"), ind.get_sexo_display()],
             [_("Nacimiento"), " · ".join(str(x) for x in (ind.fecha_nacimiento.strftime("%d/%m/%Y")
                                                            if ind.fecha_nacimiento else "", ind.lugar_nacimiento,
                                                            _("%(n)s años") % {"n": edad} if edad is not None else "")
                                         if x)],
             [_("Equipo"), ind.equipo], [_("Estado"), ind.get_estado_display()]]
    datos += [[i.tipo.nombre, i.valor] for i in ind.identificaciones.select_related("tipo")]
    bloques.append(Tabla([_("Dato"), _("Valor")], datos, titulo=_("Datos del individuo"), anchos=[1, 3]))
    if u.puede("fichas_medicas", "ver"):
        ficha = FichaMedica.objects.filter(individuo=ind).first()
        if ficha:
            filas = [[str(FichaMedica._meta.get_field(c).verbose_name).capitalize(), getattr(ficha, c)]
                     for c in ("alergias", "enfermedades_cronicas", "antecedentes", "vacunacion", "veterinario",
                               "notas") if getattr(ficha, c)]
            if filas:
                bloques.append(Tabla([_("Ficha médica"), ""], filas, anchos=[1, 3]))
    if u.puede("peso", "ver"):
        pesos = list(Peso.objects.filter(individuo=ind, fecha__gte=desde).order_by("fecha"))
        if pesos:
            bloques.append(Grafico(_("Peso (kg)"), [p.fecha.strftime("%d/%m/%y") for p in pesos],
                                   [Serie(ind.nombre, [float(p.peso_kg) for p in pesos])], alto=150, clave="peso"))
            bloques.append(Kpis([(_("Último peso"), f"{pesos[-1].peso_kg.normalize()} kg"),
                                 (_("Fecha"), pesos[-1].fecha.strftime("%d/%m/%Y")),
                                 (_("Pesajes en el periodo"), len(pesos))]))
    if u.puede("dietas", "ver"):
        dieta = Dieta.vigente(ind, hoy)
        if dieta:
            filas = [[t.nombre, t.hora, l.alimento, l.cantidad, l.get_unidad_display(), l.kcal]
                     for t in dieta.tomas.prefetch_related("lineas__alimento") for l in t.lineas.all()]
            bloques.append(Tabla([_("Toma"), _("Hora"), _("Alimento"), _("Cantidad"), _("Unidad"), _("kcal")], filas,
                                 titulo=_("Dieta vigente desde %(f)s") % {"f": dieta.fecha_inicio.strftime("%d/%m/%Y")}))
    if u.puede("alimentacion", "ver"):
        dias_consumo = [hoy - dt.timedelta(days=d) for d in range(29, -1, -1)]
        por_dia = {r["fecha"]: r for r in RegistroAlimentacion.objects.filter(
            individuo=ind, fecha__in=dias_consumo).values("fecha").annotate(p=Sum("pautado_g"), c=Sum("consumido_g"))}
        valores = [round(float(por_dia[d]["c"] or 0) / float(por_dia[d]["p"]) * 100) if d in por_dia and
                   por_dia[d]["p"] else None for d in dias_consumo]
        if any(v is not None for v in valores):
            bloques.append(Grafico(_("Consumo sobre lo pautado, últimos 30 días (%)"),
                                   [d.strftime("%d/%m") for d in dias_consumo],
                                   [Serie(_("Consumo"), valores, "#f76707")], tipo="barras", alto=130))
    if u.puede("medicacion", "ver"):
        pautas = Pauta.objects.filter(individuo=ind, estado="activa").select_related("producto")
        if pautas:
            bloques.append(Tabla([_("Tipo"), _("Producto"), _("Pauta"), _("Inicio"), _("Fin"), _("Motivo")],
                                 [[p.get_tipo_display(), p.producto, p.pauta_texto, p.fecha_inicio, p.fecha_fin,
                                   p.motivo] for p in pautas], titulo=_("Medicación y suplementación activas"),
                                 anchos=[1, 1.6, 2.4, 1, 1, 2]))
    if u.puede("fichas_medicas", "ver"):
        lesiones = Lesion.objects.filter(individuo=ind, fecha_inicio__gte=desde).order_by("-fecha_inicio")
        if lesiones:
            bloques.append(Tabla([_("Fecha"), _("Zona"), _("Gravedad"), _("Descripción"), _("Alta")],
                                 [[l.fecha_inicio, l.zona, l.get_gravedad_display(), l.descripcion, l.fecha_fin]
                                  for l in lesiones], titulo=_("Lesiones"), anchos=[1, 1.4, 1, 4, 1]))
        registros = RegistroSalud.objects.filter(individuo=ind, fecha__gte=desde).order_by("-fecha")[:40]
        if registros:
            bloques.append(Tabla([_("Fecha"), _("Tipo"), _("Título"), _("Resultado"), _("Veterinario")],
                                 [[r.fecha, r.get_tipo_display(), r.titulo, r.resultado, r.veterinario]
                                  for r in registros], titulo=_("Registros de salud"), anchos=[1, 1.4, 2, 3.5, 1.4]))
    if len(bloques) == 1:
        bloques.append(Parrafo(_("No hay más datos que puedas consultar para este individuo.")))
    return pdf_respuesta(f"informe-{ind.nombre}", _("Informe de %(nombre)s") % {"nombre": ind.nombre}, bloques,
                         request=request, filtros=[(_("Periodo"), _("últimos %(n)s días") % {"n": dias})])
