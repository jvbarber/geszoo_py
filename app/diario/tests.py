from decimal import Decimal as D
from types import SimpleNamespace

from django.test import TestCase

from core.html_seguro import limpiar
from individuos.models import Especie, Individuo
from organizacion.models import Departamento, Division, Empresa, Equipo, Personal, Sede

from .configuracion import resolver
from .models import Comportamiento, ConfiguracionDiario, ReglaComportamiento
from .servicios import entrenadores_posibles, leer_valores, validar_entrenadores


class SaneadoTests(TestCase):
    def test_quita_scripts_y_enlaces_peligrosos(self):
        html = limpiar('<p onclick="x()">Hola <b>bien</b><script>alert(1)</script>'
                       '<a href="javascript:alert(1)">mal</a><a href="https://zoo.example">bien</a></p>'
                       '<iframe src="x"></iframe><style>p{}</style>')
        self.assertNotIn("script", html)
        self.assertNotIn("onclick", html)
        self.assertNotIn("javascript", html)
        self.assertNotIn("iframe", html)
        self.assertIn("<b>bien</b>", html)
        self.assertIn('href="https://zoo.example"', html)
        self.assertIn("noopener", html)

    def test_escapa_texto(self):
        self.assertIn("&lt;img", limpiar("<p>&lt;img src=x onerror=1&gt;</p>"))


class HerenciaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.empresa = Empresa.objects.create(nombre="Zoo")
        sede = Sede.objects.create(empresa=cls.empresa, nombre="Sede")
        div = Division.objects.create(sede=sede, nombre="Div")
        cls.dep = Departamento.objects.create(division=div, nombre="Dep")
        cls.equipo = Equipo.objects.create(departamento=cls.dep, nombre="Eq")
        cls.otro = Equipo.objects.create(departamento=cls.dep, nombre="Otro")
        esp = Especie.objects.create(nombre="Delfín")
        cls.ind = Individuo(nombre="Luna", especie=esp, equipo=cls.equipo)
        cls.ind.asignar_nodo(cls.equipo)
        cls.ind.save()
        cls.a = Comportamiento.objects.create(nombre="Target", bloque="control", minimo=D(0), maximo=D(5))
        cls.b = Comportamiento.objects.create(nombre="Estación", bloque="control", minimo=D(0), maximo=D(5))
        cls.c = Comportamiento.objects.create(nombre="Ingesta", bloque="alimentacion", minimo=D(0), maximo=D(100), paso=D(5))

    def config(self, nivel, nodo, reglas=(), **campos):
        cfg = ConfiguracionDiario(nivel=nivel, **{nivel: nodo}, **campos)
        cfg.antes_de_validar()
        cfg.save()
        for comp, incluir in reglas:
            ReglaComportamiento.objects.create(configuracion=cfg, comportamiento=comp, incluir=incluir)
        return cfg

    def test_por_defecto_un_entrenador_obligatorio(self):
        ef = resolver(individuo=self.ind)
        self.assertEqual(ef.entrenadores_min, 1)
        self.assertEqual(ef.comportamientos, [])

    def test_hereda_y_sobrescribe(self):
        self.config("departamento", self.dep, [(self.a, True), (self.b, True)], entrenadores_min=1,
                    entrenadores_max=2, duracion_defecto=15)
        self.config("equipo", self.equipo, [(self.c, True)], entrenadores_min=2, entrenadores_max=3)
        self.config("individuo", self.ind, [(self.b, False)], duracion_defecto=30)
        ef = resolver(individuo=self.ind)
        self.assertEqual({c.pk for c in ef.comportamientos}, {self.a.pk, self.c.pk})
        self.assertEqual((ef.entrenadores_min, ef.entrenadores_max, ef.duracion_defecto), (2, 3, 30))
        self.assertEqual(ef.origen["duracion_defecto"], "individuo")
        # Lo heredado por el individuo (sin su propio nivel)
        heredado = resolver(individuo=self.ind, hasta="individuo")
        self.assertEqual({c.pk for c in heredado.comportamientos}, {self.a.pk, self.b.pk, self.c.pk})
        self.assertEqual(heredado.duracion_defecto, 15)

    def test_entrenadores_del_equipo_y_compartidos(self):
        dentro = Personal.objects.create(empresa=self.empresa, nombre="Ana")
        dentro.equipos.add(self.equipo)
        fuera = Personal.objects.create(empresa=self.empresa, nombre="Pau")
        fuera.equipos.add(self.otro)
        self.assertEqual(list(entrenadores_posibles(self.ind)), [dentro])
        self.ind.equipos_compartidos.add(self.otro)
        self.assertEqual({p.pk for p in entrenadores_posibles(self.ind)}, {dentro.pk, fuera.pk})

    def test_validacion_de_entrenadores(self):
        cfg = SimpleNamespace(entrenadores_min=2, entrenadores_max=2)
        p1, p2, p3 = (SimpleNamespace(pk=i) for i in (1, 2, 3))
        self.assertTrue(validar_entrenadores([(1, None)], cfg, [p1, p2], []))           # faltan
        self.assertTrue(validar_entrenadores([(1, None), (1, None)], cfg, [p1, p2], []))  # repetido
        self.assertTrue(validar_entrenadores([(1, None), (3, None)], cfg, [p1, p2], []))  # ajeno al equipo
        self.assertTrue(validar_entrenadores([(1, None), (2, None), (3, None)], cfg, [p1, p2, p3], []))  # >máx
        self.assertEqual(validar_entrenadores([(1, None), (2, None)], cfg, [p1, p2], []), [])

    def test_valores_dentro_de_rango(self):
        valores, errores = leer_valores({f"valor_{self.c.pk}": "105", f"valor_{self.a.pk}": "3",
                                         f"valor_{self.b.pk}": ""}, [self.a, self.b, self.c])
        self.assertIn(self.c.pk, errores)
        self.assertEqual(str(valores[self.a.pk]), "3")
        self.assertIsNone(valores.get(self.b.pk))


