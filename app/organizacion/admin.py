from django.contrib import admin

from .models import Departamento, Division, Empresa, Equipo, Sede

for modelo in (Empresa, Sede, Division, Departamento, Equipo):
    admin.site.register(modelo)
