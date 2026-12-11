"""Etiquetas de plantilla de la interfaz: avatares de individuos y personal."""
from django import template
from django.urls import reverse
from django.utils.html import format_html

register = template.Library()

# grupo de especie -> (color de fondo, icono)
GRUPOS = {
    "mamifero": ("#f59f00", "ti-paw"), "ave": ("#1c7ed6", "ti-feather"), "reptil": ("#2f9e44", "ti-paw"),
    "anfibio": ("#0ca678", "ti-droplet"), "pez": ("#1098ad", "ti-fish"), "invertebrado": ("#ae3ec9", "ti-bug"),
}


def _iniciales(texto):
    partes = [p for p in str(texto).split() if p]
    return ("".join(p[0] for p in partes[:2]) or "?").upper()


@register.simple_tag
def avatar(individuo, tam="md", clase=""):
    """Foto del individuo o, si no tiene, sus iniciales sobre el color de su grupo."""
    tamanos = {"xs": "avatar-xs", "sm": "avatar-sm", "md": "", "lg": "avatar-lg", "xl": "avatar-xl"}
    grupo = getattr(getattr(individuo, "especie", None), "grupo", "mamifero")
    color, _icono = GRUPOS.get(grupo, GRUPOS["mamifero"])
    if getattr(individuo, "foto", None):
        return format_html('<span class="avatar {} rounded-circle gz-avatar {}"><img src="{}" alt="{}" loading="lazy"></span>',
                           tamanos.get(tam, ""), clase, reverse("individuos:foto", args=[individuo.pk]), individuo.nombre)
    return format_html('<span class="avatar {} rounded-circle gz-avatar gz-grupo-{} {}" aria-hidden="true">{}</span>',
                       tamanos.get(tam, ""), grupo, clase, _iniciales(individuo.nombre))


@register.simple_tag
def icono_grupo(individuo):
    grupo = getattr(getattr(individuo, "especie", None), "grupo", "mamifero")
    return GRUPOS.get(grupo, GRUPOS["mamifero"])[1]


@register.simple_tag
def avatar_persona(persona, tam="sm"):
    tamanos = {"xs": "avatar-xs", "sm": "avatar-sm", "md": ""}
    return format_html('<span class="avatar {} rounded-circle gz-avatar-persona" title="{}">{}</span>',
                       tamanos.get(tam, ""), persona, _iniciales(persona))


@register.filter
def minutos(valor):
    """75 -> «1 h 15 min»."""
    try:
        valor = int(valor)
    except (TypeError, ValueError):
        return ""
    h, m = divmod(valor, 60)
    return f"{h} h {m} min" if h and m else (f"{h} h" if h else f"{m} min")


@register.simple_tag
def minigrafica(serie, color="#0d8078", ancho=120, alto=34):
    """Minigráfica SVG (sin JS ni estilos en línea, compatible con la CSP) a partir de
    «v1,v2,…» o de una lista de números."""
    if isinstance(serie, str):
        valores = [float(v) for v in serie.split(",") if v.strip()]
    else:
        valores = [float(v) for v in (serie or []) if v is not None]
    if len(valores) < 2:
        return ""
    mn, mx = min(valores), max(valores)
    rango = (mx - mn) or 1
    paso = (ancho - 4) / (len(valores) - 1)
    puntos = " ".join(f"{2 + i * paso:.1f},{alto - 3 - (v - mn) / rango * (alto - 6):.1f}"
                      for i, v in enumerate(valores))
    ultimo = puntos.split(" ")[-1].split(",")
    return format_html(
        '<svg class="gz-minigrafica" viewBox="0 0 {a} {h}" width="{a}" height="{h}" aria-hidden="true">'
        '<polyline fill="none" stroke="{c}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" '
        'points="{p}"/><circle cx="{x}" cy="{y}" r="3" fill="{c}"/></svg>',
        a=ancho, h=alto, c=color, p=puntos, x=ultimo[0], y=ultimo[1])


@register.filter
def porcentaje(parte, total):
    try:
        return round(float(parte) / float(total) * 100) if float(total) else 0
    except (TypeError, ValueError):
        return 0


@register.filter
def valoracion(valor_comportamiento):
    """Valor de un comportamiento del diario con sus decimales (0 o 1): «4», «3,5»."""
    v = valor_comportamiento
    return v.comportamiento.formatear(v.valor)


@register.filter
def etiqueta_evento(tipo):
    from seguridad.views import etiqueta_evento as etiqueta

    return etiqueta(tipo or "")


TONOS_ANILLO = {"ok": "#0d8078", "aviso": "#f59f00", "alerta": "#e03131", "": "#adb5bd"}


@register.simple_tag
def anillo(valor, tono="", tam=56, grosor=6):
    """Anillo de porcentaje en SVG (sin estilos en línea, válido con la CSP)."""
    r = (tam - grosor) / 2
    circ = 2 * 3.14159265 * r
    v = max(0, min(100, float(valor))) if valor is not None else 0
    texto = f"{int(round(float(valor)))}%" if valor is not None else "–"
    return format_html(
        '<svg class="gz-anillo" viewBox="0 0 {t} {t}" width="{t}" height="{t}" role="img" aria-label="{x}">'
        '<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="#e9efed" stroke-width="{g}"/>'
        '<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="{col}" stroke-width="{g}" stroke-linecap="{cap}" '
        'stroke-dasharray="{d} {circ}" transform="rotate(-90 {c} {c})"/>'
        '<text x="50%" y="50%" dominant-baseline="central" text-anchor="middle" class="gz-anillo-texto">{x}</text></svg>',
        t=tam, c=tam / 2, r=r, g=grosor, col=TONOS_ANILLO.get(tono or "", "#0d8078"), d=f"{circ * v / 100:.2f}", circ=f"{circ:.2f}",
        cap="round" if v > 0 else "butt",
        x=texto)
