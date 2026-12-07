"""Resolución de la configuración efectiva del diario para un individuo."""
from dataclasses import dataclass, field

from .models import MAX_ENTRENADORES, MIN_ENTRENADORES, Comportamiento, ConfiguracionDiario


@dataclass
class ConfigEfectiva:
    entrenadores_min: int = MIN_ENTRENADORES
    entrenadores_max: int = MAX_ENTRENADORES
    duracion_defecto: int = 15
    pedir_tipo_sesion: bool = False
    pedir_interacciones: bool = False
    comportamientos: list = field(default_factory=list)   # Comportamiento ordenados
    origen: dict = field(default_factory=dict)            # campo -> nivel del que viene

    def por_bloque(self):
        from .models import BLOQUE_INFO, BLOQUES

        grupos = {c: [] for c, *_r in BLOQUES}
        for c in self.comportamientos:
            grupos[c.bloque].append(c)
        return [(BLOQUE_INFO[c], grupos[c]) for c, *_r in BLOQUES if grupos[c]]


CAMPOS = ("entrenadores_min", "entrenadores_max", "duracion_defecto", "pedir_tipo_sesion", "pedir_interacciones")


def niveles(individuo=None, equipo=None, departamento=None):
    """Configuraciones existentes de arriba abajo para el destino dado."""
    if individuo is not None:
        equipo = individuo.equipo
    if equipo is not None:
        departamento = equipo.departamento
    filtros = []
    if departamento is not None:
        filtros.append(("departamento", {"departamento": departamento}))
    if equipo is not None:
        filtros.append(("equipo", {"equipo": equipo}))
    if individuo is not None:
        filtros.append(("individuo", {"individuo": individuo}))
    salida = []
    for nivel, f in filtros:
        cfg = ConfiguracionDiario.objects.filter(**f).prefetch_related("reglas").first()
        salida.append((nivel, cfg))
    return salida


def resolver(individuo=None, equipo=None, departamento=None, hasta=None):
    """Configuración efectiva. `hasta`: detenerse ANTES de ese nivel (para mostrar lo heredado)."""
    ef = ConfigEfectiva()
    incluidos = set()
    for nivel, cfg in niveles(individuo, equipo, departamento):
        if nivel == hasta:
            break
        if cfg is None:
            continue
        for campo in CAMPOS:
            valor = getattr(cfg, campo)
            if valor is not None:
                setattr(ef, campo, valor)
                ef.origen[campo] = nivel
        for regla in cfg.reglas.all():
            (incluidos.add if regla.incluir else incluidos.discard)(regla.comportamiento_id)
    ef.entrenadores_min = max(1, ef.entrenadores_min)
    ef.entrenadores_max = max(ef.entrenadores_min, ef.entrenadores_max)
    ef.comportamientos = list(Comportamiento.objects.filter(pk__in=incluidos, activo=True))
    return ef
