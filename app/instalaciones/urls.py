from django.urls import path

from . import views

app_name = "instalaciones"

urlpatterns = [
    path("", views.Lista.as_view(), name="lista"),
    path("nueva/", views.Nueva.as_view(), name="nueva"),
    path("controles/", views.Controles.as_view(), name="controles"),
    path("<int:pk>/", views.ficha, name="ficha"),
    path("<int:pk>/editar/", views.Editar.as_view(), name="editar"),
    path("<int:pk>/parametros/", views.parametros, name="parametros"),
    path("<int:pk>/control/", views.nuevo_control, name="nuevo_control"),
    path("<int:pk>/grafico/<int:parametro>.json", views.grafico, name="grafico"),
]
