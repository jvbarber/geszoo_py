"""Pruebas de aislamiento entre empresas, ámbitos y permisos efectivos.
Ejecutar:  docker compose run --rm -e GESZOO_TESTS=1 web python manage.py test"""
from django.test import TestCase

from cuentas import ambito
from cuentas.catalogo import sincronizar_permisos
from cuentas.models import AmbitoUsuario, AsignacionRol, ExcepcionPermiso, Permiso, Rol, Usuario
from organizacion.models import Departamento, Division, Empresa, Equipo, Sede


def organigrama(nombre):
    e = Empresa.objects.create(nombre=nombre)
    s = Sede.objects.create(empresa=e, nombre=f"{nombre} sede")
    d = Division.objects.create(sede=s, nombre="Mamíferos")
    dep = Departamento.objects.create(division=d, nombre="Marinos")
    eq1 = Equipo.objects.create(departamento=dep, nombre="Delfines")
    eq2 = Equipo.objects.create(departamento=dep, nombre="Leones marinos")
    return e, s, d, dep, eq1, eq2


class PermisosTests(TestCase):
    def setUp(self):
        sincronizar_permisos()
        self.e, self.s, self.d, self.dep, self.eq1, self.eq2 = organigrama("Zoo A")
        self.usuario = Usuario.objects.create_user("cuidador@a.test", "x", nombre="Ana", empresa=self.e)

    def test_roles_y_excepciones(self):
        rol = Rol.objects.create(nombre="Cuidador")
        rol.permisos.set(Permiso.objects.filter(codigo__in=["individuos.ver", "individuos.editar"]))
        AsignacionRol.objects.create(usuario=self.usuario, rol=rol)
        self.assertTrue(self.usuario.tiene("individuos.editar"))
        ExcepcionPermiso.objects.create(usuario=self.usuario, tipo="denegar",
                                        permiso=Permiso.objects.get(codigo="individuos.editar"))
        ExcepcionPermiso.objects.create(usuario=self.usuario, tipo="conceder",
                                        permiso=Permiso.objects.get(codigo="dietas.crear"))
        self.usuario.olvidar_permisos()
        self.assertFalse(self.usuario.tiene("individuos.editar"))
        self.assertTrue(self.usuario.tiene("dietas.crear"))
        self.assertTrue(self.usuario.tiene("individuos.ver"))

    def test_admin_empresa_tiene_todo(self):
        self.usuario.es_admin_empresa = True
        self.assertTrue(self.usuario.tiene("roles.crear"))


class AmbitoTests(TestCase):
    def setUp(self):
        self.a = organigrama("Zoo A")
        self.b = organigrama("Zoo B")
        self.u = Usuario.objects.create_user("eq@a.test", "x", nombre="Eva", empresa=self.a[0])

    def test_ambito_equipo(self):
        AmbitoUsuario.objects.create(usuario=self.u, nivel="equipo", empresa=self.a[0], equipo=self.a[4])
        equipos = ambito.nodos_permitidos(self.u, Equipo)
        self.assertEqual(list(equipos), [self.a[4]])

    def test_ambito_departamento_incluye_sus_equipos(self):
        AmbitoUsuario.objects.create(usuario=self.u, nivel="departamento", empresa=self.a[0], departamento=self.a[3])
        self.assertEqual(set(ambito.nodos_permitidos(self.u, Equipo)), {self.a[4], self.a[5]})

    def test_otra_empresa_nunca(self):
        AmbitoUsuario.objects.create(usuario=self.u, nivel="empresa", empresa=self.a[0])
        self.assertFalse(ambito.nodos_permitidos(self.u, Equipo).filter(empresa=self.b[0]).exists())

    def test_sin_ambito_no_ve_nada(self):
        self.assertFalse(ambito.nodos_permitidos(self.u, Equipo).exists())