class ComidaSesionTests(TestCase):
    """La comida dada en una sesión se suma a la alimentación del día y se descuenta al
    cambiarla o al borrar la sesión."""

    setUpTestData = classmethod(HerenciaTests.setUpTestData.__func__)

    def test_suma_ajusta_y_descuenta(self):
        import datetime as dt

        from alimentacion.models import Alimento, GrupoAlimento, RegistroAlimentacion

        from .models import SesionDiario
        from .servicios import TOMA_ENTRENO, aplicar_comida, retirar_comida

        grupo = GrupoAlimento.objects.create(nombre="Pescado")
        arenque = Alimento.objects.create(nombre="Arenque", grupo=grupo, kcal_kg=D(2000))
        calamar = Alimento.objects.create(nombre="Calamar", grupo=grupo, kcal_kg=D(900))
        hoy = dt.date(2026, 12, 7)
        r = RegistroAlimentacion.objects.create(individuo=self.ind, fecha=hoy, toma="Mañana", alimento=arenque,
                                                pautado_g=D(1000), consumido_g=D(200))
        s = SesionDiario(individuo=self.ind, fecha=hoy, hora_inicio=dt.time(10), duracion_min=15)
        s.antes_de_validar()
        s.save()
        aplicar_comida(s, {r.pk: D(300)}, [(calamar.pk, D(50))], None)
        r.refresh_from_db()
        self.assertEqual(r.consumido_g, D(500))
        extra = RegistroAlimentacion.objects.get(individuo=self.ind, fecha=hoy, toma=TOMA_ENTRENO)
        self.assertEqual((extra.consumido_g, extra.pautado_g), (D(50), D(0)))
        aplicar_comida(s, {r.pk: D(100)}, [], None)          # se corrige: 300 -> 100 y sin extra
        r.refresh_from_db()
        self.assertEqual(r.consumido_g, D(300))
        self.assertFalse(RegistroAlimentacion.objects.filter(toma=TOMA_ENTRENO).exists())
        retirar_comida(s)
        r.refresh_from_db()
        self.assertEqual(r.consumido_g, D(200))


class DecimalesTests(TestCase):
    """Las valoraciones del diario no llevan decimales salvo que el comportamiento admita uno."""

    @classmethod
    def setUpTestData(cls):
        cls.entero = Comportamiento.objects.create(nombre="Target", bloque="control", minimo=D(0), maximo=D(5))
        cls.decimal = Comportamiento.objects.create(nombre="Calma", bloque="control", minimo=D(0), maximo=D(5),
                                                    paso=D("0.5"), decimales=1)

    def test_sin_decimales_por_defecto(self):
        self.assertEqual(self.entero.decimales, 0)
        valores, errores = leer_valores({f"valor_{self.entero.pk}": "3,5"}, [self.entero])
        self.assertIn(self.entero.pk, errores)
        valores, errores = leer_valores({f"valor_{self.entero.pk}": "4"}, [self.entero])
        self.assertEqual(valores[self.entero.pk], D(4))

    def test_como_mucho_un_decimal(self):
        valores, errores = leer_valores({f"valor_{self.decimal.pk}": "3.5"}, [self.decimal])
        self.assertEqual(valores[self.decimal.pk], D("3.5"))
        valores, errores = leer_valores({f"valor_{self.decimal.pk}": "3.25"}, [self.decimal])
        self.assertIn(self.decimal.pk, errores)

    def test_formato_y_validacion_del_catalogo(self):
        from django.core.exceptions import ValidationError
        from django.utils import translation

        with translation.override("es"):
            self.assertEqual(self.entero.formatear(D("4.00")), "4")
            self.assertEqual(self.decimal.formatear(D("3.50")), "3,5")
        c = Comportamiento(nombre="X", bloque="control", paso=D("0.5"), decimales=0)
        with self.assertRaises(ValidationError):
            c.clean()
        c = Comportamiento(nombre="X", bloque="control", paso=D(1), decimales=2)
        with self.assertRaises(ValidationError):
            c.clean()
