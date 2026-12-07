from django.urls import path

from . import views

app_name = "organizacion"

urlpatterns = [
    path("", views.arbol, name="arbol"),
    path("<str:nivel>/nuevo/en/<int:padre_id>/", views.crear_nodo, name="crear"),
    path("<str:nivel>/<int:pk>/editar/", views.EditarNodo.as_view(), name="editar"),
    path("personal/", views.ListaPersonal.as_view(), name="lista_personal"),
    path("personal/nuevo/", views.personal, name="nuevo_personal"),
    path("personal/<int:pk>/", views.personal, name="personal"),
    path("empresas/", views.empresas, name="empresas"),
    path("empresas/nueva/", views.crear_empresa, name="crear_empresa"),
    path("empresas/<int:pk>/editar/", views.EditarEmpresa.as_view(), name="editar_empresa"),
    path("empresas/elegir/", views.elegir_empresa, name="elegir_empresa"),
]
