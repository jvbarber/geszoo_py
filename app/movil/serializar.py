"""Representación JSON de los registros que maneja la tableta.

La misma forma sirve para la descarga inicial, para el resultado de cada operación y
para el valor «actual» que se devuelve en un conflicto. `modificado` es la marca que la
tableta reenvía como `base` cuando corrige un registro.
"""


def _d(valor):
    """Decimal/fecha/hora -> texto (o None)."""
    if valor is None:
        return None
    if hasattr(valor, "isoformat"):
        return valor.isoformat()
    if hasattr(valor, "normalize"):  # Decimal: sin ceros sobrantes y nunca en notación científica
        return format(valor.normalize(), "f")
    return str(valor)


def _usuario(u):
    return u.nombre_mostrar if u is not None else ""


def peso(p):
    return {"id": p.pk, "individuo": p.individuo_id, "fecha": _d(p.fecha), "peso_kg": _d(p.peso_kg),
            "notas": p.notas, "usuario": _usuario(p.usuario), "usuario_id": p.usuario_id,
            "modificado": _d(p.modificado)}


def alimentacion(r):
    return {"id": r.pk, "individuo": r.individuo_id, "fecha": _d(r.fecha), "toma": r.toma, "orden": r.orden_toma,
            "hora": r.hora.strftime("%H:%M") if r.hora else None, "alimento": r.alimento.nombre,
            "kcal_kg": _d(r.alimento.kcal_kg), "pautado_g": _d(r.pautado_g), "consumido_g": _d(r.consumido_g),
            "observaciones": r.observaciones, "usuario": _usuario(r.usuario), "modificado": _d(r.modificado)}


def administracion(a):
    p = a.pauta
    return {"id": a.pk, "individuo": p.individuo_id, "fecha": _d(a.fecha), "numero": a.numero,
            "veces": p.veces_dia, "toma": a.toma, "tipo": p.tipo, "producto": p.producto.nombre,
            "pauta": p.pauta_texto, "administrada": a.administrada,
            "hora_real": a.hora_real.strftime("%H:%M") if a.hora_real else None, "notas": a.notas,
            "usuario": _usuario(a.usuario), "modificado": _d(a.modificado)}


def sesion_enriquecimiento(s):
    act = s.actividad
    return {"id": s.pk, "fecha": _d(s.fecha), "orden": s.orden, "plan": s.plan.nombre, "actividad": act.nombre,
            "tipo": act.tipo, "tipo_nombre": str(act.get_tipo_display()), "descripcion": act.descripcion,
            "materiales": act.materiales, "duracion_min": act.duracion_min, "realizada": s.realizada,
            "valoracion": s.valoracion, "notas": s.notas, "usuario": _usuario(s.usuario),
            "modificado": _d(s.modificado)}


def control(c):
    valores = {}
    for v in c.valores.all():
        valores[str(v.parametro_id)] = (_d(v.valor_numero) if v.valor_numero is not None
                                        else v.valor_si_no if v.valor_si_no is not None else v.valor_texto)
    return {"id": c.pk, "instalacion": c.instalacion_id, "fecha_hora": _d(c.fecha_hora), "notas": c.notas,
            "incidencias": c.incidencias, "valores": valores, "usuario": _usuario(c.usuario),
            "usuario_id": c.usuario_id, "modificado": _d(c.modificado)}


def sesion(s):
    participantes = []
    for p in s.participaciones.all():
        participantes.append({
            "individuo": p.individuo_id, "valoracion": p.valoracion, "notas": p.notas,
            "evaluaciones": [{"conducta": e.conducta_id, "nivel": e.nivel, "notas": e.notas}
                             for e in p.evaluaciones.all()],
        })
    return {"id": s.pk, "tipo": s.tipo_id, "categoria": s.tipo.categoria, "tipo_nombre": s.tipo.nombre,
            "fecha": _d(s.fecha), "hora": s.hora.strftime("%H:%M") if s.hora else None,
            "duracion_min": s.duracion_min, "descripcion": s.descripcion, "participantes": participantes,
            "usuario": _usuario(s.responsable), "usuario_id": s.responsable_id, "modificado": _d(s.modificado)}


def seguimiento(s):
    return {"id": s.pk, "lesion": s.lesion_id, "fecha": _d(s.fecha), "evolucion": s.evolucion,
            "tratamiento": s.tratamiento, "fotos": len(s.fotos.all()), "usuario": _usuario(s.creado_por),
            "usuario_id": s.creado_por_id, "modificado": _d(s.modificado)}


def lesion(l):
    return {"id": l.pk, "individuo": l.individuo_id, "fecha_inicio": _d(l.fecha_inicio),
            "fecha_fin": _d(l.fecha_fin), "zona": l.zona, "descripcion": l.descripcion, "gravedad": l.gravedad,
            "causa": l.causa, "fotos": len([f for f in l.fotos.all() if f.seguimiento_id is None]),
            "seguimientos": [seguimiento(s) for s in l.seguimientos.all()],
            "usuario": _usuario(l.creado_por), "usuario_id": l.creado_por_id, "modificado": _d(l.modificado)}


def observacion(o):
    return {"id": o.pk, "individuo": o.individuo_id, "fecha_hora": _d(o.fecha_hora), "categoria": o.categoria,
            "texto": o.texto, "fotos": len(o.fotos.all()), "usuario": _usuario(o.usuario),
            "usuario_id": o.usuario_id, "modificado": _d(o.modificado)}


def foto(f):
    return {"id": f.pk, "individuo": f.individuo_id, "lesion": f.lesion_id, "seguimiento": f.seguimiento_id,
            "observacion": f.observacion_id, "fecha_hora": _d(f.fecha_hora), "nota": f.nota,
            "usuario": _usuario(f.usuario)}
