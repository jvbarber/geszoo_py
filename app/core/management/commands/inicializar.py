"""
Deja la aplicación lista tras cada arranque (idempotente):
  - sincroniza el catálogo de permisos (cuentas.catalogo) con la BD;
  - crea el administrador global la primera vez, si GESZOO_ADMIN_EMAIL y
    GESZOO_ADMIN_PASSWORD están en el .env (después conviene quitarlos).
"""
import os

from django.core.management.base import BaseCommand
from django.db import transaction

from cuentas.catalogo import sincronizar_permisos
from cuentas.models import Usuario


class Command(BaseCommand):
    help = "Catálogo de permisos y administrador global inicial."

    @transaction.atomic
    def handle(self, *args, **opciones):
        n = sincronizar_permisos()
        self.stdout.write(f"Permisos en catálogo: {n}")
        email = os.environ.get("GESZOO_ADMIN_EMAIL", "").strip().lower()
        clave = os.environ.get("GESZOO_ADMIN_PASSWORD", "")
        if email and clave and not Usuario.objects.filter(es_admin_global=True).exists():
            Usuario.objects.create_superuser(email=email, password=clave, nombre="Administrador")
            self.stdout.write(self.style.SUCCESS(f"Administrador global creado: {email}"))
