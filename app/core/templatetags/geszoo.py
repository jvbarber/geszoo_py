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
