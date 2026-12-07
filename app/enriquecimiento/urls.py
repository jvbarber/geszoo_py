from django.urls import path

from . import views, visual

app_name = "enriquecimiento"

urlpatterns = [
    path("", visual.calendario, name="calendario"),
    path("dia/", visual.dia, name="dia"),
    path("individuos/", visual.por_individuo, name="individuos"),
    path("individuo/<int:pk>/", visual.por_individuo, name="individuo"),
    path("actividades/", views.Actividades.as_view(), name="actividades"),
    path("actividades/nueva/", views.NuevaActividad.as_view(), name="nueva_actividad"),
    path("planes/", views.Planes.as_view(), name="planes"),
    path("planes/nuevo/", views.NuevoPlan.as_view(), name="nuevo_plan"),
    path("planes/<int:pk>/", views.plan, name="plan"),
    path("planes/<int:pk>/regenerar/", views.regenerar, name="regenerar"),
    path("sesion/<int:pk>/", views.marcar, name="marcar"),
]
