"""Aplicación Celery de GesZoo. Las tareas viven en <app>/tareas.py."""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "geszoo.settings")

app = Celery("geszoo")
app.config_from_object("django.conf:settings", namespace="CELERY")
# Nuestros módulos de tareas se llaman «tareas», no «tasks».
app.autodiscover_tasks(related_name="tareas")
