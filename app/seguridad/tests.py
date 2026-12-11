"""Accesos, bloqueo de cuentas, sesiones, auditoría, errores y avisos."""
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from cuentas.catalogo import sincronizar_permisos
from cuentas.models import EventoAuditoria, Usuario
from organizacion.models import Empresa

from .models import BloqueoCuenta, NotificacionRegla, RegistroAcceso, RegistroError, SesionActiva

CLAVE = "Clave-de-prueba-2026"


@override_settings(LOGIN_MAX_FALLOS=50, LOGIN_MAX_FALLOS_CUENTA=3)
class AccesosTests(TestCase):
    def setUp(self):
        from django.core.cache import caches

        caches["seguridad"].clear()
        sincronizar_permisos()
        self.empresa = Empresa.objects.create(nombre="Zoo")
        self.u = Usuario.objects.create_user("ana@zoo.test", CLAVE, nombre="Ana", empresa=self.empresa)
        self.admin = Usuario.objects.create_user("admin@zoo.test", CLAVE, nombre="Admin", empresa=self.empresa,
                                                 es_admin_empresa=True)

    def entrar(self, email="ana@zoo.test", clave=CLAVE, cliente=None):
        return (cliente or self.client).post(reverse("cuentas:login"), {"email": email, "password": clave})

    def test_entrada_registra_acceso_y_sesion(self):
        r = self.entrar()
        self.assertEqual(r.status_code, 302)
        acceso = RegistroAcceso.objects.get(tipo="login")
        sesion = SesionActiva.objects.get(usuario=self.u)
        self.assertTrue(acceso.exito)
        self.assertEqual(acceso.sesion_id, sesion.sesion_id)
        self.assertEqual(len(sesion.sesion_id), 16)
        # Cada petición lleva su identificador y la sesión el suyo
        r = self.client.get(reverse("core:inicio"))
        self.assertEqual(len(r["X-Request-ID"]), 32)

    def test_salida_registrada_y_sesion_olvidada(self):
        self.entrar()
        self.client.post(reverse("cuentas:logout"))
        self.assertTrue(RegistroAcceso.objects.filter(tipo="logout", usuario=self.u).exists())
        self.assertFalse(SesionActiva.objects.filter(usuario=self.u).exists())

    def test_bloqueo_de_cuenta_tras_fallos(self):
        NotificacionRegla.objects.create(evento="accesos_denegados", destinatarios="seguridad@zoo.test")
        for _i in range(3):
            self.entrar(clave="mala")
        self.assertTrue(BloqueoCuenta.objects.activos().filter(usuario=self.u).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("ana@zoo.test", mail.outbox[0].subject)
        # Ni con la contraseña buena
        r = self.entrar()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(RegistroAcceso.objects.filter(tipo="bloqueado").exists())
        # La administración la desbloquea
        self.entrar("admin@zoo.test")
        self.client.post(reverse("seguridad:desbloquear", args=[self.u.pk]))
        self.assertFalse(BloqueoCuenta.objects.activos().filter(usuario=self.u).exists())
        self.client.post(reverse("cuentas:logout"))
        self.assertEqual(self.entrar().status_code, 302)

    def test_cerrar_sesion_a_distancia(self):
        from django.test import Client

        otro = Client()
        self.entrar(cliente=otro)
        self.assertEqual(otro.get(reverse("core:inicio")).status_code, 200)
        self.entrar("admin@zoo.test")
        sesion = SesionActiva.objects.get(usuario=self.u)
        self.client.post(reverse("seguridad:cerrar_sesion", args=[sesion.pk]))
        r = otro.get(reverse("core:inicio"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("cuentas:login"), r["Location"])
        self.assertTrue(RegistroAcceso.objects.filter(tipo="cerrada", usuario=self.u).exists())

    def test_auditoria_automatica_con_sesion(self):
        self.entrar("admin@zoo.test")
        sid = SesionActiva.objects.get(usuario=self.admin).sesion_id
        r = self.client.post(reverse("seguridad:regla_nueva"), {"evento": "nuevo_usuario",
                                                                  "destinatarios": "rrhh@zoo.test", "activo": "on"})
        self.assertEqual(r.status_code, 302)
        alta = EventoAuditoria.objects.get(tipo="dato_alta", modelo="seguridad.NotificacionRegla")
        self.assertEqual(alta.sesion_id, sid)
        self.assertEqual(alta.usuario, self.admin)
        # La traza de la sesión reúne accesos y acciones
        r = self.client.get(reverse("seguridad:traza", args=[sid]))
        self.assertContains(r, "Alta de un registro")

    def test_la_auditoria_es_inmutable(self):
        from django.core.exceptions import ValidationError

        e = EventoAuditoria.objects.create(tipo="prueba")
        with self.assertRaises(ValidationError):
            e.save()
        with self.assertRaises(ValidationError):
            e.delete()

    def test_sin_permiso_no_ve_seguridad_y_queda_traza(self):
        self.entrar()
        self.assertEqual(self.client.get(reverse("seguridad:resumen")).status_code, 403)
        self.assertTrue(EventoAuditoria.objects.filter(tipo="permiso_denegado", usuario=self.u).exists())

    def test_admin_de_empresa_no_ve_errores_ni_api(self):
        self.entrar("admin@zoo.test")
        self.assertEqual(self.client.get(reverse("seguridad:resumen")).status_code, 200)
        self.assertEqual(self.client.get(reverse("seguridad:errores")).status_code, 403)
        self.assertEqual(self.client.get(reverse("api:panel")).status_code, 403)

    def test_mis_sesiones(self):
        self.entrar()
        r = self.client.get(reverse("seguridad:mis_sesiones"))
        self.assertContains(r, "este dispositivo")


class ErroresTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre="Zoo")

    def test_registro_y_aviso_sin_repetir(self):
        from .errores import registrar_error

        NotificacionRegla.objects.create(evento="errores", destinatarios="tecnico@zoo.test")
        for _i in range(3):
            try:
                raise RuntimeError("fallo de prueba 123")
            except RuntimeError as exc:
                uid, reg = registrar_error(exc=exc, url="https://x/individuos/5/?token=secreto", notificar=True)
        self.assertEqual(RegistroError.objects.count(), 3)
        self.assertEqual(len(mail.outbox), 1)           # el mismo error solo se avisa una vez
        self.assertNotIn("secreto", reg.url)             # sin la cadena de consulta
        self.assertIn("RuntimeError", reg.traceback)

    @override_settings(ERRORES_EMAIL=["por-defecto@zoo.test"])
    def test_sin_reglas_avisa_a_errores_email(self):
        from .errores import registrar_error

        registrar_error(excepcion="algo", codigo="X", notificar=True)
        self.assertEqual(mail.outbox[0].to, ["por-defecto@zoo.test"])

    def test_errores_del_navegador(self):
        r = self.client.post(reverse("seguridad:error_js"), {"mensaje": "x is undefined", "pagina": "/a?b=c"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 201)
        e = RegistroError.objects.get(origen="js")
        self.assertEqual(e.excepcion, "x is undefined")

    @override_settings(ROOT_URLCONF="seguridad.tests")
    def test_excepcion_no_controlada_muestra_codigo(self):
        from django.test import Client

        u = Usuario.objects.create_user("ana@zoo.test", CLAVE, nombre="Ana", empresa=self.empresa)
        c = Client(raise_request_exception=False)
        c.force_login(u)
        r = c.get("/fallo-de-prueba/", HTTP_ACCEPT="application/json")
        self.assertEqual(r.status_code, 500)
        e = RegistroError.objects.get(origen="servidor")
        self.assertEqual(r.json()["codigo"], e.uuid)
        self.assertEqual(e.usuario, u)
        r = c.get("/fallo-de-prueba/")
        self.assertContains(r, RegistroError.objects.latest("fecha").uuid, status_code=500)


def _vista_que_falla(request):
    raise RuntimeError("fallo provocado")


from django.urls import include, path  # noqa: E402

urlpatterns = [path("fallo-de-prueba/", _vista_que_falla), path("", include("geszoo.urls"))]
handler500 = "core.views.error_500"


class PdfGraficosTests(TestCase):
    """El PDF usa la imagen del gráfico tal y como se ve (series ocultas incluidas) si el
    navegador la envía, y si no, lo dibuja sin las series ocultas."""

    def _png(self):
        import base64
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGBA", (400, 200), (13, 128, 120, 255)).save(buf, "PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def test_imagen_de_pantalla(self):
        import json

        from django.test import RequestFactory

        from core.exportar import Grafico, Serie, graficos_de_pantalla, pdf_bytes

        rf = RequestFactory()
        req = rf.post("/x/", {"graficos": json.dumps([{"clave": "pct", "png": self._png(), "ocultas": ["B"]},
                                                      {"clave": "malo", "png": "data:image/png;base64,AAAA"}])})
        pantalla = graficos_de_pantalla(req)
        self.assertIn("pct", pantalla)
        self.assertNotIn("malo", pantalla)
        g = Grafico("Consumo", ["a", "b"], [Serie("A", [1, 2]), Serie("B", [2, 3])], clave="pct")
        pdf = pdf_bytes("Prueba", [g], pantalla=pantalla)
        self.assertIn(b"/Subtype /Image", pdf)
        sin = pdf_bytes("Prueba", [g])
        self.assertNotIn(b"/Subtype /Image", sin)

    def test_series_ocultas_sin_imagen(self):
        from core.exportar import GraficoPantalla, Grafico, Serie, pdf_bytes

        g = Grafico("Consumo", ["a", "b"], [Serie("A", [1, 2]), Serie("Oculta", [2, 3])], clave="pct")
        pdf = pdf_bytes("Prueba", [g], pantalla={"pct": GraficoPantalla(b"", 0, 0, ["Oculta"])})
        self.assertTrue(pdf.startswith(b"%PDF"))
