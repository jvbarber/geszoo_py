from django.urls import path

from core.vistas import visual_o_tabla

from . import views, visual

app_name = "instalaciones"

urlpatterns = [
    path("", visual_o_tabla(visual.lista, views.Lista), name="lista"),
    path("nueva/", views.Nueva.as_view(), name="nueva"),
    path("controles/", visual_o_tabla(visual.controles, views.Controles), name="controles"),
    path("<int:pk>/informe/", visual.informe, name="informe"),
    path("<int:pk>/", views.ficha, name="ficha"),
    path("<int:pk>/editar/", views.Editar.as_view(), name="editar"),
    path("<int:pk>/parametros/", views.parametros, name="parametros"),
    path("<int:pk>/control/", views.nuevo_control, name="nuevo_control"),
    path("<int:pk>/grafico/<int:parametro>.json", views.grafico, name="grafico"),
]
