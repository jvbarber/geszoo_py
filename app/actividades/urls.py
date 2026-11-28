from django.urls import path

from . import views

app_name = "actividades"

urlpatterns = [
    path("", views.Lista.as_view(), name="lista"),
    path("nueva/<str:categoria>/", views.Nueva.as_view(), name="nueva"),
    path("<int:pk>/", views.sesion, name="sesion"),
    path("<int:pk>/participacion/<int:participacion>/", views.evaluar, name="evaluar"),
]
