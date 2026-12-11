"""API externa: apagada por defecto; con las dos llaves, tokens con empresa, recursos e IPs."""
import datetime as dt

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from individuos.models import Especie, Individuo
from organizacion.models import Departamento, Division, Empresa, Equipo, Sede

from .models import ConfiguracionAPI, LlamadaAPI, TokenAPI


def empresa_con_individuo(nombre, animal):
    e = Empresa.objects.create(nombre=nombre)
    eq = Equipo.objects.create(departamento=Departamento.objects.create(
        division=Division.objects.create(sede=Sede.objects.create(empresa=e, nombre="S"), nombre="D"),
        nombre="Dep"), nombre="Eq")
    i = Individuo(nombre=animal, especie=Especie.objects.get_or_create(nombre="Delfín")[0], equipo=eq)
    i.asignar_nodo(eq)
    i.save()
    return e, i


class ApiTests(TestCase):
    def setUp(self):
        from django.core.cache import caches

        caches["seguridad"].clear()
        self.a, self.luna = empresa_con_individuo("Zoo A", "Luna")
        self.b, self.sol = empresa_con_individuo("Zoo B", "Sol")
        self.token, self.claro = TokenAPI.emitir(nombre="Inspección", empresa=self.a, recursos=["individuos"],
                                                 expira_en=timezone.now() + dt.timedelta(days=30))

    def get(self, ruta, token=None, **extra):
        cab = {"HTTP_AUTHORIZATION": f"Bearer {token or self.claro}"}
        cab.update(extra)
        return self.client.get(ruta, **cab)

    def test_apagada_por_defecto(self):
        r = self.get(reverse("api_v1:individuos"))
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["error"]["codigo"], "api_desactivada")
        self.assertEqual(LlamadaAPI.objects.get().resultado, "api_desactivada")
        self.assertFalse(ConfiguracionAPI.estado()["activa"])

    def test_interruptor_sin_permiso_del_servidor_no_basta(self):
        c = ConfiguracionAPI.actual()
        c.habilitada = True
        c.save()
        self.assertEqual(self.get(reverse("api_v1:individuos")).status_code, 503)

    @override_settings(API_PERMITIDA=True)
    def test_con_las_dos_llaves(self):
        c = ConfiguracionAPI.actual()
        c.habilitada = True
        c.save()
        r = self.get(reverse("api_v1:individuos"))
        self.assertEqual(r.status_code, 200)
        nombres = [x["nombre"] for x in r.json()["datos"]]
        self.assertEqual(nombres, ["Luna"])                      # nunca datos de otra empresa
        self.assertEqual(self.get(reverse("api_v1:individuo", args=[self.sol.pk])).status_code, 404)
        self.assertEqual(self.get(reverse("api_v1:consumo")).status_code, 403)   # recurso no concedido
        self.assertEqual(self.get(reverse("api_v1:individuos"), token="gz_falso").status_code, 401)
        self.assertEqual(self.client.post(reverse("api_v1:individuos"),
                                          HTTP_AUTHORIZATION=f"Bearer {self.claro}").status_code, 405)
        self.token.refresh_from_db()
        self.assertEqual(self.token.usos, 1)
        self.token.revocado_en = timezone.now()
        self.token.save()
        self.assertEqual(self.get(reverse("api_v1:individuos")).status_code, 401)

    @override_settings(API_PERMITIDA=True)
    def test_ips_permitidas(self):
        c = ConfiguracionAPI.actual()
        c.habilitada = True
        c.save()
        self.token.ips_permitidas = "203.0.113.0/24"
        self.token.save()
        self.assertEqual(self.get(reverse("api_v1:individuos")).status_code, 403)
        self.assertEqual(self.get(reverse("api_v1:individuos"), HTTP_X_REAL_IP="203.0.113.9").status_code, 200)

    def test_solo_se_guarda_la_huella(self):
        self.assertNotIn(self.claro, self.token.token_hash)
        self.assertEqual(TokenAPI.buscar(self.claro), self.token)

    def test_registro_inmutable(self):
        from django.core.exceptions import ValidationError

        self.get(reverse("api_v1:individuos"))
        llamada = LlamadaAPI.objects.get()
        with self.assertRaises(ValidationError):
            llamada.delete()
