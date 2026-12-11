"""
Genera datos FICTICIOS de demostración para los últimos N años (5 por defecto):
2 empresas, 3 sedes, 10 equipos, ~70 individuos de especies reales con sus dietas
(que cambian varias veces al año), diario de alimentación, pesos semanales, salud,
lesiones, medicación y suplementación con su administración diaria, personal por
equipo y diario de entrenos (con su configuración por departamento/equipo/individuo), planes y calendario de enriquecimiento, controles diarios
de instalaciones y movimientos de alimento entre almacenes.

Todo es inventado (nombres, identificaciones, valores). Solo para desarrollo/pruebas:
    python manage.py generar_demo                # 5 años, semilla 2026
    python manage.py generar_demo --anios 2 --borrar
Se niega a ejecutarse con DEBUG desactivado salvo con --forzar.
"""
import datetime as dt
import math
import random
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from alimentacion.models import Alimento, Dieta, GrupoAlimento, LineaDieta, RegistroAlimentacion, TomaDieta
from almacenes.models import MovimientoAlimento
from cuentas.catalogo import sincronizar_permisos
from cuentas.models import AmbitoUsuario, AsignacionRol, Permiso, Rol, Usuario
from diario.models import (AlimentoSesion, Comportamiento, ConfiguracionDiario, ParticipanteSesion, ReglaComportamiento,
                           RolEntrenador, SesionDiario, ValorComportamiento)
from enriquecimiento.generador import generar as generar_calendario
from enriquecimiento.models import ActividadEnriquecimiento, PlanEnriquecimiento, SesionEnriquecimiento
from individuos.models import Especie, Identificacion, Individuo, MovimientoIndividuo, TipoIdentificacion
from instalaciones.models import Control, Instalacion, Parametro, ParametroInstalacion, ValorControl
from organizacion.models import Departamento, Division, Empresa, Equipo, Personal, Sede
from salud.models import (AdministracionPauta, CambioPauta, FichaMedica, Lesion, Pauta, Peso, Producto,
                          RegistroSalud, SeguimientoLesion, UmbralPeso)

D = Decimal
CLAVE_DEMO = "GesZoo-Demo-2026"
LOTE = 5000

# --- Catálogos -------------------------------------------------------------------
ESPECIES = {
    # clave: (nombre común, científico, grupo, peso medio kg (M, H), años de vida)
    "delfin": ("Delfín mular", "Tursiops truncatus", "mamifero", (200, 170), 40),
    "leon_marino": ("León marino de California", "Zalophus californianus", "mamifero", (250, 95), 25),
    "foca": ("Foca común", "Phoca vitulina", "mamifero", (110, 85), 30),
    "pinguino": ("Pingüino de Humboldt", "Spheniscus humboldti", "ave", (4.7, 4.0), 25),
    "flamenco": ("Flamenco común", "Phoenicopterus roseus", "ave", (3.6, 2.6), 40),
    "nutria": ("Nutria asiática de uñas cortas", "Aonyx cinereus", "mamifero", (4.5, 3.6), 15),
    "tortuga_boba": ("Tortuga boba", "Caretta caretta", "reptil", (90, 85), 60),
    "lemur": ("Lémur de cola anillada", "Lemur catta", "mamifero", (2.4, 2.3), 25),
    "suricata": ("Suricata", "Suricata suricatta", "mamifero", (0.78, 0.72), 12),
    "tortuga_mora": ("Tortuga mora", "Testudo graeca", "reptil", (1.1, 1.4), 70),
}
ALIMENTOS = {
    # nombre: (grupo, kcal/kg, conservación)
    "Arenque": ("Pescado", 1580, "congelado"), "Capelán": ("Pescado", 1100, "congelado"),
    "Pescadilla": ("Pescado", 900, "congelado"), "Salmón": ("Pescado", 2000, "congelado"),
    "Caballa": ("Pescado", 2050, "congelado"), "Sardina": ("Pescado", 1350, "congelado"),
    "Espadín": ("Pescado", 1400, "congelado"), "Calamar": ("Cefalópodos", 920, "congelado"),
    "Gamba": ("Crustáceos", 990, "congelado"), "Pienso para flamencos": ("Pienso", 3100, "ambiente"),
    "Pienso para primates": ("Pienso", 3400, "ambiente"), "Pienso insectívoro": ("Pienso", 3600, "ambiente"),
    "Grillo": ("Insectos", 1200, "refrigerado"), "Tenebrio": ("Insectos", 2060, "refrigerado"),
    "Pollito de un día": ("Carne", 1500, "congelado"), "Huevo cocido": ("Huevo", 1430, "refrigerado"),
    "Manzana": ("Fruta", 520, "refrigerado"), "Plátano": ("Fruta", 890, "refrigerado"),
    "Zanahoria": ("Verdura", 410, "refrigerado"), "Boniato": ("Verdura", 860, "refrigerado"),
    "Lechuga romana": ("Verdura", 170, "refrigerado"), "Diente de león": ("Verdura", 450, "refrigerado"),
}
# especie: [(toma, hora, [(alimento, fracción del peso corporal en gramos/kg/día)])]
DIETAS = {
    "delfin": [("Mañana", "09:00", [("Arenque", 18), ("Capelán", 10)]),
               ("Mediodía", "12:30", [("Arenque", 12), ("Calamar", 6)]),
               ("Tarde", "17:00", [("Capelán", 10), ("Caballa", 6)])],
    "leon_marino": [("Mañana", "09:30", [("Arenque", 22), ("Capelán", 10)]),
                    ("Tarde", "16:30", [("Arenque", 16), ("Calamar", 8), ("Caballa", 6)])],
    "foca": [("Mañana", "09:30", [("Arenque", 20), ("Pescadilla", 10)]),
             ("Tarde", "16:30", [("Arenque", 18), ("Sardina", 8)])],
    "pinguino": [("Mañana", "10:00", [("Espadín", 90), ("Capelán", 40)]),
                 ("Tarde", "16:00", [("Espadín", 70), ("Sardina", 30)])],
    "flamenco": [("Mañana", "08:30", [("Pienso para flamencos", 55)]),
                 ("Tarde", "17:30", [("Pienso para flamencos", 45), ("Gamba", 8)])],
    "nutria": [("Mañana", "09:00", [("Pescadilla", 60), ("Huevo cocido", 15)]),
               ("Mediodía", "13:00", [("Gamba", 30), ("Pollito de un día", 25)]),
               ("Tarde", "17:00", [("Pescadilla", 55), ("Zanahoria", 10)])],
    "tortuga_boba": [("Mañana", "10:00", [("Calamar", 8), ("Gamba", 6), ("Pescadilla", 6)])],
    "lemur": [("Mañana", "09:00", [("Pienso para primates", 22), ("Manzana", 25)]),
              ("Tarde", "16:00", [("Plátano", 15), ("Zanahoria", 25), ("Boniato", 18), ("Lechuga romana", 20)])],
    "suricata": [("Mañana", "09:00", [("Pienso insectívoro", 40), ("Huevo cocido", 15)]),
                 ("Tarde", "16:00", [("Grillo", 45), ("Tenebrio", 20), ("Pollito de un día", 30)])],
    "tortuga_mora": [("Mañana", "11:00", [("Diente de león", 35), ("Lechuga romana", 25), ("Zanahoria", 8)])],
}
PARAMETROS = [
    # código, nombre, unidad, tipo, opciones, orden
    ("temperatura", "Temperatura ambiente", "°C", "numero", "", 1),
    ("humedad", "Humedad relativa", "%", "numero", "", 2),
    ("tiempo", "Tiempo", "", "opcion", "Soleado,Nublado,Lluvia,Viento,Tormenta", 3),
    ("temperatura_agua", "Temperatura del agua", "°C", "numero", "", 4),
    ("ph", "pH", "", "numero", "", 5),
    ("cloro_total", "Cloro total", "mg/L", "numero", "", 6),
    ("cloro_libre", "Cloro libre", "mg/L", "numero", "", 7),
    ("cloro_residual", "Cloro residual (combinado)", "mg/L", "numero", "", 8),
    ("salinidad", "Salinidad", "‰", "numero", "", 9),
    ("limpieza", "Limpieza realizada", "", "si_no", "", 10),
    ("desinfeccion", "Desinfección realizada", "", "si_no", "", 11),
    ("temperatura_camara", "Temperatura de conservación", "°C", "numero", "", 12),
]
PRODUCTOS = [
    ("medicamento", "Meloxicam", "meloxicam", "Suspensión oral 1,5 mg/ml"),
    ("medicamento", "Amoxicilina / ácido clavulánico", "amoxicilina, ácido clavulánico", "Comprimidos 250 mg"),
    ("medicamento", "Enrofloxacino", "enrofloxacino", "Comprimidos 50 mg"),
    ("medicamento", "Fenbendazol", "fenbendazol", "Pasta oral 18,75 %"),
    ("medicamento", "Itraconazol", "itraconazol", "Cápsulas 100 mg"),
    ("medicamento", "Clorhexidina", "clorhexidina", "Solución tópica 2 %"),
    ("suplemento", "Tiamina (vitamina B1)", "tiamina", "Comprimidos 100 mg"),
    ("suplemento", "Vitamina E", "tocoferol", "Cápsulas 400 UI"),
    ("suplemento", "Sales minerales (NaCl)", "cloruro sódico", "Comprimidos 1 g"),
    ("suplemento", "Calcio y vitamina D3", "carbonato cálcico, colecalciferol", "Polvo"),
    ("suplemento", "Omega 3", "EPA, DHA", "Cápsulas 1 g"),
]
# Comportamientos del diario: bloque -> [(nombre, descripción, mín, máx, paso, unidad)]
COMPORTAMIENTOS = {
    "global": [("Atención", "Atención al entrenador durante la sesión", 1, 5, 1, "puntos"),
               ("Motivación", "Ganas de participar", 1, 5, 1, "puntos"),
               ("Estado general", "Impresión general del día", 1, 5, 1, "puntos")],
    "control": [("Target", "Sigue y toca el target", 0, 5, 1, "puntos"),
                ("Estación", "Se mantiene en su posición", 0, 5, 1, "puntos"),
                ("Recall (llamada)", "Acude cuando se le llama", 0, 5, 1, "puntos"),
                ("Desplazamiento lateral", "", 0, 5, 1, "puntos")],
    "social": [("Interacción con congéneres", "", 1, 5, 1, "puntos"),
               ("Tolerancia a la separación", "Trabaja separado del grupo", 1, 5, 1, "puntos"),
               ("Agresiones observadas", "Número de episodios", 0, 20, 1, "veces")],
    "individual": [("Presentar aleta / pata", "", 0, 5, 1, "puntos"),
                   ("Apertura de boca", "", 0, 5, 1, "puntos"),
                   ("Entrada en caja de transporte", "", 0, 5, 1, "puntos")],
    "salud": [("Pesaje voluntario", "", 0, 5, 1, "puntos"), ("Muestra de sangre", "", 0, 5, 1, "puntos"),
              ("Ecografía", "", 0, 5, 1, "puntos"), ("Revisión ocular", "", 0, 5, 1, "puntos"),
              ("Toma de temperatura", "", 0, 5, 1, "puntos")],
    "alimentacion": [("Ingesta", "Porcentaje de la ración ingerida en la sesión", 0, 100, 5, "%"),
                     ("Velocidad de ingesta", "", 1, 5, 1, "puntos")],
}
# Qué comportamientos usa cada perfil de especie (los departamentos heredan el suyo).
PERFILES_DIARIO = {
    "marino": {"Atención", "Motivación", "Estado general", "Target", "Estación", "Recall (llamada)",
               "Desplazamiento lateral", "Tolerancia a la separación", "Presentar aleta / pata", "Apertura de boca",
               "Pesaje voluntario", "Muestra de sangre", "Ecografía", "Revisión ocular", "Ingesta",
               "Velocidad de ingesta"},
    "ave": {"Atención", "Estado general", "Target", "Estación", "Interacción con congéneres", "Agresiones observadas",
            "Pesaje voluntario", "Revisión ocular", "Ingesta"},
    "terrestre": {"Atención", "Motivación", "Target", "Recall (llamada)", "Interacción con congéneres",
                  "Entrada en caja de transporte", "Pesaje voluntario", "Toma de temperatura", "Ingesta"},
    "reptil": {"Estado general", "Target", "Pesaje voluntario", "Revisión ocular", "Ingesta"},
}
PERFIL_ESPECIE = {"delfin": "marino", "leon_marino": "marino", "foca": "marino", "nutria": "terrestre",
                  "pinguino": "ave", "flamenco": "ave", "tortuga_boba": "reptil", "lemur": "terrestre",
                  "suricata": "terrestre", "tortuga_mora": "reptil"}
# sesiones por día laborable / fin de semana según perfil
FRECUENCIA = {"marino": (2, 1), "ave": (0.5, 0), "terrestre": (1, 0.5), "reptil": (0.3, 0)}
TIPOS_SESION = ["Entrenamiento médico", "Entrenamiento conductual", "Presentación", "Sesión educativa", "Juego"]
NOMBRES_PERSONAL = ["Ana", "Pau", "Clara", "Joan", "Laura", "Sergio", "Marta", "Andreu", "Lucía", "Vicent", "Elena",
                    "Raúl", "Carla", "Iván", "Neus", "David", "Sara", "Toni", "Irene", "Xavi", "Paula", "Héctor"]
APELLIDOS = ["García", "Martí", "Ferrer", "López", "Soler", "Navarro", "Ribes", "Pérez", "Mas", "Llorens",
             "Sánchez", "Climent", "Torres", "Gil", "Vidal", "Romero"]
COMENTARIOS = [
    "<p>Sesión tranquila, <strong>muy buena disposición</strong> desde el inicio.</p>",
    "<p>Algo distraído al principio por la actividad del público; mejora en la segunda mitad.</p>",
    "<p>Trabajamos la aproximación al material veterinario:</p><ul><li>sin rechazo</li><li>se mantiene en estación</li></ul>",
    "<p>Rechaza parte del pescado de la sesión. <em>Vigilar ingesta en la siguiente toma.</em></p>",
    "<p>Muy buen <strong>recall</strong>. Se refuerza la estación con descansos más largos.</p>",
    "<p>Interacción con el grupo correcta, sin incidencias.</p>",
    "", "", "",
]
ENRIQUECIMIENTO = {
    "motriz": ["Circuito de obstáculos", "Pelota flotante", "Persecución de señuelo", "Cuerdas y troncos"],
    "sensorial": ["Hielo aromatizado", "Hierbas aromáticas", "Sonidos naturales", "Texturas nuevas"],
    "alimentacion": ["Alimento congelado en bloque", "Comedero laberinto", "Alimento escondido",
                     "Dispersión de alimento"],
    "estructural": ["Cambio de mobiliario", "Nuevo sustrato", "Refugio nuevo", "Plataformas temporales"],
    "cognitivo": ["Caja rompecabezas", "Tubo con premio", "Discriminación de formas", "Elección por color"],
}
NOMBRES = ["Luna", "Sol", "Nora", "Bruma", "Coral", "Neptuno", "Marea", "Brisa", "Kai", "Nemo", "Perla", "Ola",
           "Duna", "Lía", "Tano", "Rubí", "Atlas", "Vega", "Iris", "Bimba", "Gala", "Odín", "Thor", "Maya", "Nilo",
           "Paz", "Rumba", "Selva", "Tizón", "Uma", "Yago", "Zafiro", "Alba", "Brisa", "Cora", "Dante", "Eco",
           "Fénix", "Greta", "Hugo", "Indi", "Jade", "Koda", "Lola", "Milo", "Nala", "Olmo", "Pipa", "Quino",
           "Rayo", "Siena", "Tula", "Urko", "Vilma", "Wanda", "Xena", "Yuma", "Zuri", "Arena", "Boira", "Calma",
           "Dalia", "Estel", "Flor", "Grisa", "Heura", "Ivet", "Joia", "Lluna", "Mar", "Neu", "Onada"]

# --- Organigrama ------------------------------------------------------------------
# empresa -> sede -> división -> departamento -> equipo -> [(especie, nº, instalación, subtipo, acuática)]
ORGANIGRAMA = {
    "Parque Marino Mediterráneo": {
        "Valencia Costa": {
            "Mamíferos marinos": {
                "Cetáceos": {"Delfines": ("delfin", 6, "Laguna de delfines", "piscina", True)},
                "Pinnípedos": {"Leones marinos": ("leon_marino", 5, "Bahía de leones marinos", "piscina", True),
                               "Focas": ("foca", 4, "Estanque de focas", "piscina", True)},
            },
            "Aves": {
                "Aves marinas": {"Pingüinos": ("pinguino", 14, "Playa de pingüinos", "piscina", True)},
                "Aves acuáticas": {"Flamencos": ("flamenco", 12, "Marjal de flamencos", "aviario", True)},
            },
        },
        "Alicante Bahía": {
            "Fauna costera": {
                "Mustélidos": {"Nutrias": ("nutria", 4, "Río de las nutrias", "recinto", True)},
                "Recuperación": {"Tortugas marinas": ("tortuga_boba", 3, "Tanques de recuperación", "piscina", True)},
            },
        },
    },
    "Bioparque Montaña Verde": {
        "Montaña Verde": {
            "Primates": {"Prosimios": {"Lémures": ("lemur", 7, "Isla de los lémures", "recinto", False)}},
            "Pequeños mamíferos": {"Herpéstidos": {"Suricatas": ("suricata", 9, "Desierto de suricatas", "recinto",
                                                                False)}},
            "Reptiles": {"Quelonios": {"Tortugas terrestres": ("tortuga_mora", 5, "Jardín de tortugas", "terrario",
                                                               False)}},
        },
    },
}


class Command(BaseCommand):
    help = "Genera datos ficticios de demostración (por defecto, 5 años)."

    def add_arguments(self, parser):
        parser.add_argument("--anios", type=int, default=5)
        parser.add_argument("--semilla", type=int, default=2026)
        parser.add_argument("--borrar", action="store_true", help="Borra antes las empresas de demostración.")
        parser.add_argument("--forzar", action="store_true", help="Permite ejecutarlo con DEBUG desactivado.")

    def handle(self, *args, anios, semilla, borrar, forzar, **opciones):
        if not settings.DEBUG and not forzar:
            raise CommandError("Solo para desarrollo (DEBUG). Usa --forzar si de verdad quieres datos ficticios aquí.")
        self.rng = random.Random(semilla)
        self.hoy = timezone.localdate()
        self.inicio = self.hoy.replace(year=self.hoy.year - anios)
        if Empresa.objects.filter(nombre__in=ORGANIGRAMA).exists():
            if not borrar:
                raise CommandError("Ya hay datos de demostración. Usa --borrar para regenerarlos.")
            self._borrar()
        sincronizar_permisos()
        from seguridad.contexto import auditoria_desactivada

        marca = auditoria_desactivada.set(True)   # los datos ficticios no son actividad de nadie
        try:
            with transaction.atomic():
                self._catalogos()
                self._roles()
                for nombre_empresa, sedes in ORGANIGRAMA.items():
                    self._empresa(nombre_empresa, sedes)
                self._accesos()
            from alimentacion.hoja import generar_proximos

            generar_proximos(self.hoy + dt.timedelta(days=1))
        finally:
            auditoria_desactivada.reset(marca)
        self.stdout.write(self.style.SUCCESS(
            f"Datos ficticios generados del {self.inicio:%d/%m/%Y} al {self.hoy:%d/%m/%Y}. "
            f"Usuarios de demostración con contraseña «{CLAVE_DEMO}» (ver la tabla de arriba)."))

    # --- utilidades -------------------------------------------------------------------
    def log(self, texto):
        self.stdout.write(texto)

    def dias(self, desde=None, hasta=None):
        d = desde or self.inicio
        hasta = hasta or self.hoy
        while d <= hasta:
            yield d
            d += dt.timedelta(days=1)

    def _accesos(self):
        """Registro de accesos ficticio de los últimos 30 días (entradas, salidas y algún fallo)
        para que el resumen de Seguridad tenga contenido."""
        from seguridad.models import RegistroAcceso

        navegadores = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
            "Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
            "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 "
            "Mobile/15E148 Safari/604.1",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15"]
        tz = timezone.get_current_timezone()
        filas = []
        usuarios = list(Usuario.objects.filter(empresa__nombre__in=ORGANIGRAMA))
        for d in self.dias(self.hoy - dt.timedelta(days=29), self.hoy):
            for u in self.rng.sample(usuarios, k=min(len(usuarios), self.rng.randint(8, 18))):
                ua = self.rng.choice(navegadores)
                ip = f"10.{self.rng.randint(0, 3)}.{self.rng.randint(0, 254)}.{self.rng.randint(1, 254)}"
                entrada = dt.datetime.combine(d, dt.time(self.rng.randint(7, 17), self.rng.randint(0, 59)), tzinfo=tz)
                sid = f"{self.rng.getrandbits(64):016x}"
                if self.rng.random() < 0.08:
                    filas.append(RegistroAcceso(fecha=entrada - dt.timedelta(minutes=1), email=u.email, usuario=u,
                                                empresa=u.empresa, tipo="fallo", ip=ip, user_agent=ua))
                filas.append(RegistroAcceso(fecha=entrada, email=u.email, usuario=u, empresa=u.empresa, tipo="login",
                                            exito=True, ip=ip, user_agent=ua, sesion_id=sid))
                filas.append(RegistroAcceso(fecha=entrada + dt.timedelta(minutes=self.rng.randint(5, 240)),
                                            email=u.email, usuario=u, empresa=u.empresa, exito=True, ip=ip,
                                            user_agent=ua, sesion_id=sid,
                                            tipo=self.rng.choice(["logout", "logout", "expirada"])))
        RegistroAcceso.objects.bulk_create(filas, batch_size=LOTE)
        self.log(f"Registro de accesos de 30 días: {len(filas)} filas")

    def _borrar(self):
        self.log("Borrando datos de demostración anteriores...")
        empresas = list(Empresa.objects.filter(nombre__in=ORGANIGRAMA))
        with transaction.atomic():
            for modelo in (MovimientoAlimento, SesionEnriquecimiento, AdministracionPauta, RegistroAlimentacion,
                           ValorControl):
                campo = "control__empresa__in" if modelo is ValorControl else "empresa__in"
                modelo.objects.filter(**{campo: empresas}).delete()
            for modelo in (PlanEnriquecimiento, ActividadEnriquecimiento, SesionDiario, Control, Pauta, Peso, UmbralPeso,
                           Lesion, RegistroSalud, FichaMedica, Dieta):
                modelo.objects.filter(empresa__in=empresas).delete()
            ConfiguracionDiario.objects.filter(empresa__in=empresas).delete()
            Personal.objects.filter(empresa__in=empresas).delete()
            Individuo.objects.filter(empresa__in=empresas).delete()
            Instalacion.objects.filter(empresa__in=empresas).delete()
            Usuario.objects.filter(empresa__in=empresas).delete()
            Rol.objects.filter(empresa__in=empresas).delete()
            for modelo in (Equipo, Departamento, Division, Sede):
                modelo.objects.filter(empresa__in=empresas).delete()
            Empresa.objects.filter(pk__in=[e.pk for e in empresas]).delete()

    # --- catálogos comunes ------------------------------------------------------------
    def _catalogos(self):
        self.especies = {}
        for clave, (nombre, cientifico, grupo, _peso, _vida) in ESPECIES.items():
            self.especies[clave], _ = Especie.objects.get_or_create(
                empresa=None, nombre=nombre, defaults={"nombre_cientifico": cientifico, "grupo": grupo})
        self.tipos_id = {n: TipoIdentificacion.objects.get_or_create(empresa=None, nombre=n)[0]
                         for n in ("Microchip", "Anilla", "Studbook", "CITES", "Marca natural")}
        grupos = {}
        self.alimentos = {}
        for nombre, (grupo, kcal, conservacion) in ALIMENTOS.items():
            grupos.setdefault(grupo, GrupoAlimento.objects.get_or_create(empresa=None, nombre=grupo)[0])
            self.alimentos[nombre], _ = Alimento.objects.get_or_create(
                empresa=None, nombre=nombre,
                defaults={"grupo": grupos[grupo], "kcal_kg": D(kcal), "conservacion": conservacion})
        self.parametros = {}
        for codigo, nombre, unidad, tipo, opciones_p, orden in PARAMETROS:
            self.parametros[codigo], _ = Parametro.objects.get_or_create(
                empresa=None, codigo=codigo,
                defaults={"nombre": nombre, "unidad": unidad, "tipo": tipo, "opciones": opciones_p, "orden": orden})
        self.productos = {}
        for tipo, nombre, principio, presentacion in PRODUCTOS:
            self.productos[nombre], _ = Producto.objects.get_or_create(
                empresa=None, nombre=nombre, defaults={"tipo": tipo, "principio_activo": principio,
                                                       "presentacion": presentacion})
        self.comportamientos = {}
        for bloque, lista in COMPORTAMIENTOS.items():
            for orden, (nombre, desc, mn, mx, paso, unidad) in enumerate(lista):
                self.comportamientos[nombre], _ = Comportamiento.objects.get_or_create(
                    empresa=None, nombre=nombre, defaults={"bloque": bloque, "descripcion": desc, "minimo": D(mn),
                                                           "maximo": D(mx), "paso": D(paso), "unidad": unidad,
                                                           "orden": orden})
        self.roles_entreno = [RolEntrenador.objects.get_or_create(empresa=None, nombre=n, defaults={
            "por_defecto": i == 0, "orden": i})[0] for i, n in enumerate(("Entrenador/a principal", "Apoyo",
                                                                           "Observador/a"))]

    def _roles(self):
        def permisos(*patrones):
            codigos = set()
            for p in patrones:
                modulo, accion = p.split(".")
                for perm in Permiso.objects.filter(activo=True):
                    # «*» nunca incluye Seguridad: accesos y auditoría solo para quien se le dé expresamente.
                    if ((modulo == "*" and perm.modulo != "seguridad") or perm.modulo == modulo) and \
                            (accion == "*" or perm.accion == accion):
                        codigos.add(perm.codigo)
            return Permiso.objects.filter(codigo__in=codigos)

        definicion = {
            "Cuidador/a": ("*.ver", "alimentacion.*", "peso.crear", "peso.editar", "diario.*",
                           "enriquecimiento.crear", "enriquecimiento.editar",
                           "controles.crear", "controles.editar", "almacenes.crear", "medicacion.editar"),
            "Veterinario/a": ("*.ver", "fichas_medicas.*", "medicacion.*", "peso.*", "dietas.*",
                              "individuos.editar"),
            "Coordinador/a": ("individuos.*", "fichas_medicas.*", "medicacion.*", "dietas.*", "alimentacion.*",
                              "peso.*", "diario.*", "diario_config.*", "personal.*", "enriquecimiento.*",
                              "ubicaciones.*", "controles.*", "almacenes.*", "catalogos.*", "organizacion.ver",
                              "usuarios.ver"),
            "Supervisor/a": ("*.ver", "alimentacion.*", "peso.*", "diario.*", "diario_config.*", "personal.ver",
                             "personal.crear", "personal.editar", "enriquecimiento.*", "controles.*"),
            "Solo lectura": ("*.ver",),
        }
        self.roles = {}
        for nombre, patrones in definicion.items():
            rol, _ = Rol.objects.get_or_create(empresa=None, nombre=nombre)
            rol.permisos.set(permisos(*patrones))
            self.roles[nombre] = rol
        self._permisos = permisos
        if not Usuario.objects.filter(es_admin_global=True).exists():
            Usuario.objects.create_superuser("superadmin@geszoo.demo", CLAVE_DEMO, nombre="Superadministrador")
            self.log("  superadmin@geszoo.demo · superadministrador (segundo factor obligatorio)")

    # --- una empresa completa -----------------------------------------------------------
    def _empresa(self, nombre, sedes):
        self.log(f"== {nombre}")
        empresa = Empresa.objects.create(nombre=nombre, nombre_fiscal=f"{nombre}, S.L.",
                                         nif=f"B{self.rng.randint(10_000_000, 99_999_999)}",
                                         email=f"info@{nombre.split()[0].lower()}.demo")
        dominio = "".join(p[0] for p in nombre.lower().split()) + ".demo"
        u = Usuario.objects.create_user(f"admin@{dominio}", CLAVE_DEMO, nombre="Admin", apellidos=nombre,
                                        empresa=empresa, es_admin_empresa=True)
        AmbitoUsuario.objects.create(usuario=u, nivel="empresa", empresa=empresa)
        self.log(f"  admin@{dominio} · administrador de la empresa")
        vet = self._usuario(empresa, dominio, "veterinaria", "Marta", "Veterinaria", "Veterinario/a",
                            "empresa", empresa)
        if nombre.startswith("Parque"):
            rol_almacen = Rol.objects.create(empresa=empresa, nombre="Responsable de almacén")
            rol_almacen.permisos.set(self._permisos("almacenes.*", "catalogos.ver", "controles.*",
                                                    "ubicaciones.ver"))
            self._usuario(empresa, dominio, "almacen", "Jordi", "Almacén", rol_almacen, "empresa", empresa)
        self.vet = vet
        for nombre_sede, divisiones in sedes.items():
            sede = Sede.objects.create(empresa=empresa, nombre=nombre_sede, localidad=nombre_sede.split()[0],
                                       pais="España")
            coord = self._usuario(empresa, dominio, f"coordinacion.{sede.pk}", "Coordinación", nombre_sede,
                                  "Coordinador/a", "sede", sede)
            almacenes = self._almacenes(empresa, sede)
            consumo_sede = defaultdict(lambda: defaultdict(D))  # fecha -> alimento -> kg
            for nombre_div, departamentos in divisiones.items():
                division = Division.objects.create(sede=sede, nombre=nombre_div)
                self._usuario(empresa, dominio, f"consulta.{division.pk}", "Consulta", nombre_div, "Solo lectura",
                              "division", division)
                for nombre_dep, equipos in departamentos.items():
                    dep = Departamento.objects.create(division=division, nombre=nombre_dep)
                    perfil = PERFIL_ESPECIE[next(iter(equipos.values()))[0]]
                    self._config_diario(dep, "departamento", perfil)
                    self._usuario(empresa, dominio, f"supervision.{dep.pk}", "Supervisión", nombre_dep,
                                  "Supervisor/a", "departamento", dep)
                    for nombre_eq, (especie, n, nombre_inst, subtipo, acuatica) in equipos.items():
                        equipo = Equipo.objects.create(departamento=dep, nombre=nombre_eq)
                        cuidador = self._usuario(empresa, dominio, f"cuidador.{equipo.pk}", "Cuidador/a",
                                                 nombre_eq, "Cuidador/a", "equipo", equipo)
                        instalacion = self._instalacion(equipo, nombre_inst, subtipo, acuatica, especie)
                        individuos = self._individuos(equipo, instalacion, especie, n, cuidador)
                        self._alimentacion(individuos, especie, consumo_sede)
                        personal = self._personal(empresa, equipo, cuidador)
                        self._diario(equipo, individuos, personal, PERFIL_ESPECIE[especie])
                        self._enriquecimiento(equipo, individuos)
            self._movimientos(empresa, almacenes, consumo_sede)
        self.log(f"  (contraseña de todos: {CLAVE_DEMO})")

    def _usuario(self, empresa, dominio, alias, nombre, apellidos, rol, nivel, nodo):
        email = f"{alias}@{dominio}"
        u = Usuario.objects.create_user(email, CLAVE_DEMO, nombre=nombre, apellidos=apellidos, empresa=empresa)
        rol_obj = self.roles[rol] if isinstance(rol, str) else rol
        AsignacionRol.objects.create(usuario=u, rol=rol_obj)
        AmbitoUsuario.objects.create(usuario=u, nivel=nivel, empresa=empresa,
                                     **({} if nivel == "empresa" else {nivel: nodo}))
        self.log(f"  {email} · {rol_obj.nombre} · ámbito {nivel}: {nodo}")
        return u

    # --- instalaciones y controles -------------------------------------------------------
    def _config(self, instalacion, codigos_rangos):
        for codigo, (minimo, maximo) in codigos_rangos.items():
            ParametroInstalacion.objects.create(instalacion=instalacion, parametro=self.parametros[codigo],
                                                minimo=minimo, maximo=maximo)

    def _almacenes(self, empresa, sede):
        cocina = Instalacion(nombre=f"Cocina de {sede.nombre}", tipo="preparacion", subtipo="cocina")
        cocina.asignar_nodo(sede)
        cocina.save()
        self._config(cocina, {"temperatura": (D(14), D(24)), "limpieza": (None, None),
                              "desinfeccion": (None, None)})
        central = Instalacion(nombre=f"Congelador central {sede.nombre}", tipo="almacenamiento",
                              subtipo="congelador", capacidad_kg=D(8000))
        camara = Instalacion(nombre=f"Cámara de frío {sede.nombre}", tipo="almacenamiento", subtipo="camara_frio",
                             capacidad_kg=D(1500))
        seco = Instalacion(nombre=f"Almacén seco {sede.nombre}", tipo="almacenamiento", subtipo="almacen_seco",
                           capacidad_kg=D(3000))
        nevera = Instalacion(nombre=f"Nevera de cocina {sede.nombre}", tipo="almacenamiento", subtipo="nevera",
                             superior=cocina, capacidad_kg=D(300))
        for inst in (central, camara, seco, nevera):
            inst.asignar_nodo(sede)
            inst.save()
        self._config(central, {"temperatura_camara": (D(-25), D(-18))})
        self._config(camara, {"temperatura_camara": (D(0), D(4))})
        self._config(seco, {"temperatura_camara": (D(10), D(25)), "humedad": (D(30), D(65))})
        self._config(nevera, {"temperatura_camara": (D(1), D(5))})
        self._controles(cocina, lambda d, i: {"temperatura": self._temp_ambiente(d, i) - 3,
                                              "limpieza": self.rng.random() > 0.01,
                                              "desinfeccion": self.rng.random() > 0.03})
        self._controles(central, lambda d, i: {"temperatura_camara": self._normal(-21, 1.2, -26, -12)})
        self._controles(camara, lambda d, i: {"temperatura_camara": self._normal(2.5, 0.8, -1, 8)})
        self._controles(seco, lambda d, i: {"temperatura_camara": self._temp_ambiente(d, i) - 4,
                                            "humedad": self._normal(50, 8, 20, 85)})
        self._controles(nevera, lambda d, i: {"temperatura_camara": self._normal(3, 0.7, 0, 9)})
        return {"congelado": central, "refrigerado": camara, "ambiente": seco, "nevera": nevera}

    def _normal(self, media, sd, minimo, maximo):
        return max(minimo, min(maximo, self.rng.gauss(media, sd)))

    def _temp_ambiente(self, fecha, interior=False):
        estacional = 17 + 8 * math.sin(2 * math.pi * (fecha.timetuple().tm_yday - 110) / 365)
        return estacional * (0.5 if interior else 1) + (11 if interior else 0) + self.rng.gauss(0, 2)

    def _instalacion(self, equipo, nombre, subtipo, acuatica, especie):
        inst = Instalacion(nombre=nombre, tipo="animales", subtipo=subtipo, acuatica=acuatica)
        inst.asignar_nodo(equipo)
        inst.save()
        interior = especie in ("tortuga_boba",)
        marina = especie in ("delfin", "leon_marino", "foca", "pinguino", "tortuga_boba")
        rangos = {"temperatura": (None, None), "humedad": (None, None), "tiempo": (None, None)}
        if acuatica:
            rangos.update({"temperatura_agua": (D(12), D(26)), "ph": (D("7.2"), D("8.4")),
                           "cloro_libre": (D("0.2"), D("1.0")), "cloro_total": (D("0.3"), D("1.6")),
                           "cloro_residual": (D(0), D("0.6"))})
            if marina:
                rangos["salinidad"] = (D(28), D(37))
        self._config(inst, rangos)

        def valores(d, i):
            v = {"temperatura": self._temp_ambiente(d, interior), "humedad": self._normal(65, 12, 25, 98),
                 "tiempo": self.rng.choices(["Soleado", "Nublado", "Lluvia", "Viento", "Tormenta"],
                                            [60, 22, 9, 7, 2])[0]}
            if acuatica:
                libre = self._normal(0.6, 0.18, 0.05, 1.6)
                residual = self._normal(0.25, 0.1, 0, 0.9)
                v.update({"temperatura_agua": self._normal(15 + 6 * math.sin(2 * math.pi * (d.timetuple().tm_yday - 130)
                                                                             / 365), 1, 10, 29),
                          "ph": self._normal(7.8, 0.15, 6.9, 8.7), "cloro_libre": libre,
                          "cloro_residual": residual, "cloro_total": libre + residual})
                if marina:
                    v["salinidad"] = self._normal(33, 1.2, 26, 38)
            return v

        self._controles(inst, valores)
        return inst

    def _controles(self, instalacion, generador):
        config = {p.parametro.codigo: p for p in instalacion.parametros.select_related("parametro")}
        controles, valores_pendientes = [], []
        ahora = timezone.get_current_timezone()
        for d in self.dias():
            momento = dt.datetime.combine(d, dt.time(8, self.rng.randint(0, 59)), tzinfo=ahora)
            controles.append(Control(instalacion=instalacion, empresa_id=instalacion.empresa_id, fecha_hora=momento))
            valores_pendientes.append(generador(d, False))
        Control.objects.bulk_create(controles, batch_size=LOTE)
        filas = []
        for control, valores in zip(controles, valores_pendientes):
            incidencias = 0
            for codigo, valor in valores.items():
                conf = config[codigo]
                p = conf.parametro
                fila = ValorControl(control=control, parametro=p)
                if p.tipo == "numero":
                    fila.valor_numero = D(str(round(valor, 2)))
                    fila.fuera_de_rango = conf.fuera_de_rango(fila.valor_numero)
                elif p.tipo == "si_no":
                    fila.valor_si_no = bool(valor)
                    fila.fuera_de_rango = not valor
                else:
                    fila.valor_texto = valor
                incidencias += fila.fuera_de_rango
                filas.append(fila)
            control.incidencias = incidencias
        ValorControl.objects.bulk_create(filas, batch_size=LOTE)
        Control.objects.bulk_update([c for c in controles if c.incidencias], ["incidencias"], batch_size=LOTE)

    # --- individuos ------------------------------------------------------------------------
    def _individuos(self, equipo, instalacion, especie, n, cuidador):
        nombre_es, _c, _g, (peso_m, peso_h), vida = ESPECIES[especie]
        individuos = []
        nombres = self.rng.sample(sorted(set(NOMBRES)), n)
        for i in range(n):
            sexo = "M" if i % 2 == 0 else "H"
            nacido_en_periodo = i >= n - max(1, n // 5) and especie not in ("tortuga_boba", "tortuga_mora")
            if nacido_en_periodo:
                nacimiento = self.inicio + dt.timedelta(days=self.rng.randint(200, (self.hoy - self.inicio).days - 200))
                origen = "centro"
            else:
                nacimiento = self.inicio - dt.timedelta(days=self.rng.randint(365, 365 * min(vida // 2, 20)))
                origen = self.rng.choice(["centro", "centro", "cesion", "adquisicion"] if especie != "tortuga_boba"
                                         else ["rescate"])
            ind = Individuo(
                nombre=nombres[i], especie=self.especies[especie], sexo=sexo,
                fecha_nacimiento=nacimiento, nacimiento_aproximado=origen == "rescate",
                lugar_nacimiento=equipo.sede.localidad if origen == "centro" else self.rng.choice(
                    ["Lisboa", "Génova", "Barcelona", "Ámsterdam", "Costa de Almería", "Madrid"]),
                origen=origen, instalacion=instalacion,
                notas="Individuo ficticio generado para demostración.")
            ind.asignar_nodo(equipo)
            ind.save()
            # Un individuo de cada dos equipos se comparte con otro equipo del mismo departamento.
            hermano = Equipo.objects.filter(departamento=equipo.departamento).exclude(pk=equipo.pk).first()
            if hermano and i == 0:
                ind.equipos_compartidos.add(hermano)
            ind.alta = max(nacimiento, self.inicio)
            ind.peso_medio = peso_m if sexo == "M" else peso_h
            # Bajas: algún fallecimiento o traslado en el periodo
            if n > 4 and i == 1:
                ind.estado = self.rng.choice(["fallecido", "trasladado"])
                ind.fecha_baja = self.hoy - dt.timedelta(days=self.rng.randint(120, 700))
                Individuo.objects.filter(pk=ind.pk).update(estado=ind.estado, fecha_baja=ind.fecha_baja)
            MovimientoIndividuo.objects.create(individuo=ind, fecha=ind.alta, tipo="alta", hacia=str(equipo))
            if ind.fecha_baja:
                MovimientoIndividuo.objects.create(individuo=ind, fecha=ind.fecha_baja, tipo="estado",
                                                   desde="Activo", hacia=ind.get_estado_display())
            chip = f"9410000{self.rng.randint(10_000_000, 99_999_999)}"
            Identificacion.objects.create(individuo=ind, tipo=self.tipos_id["Microchip"], valor=chip, fecha=ind.alta)
            if ESPECIES[especie][2] == "ave":
                Identificacion.objects.create(individuo=ind, tipo=self.tipos_id["Anilla"],
                                              valor=f"ES-{self.rng.randint(1000, 9999)}-{i:02d}")
            Identificacion.objects.create(individuo=ind, tipo=self.tipos_id["Studbook"],
                                          valor=f"SB{self.rng.randint(100, 9999)}")
            FichaMedica.objects.create(individuo=ind, empresa_id=ind.empresa_id, veterinario="Dra. Marta Veterinaria",
                                       alergias="Ninguna conocida." if self.rng.random() > 0.1 else "Sensibilidad a betalactámicos.",
                                       vacunacion="Desparasitación semestral; revisión anual completa.")
            self._pesos_y_salud(ind, especie)
            individuos.append(ind)
        return individuos

    def _activo(self, ind, fecha):
        return ind.alta <= fecha and (ind.fecha_baja is None or fecha <= ind.fecha_baja)

    def _peso_en(self, ind, fecha):
        """Curva de crecimiento hasta el adulto + oscilación estacional."""
        edad = (fecha - ind.fecha_nacimiento).days / 365
        madurez = min(1.0, 0.15 + 0.85 * (1 - math.exp(-edad * 1.4)))
        estacion = 1 + 0.04 * math.sin(2 * math.pi * (fecha.timetuple().tm_yday - 20) / 365)
        return ind.peso_medio * madurez * estacion

    def _pesos_y_salud(self, ind, especie):
        pesos, desviacion = [], 0.0
        for d in self.dias(ind.alta, ind.fecha_baja or self.hoy):
            if d.weekday() != 0:
                continue
            desviacion = desviacion * 0.85 + self.rng.gauss(0, 0.012)
            pesos.append(Peso(individuo=ind, empresa_id=ind.empresa_id, fecha=d,
                              peso_kg=D(str(round(self._peso_en(ind, d) * (1 + desviacion), 3)))))
        Peso.objects.bulk_create(pesos, batch_size=LOTE)
        adulto = ind.peso_medio
        UmbralPeso.objects.create(individuo=ind, empresa_id=ind.empresa_id, desde=ind.alta,
                                  minimo_kg=D(str(round(adulto * 0.85, 3))), maximo_kg=D(str(round(adulto * 1.12, 3))))
        fin = ind.fecha_baja or self.hoy
        registros = []
        for anio in range(ind.alta.year, fin.year + 1):
            for mes, tipo, titulo in ((3, "revision", "Revisión anual completa"),
                                      (4, "desparasitacion", "Desparasitación de primavera"),
                                      (6, "prueba", "Analítica sanguínea"),
                                      (10, "desparasitacion", "Desparasitación de otoño"),
                                      (11, "prueba", "Analítica sanguínea")):
                fecha = dt.date(anio, mes, self.rng.randint(1, 28))
                if not (ind.alta <= fecha <= fin):
                    continue
                resultado = "Sin hallazgos relevantes." if self.rng.random() > 0.12 else \
                    self.rng.choice(["Leve anemia; se repetirá en 30 días.", "Ligera elevación de enzimas hepáticas.",
                                     "Sarro dental; limpieza programada.", "Parásitos intestinales: tratado."])
                registros.append(RegistroSalud(individuo=ind, empresa_id=ind.empresa_id, fecha=fecha, tipo=tipo,
                                               titulo=titulo, resultado=resultado, veterinario="Dra. Marta Veterinaria",
                                               creado_por=self.vet))
        RegistroSalud.objects.bulk_create(registros)
        # Lesiones con su tratamiento
        for _ in range(self.rng.choice([0, 0, 1, 1, 2, 3])):
            inicio = ind.alta + dt.timedelta(days=self.rng.randint(30, max(31, (fin - ind.alta).days - 30)))
            if inicio > fin:
                continue
            dias = self.rng.randint(6, 30)
            alta = inicio + dt.timedelta(days=dias)
            lesion = Lesion.objects.create(
                individuo=ind, empresa_id=ind.empresa_id, fecha_inicio=inicio,
                fecha_fin=alta if alta < self.hoy else None,
                zona=self.rng.choice(["Aleta pectoral", "Extremidad anterior", "Extremidad posterior", "Cola",
                                      "Ojo derecho", "Ojo izquierdo", "Región dorsal", "Boca"]),
                descripcion=self.rng.choice(["Erosión superficial", "Contusión", "Herida por interacción social",
                                             "Conjuntivitis", "Cojera leve", "Rasguño"]),
                gravedad=self.rng.choices(["leve", "moderada", "grave"], [70, 25, 5])[0],
                causa=self.rng.choice(["Interacción con congénere", "Desconocida", "Golpe con el mobiliario"]))
            SeguimientoLesion.objects.bulk_create([
                SeguimientoLesion(lesion=lesion, fecha=inicio + dt.timedelta(days=k),
                                  evolucion=self.rng.choice(["Evoluciona favorablemente.", "Sin cambios.",
                                                             "Mejora clara.", "Casi resuelta."]))
                for k in range(2, dias, 4)])
            producto = self.productos["Meloxicam" if self.rng.random() < 0.6 else "Amoxicilina / ácido clavulánico"]
            self._pauta(ind, "medicacion", producto, inicio, inicio + dt.timedelta(days=min(dias, 10)),
                        motivo=f"Lesión: {lesion.descripcion.lower()}", veces=1 if producto.nombre == "Meloxicam" else 2,
                        dosis=D("0.1") * D(str(max(1, round(ind.peso_medio / 10)))), unidad="ml"
                        if producto.nombre == "Meloxicam" else "comprimido", forma="suspension"
                        if producto.nombre == "Meloxicam" else "comprimido", toma="Mañana")
        # Suplementación de por vida en especies que comen pescado congelado (tiamina y vit. E)
        if especie in ("delfin", "leon_marino", "foca", "pinguino", "nutria"):
            for producto, dosis, unidad, forma in (("Tiamina (vitamina B1)", D(1), "comprimido", "comprimido"),
                                                   ("Vitamina E", D(1), "cápsula", "capsula")):
                inicio = ind.alta
                # Pauta anual que se va prolongando (queda en el histórico de cambios)
                pauta = self._pauta(ind, "suplementacion", self.productos[producto], inicio,
                                    inicio + dt.timedelta(days=364), motivo="Suplementación por dieta de pescado",
                                    veces=1, dosis=dosis, unidad=unidad, forma=forma, toma="Mañana", via="en_alimento",
                                    sin_administraciones=True)
                fin_pauta = pauta.fecha_fin
                while fin_pauta < (ind.fecha_baja or self.hoy):
                    nuevo_fin = fin_pauta + dt.timedelta(days=365)
                    CambioPauta.objects.create(pauta=pauta, accion="prolongar",
                                               detalle={"desde": str(fin_pauta), "hasta": str(nuevo_fin),
                                                        "motivo": "Renovación anual"})
                    fin_pauta = nuevo_fin
                pauta.fecha_fin = None if not ind.fecha_baja else ind.fecha_baja
                pauta.estado = "activa" if not ind.fecha_baja else "finalizada"
                Pauta.objects.filter(pk=pauta.pk).update(fecha_fin=pauta.fecha_fin, estado=pauta.estado)
                self._administraciones(pauta, inicio, min(ind.fecha_baja or self.hoy, self.hoy))
        if especie in ("pinguino",) and self.rng.random() < 0.5:
            inicio = self.inicio + dt.timedelta(days=self.rng.randint(0, 900))
            self._pauta(ind, "medicacion", self.productos["Itraconazol"], inicio, inicio + dt.timedelta(days=29),
                        motivo="Profilaxis de aspergilosis", veces=1, dosis=D(1), unidad="cápsula", forma="capsula",
                        toma="Mañana")

    def _pauta(self, ind, tipo, producto, inicio, fin, motivo, veces, dosis, unidad, forma, toma, via="oral",
               sin_administraciones=False):
        fin_real = min(fin, ind.fecha_baja or fin)
        pauta = Pauta.objects.create(
            individuo=ind, empresa_id=ind.empresa_id, tipo=tipo, producto=producto, via=via, forma=forma,
            dosis=dosis, unidad=unidad, veces_dia=veces, toma=toma, fecha_inicio=inicio, fecha_fin=fin_real,
            estado="finalizada" if fin_real < self.hoy else "activa", motivo=motivo,
            prescrito_por="Dra. Marta Veterinaria", creado_por=self.vet, modificado_por=self.vet)
        CambioPauta.objects.create(pauta=pauta, accion="crear", detalle={"motivo": motivo}, usuario=self.vet)
        if not sin_administraciones:
            self._administraciones(pauta, inicio, min(fin_real, self.hoy))
        return pauta

    def _administraciones(self, pauta, desde, hasta):
        filas = [AdministracionPauta(pauta=pauta, empresa_id=pauta.empresa_id, fecha=d, numero=n, toma=pauta.toma,
                                     administrada=self.rng.random() > 0.015, usuario=None)
                 for d in self.dias(desde, hasta) for n in range(1, pauta.veces_dia + 1)]
        AdministracionPauta.objects.bulk_create(filas, batch_size=LOTE)

    # --- dietas y diario de alimentación -------------------------------------------------
    def _alimentacion(self, individuos, especie, consumo_sede):
        plantilla = DIETAS[especie]
        for ind in individuos:
            fin = ind.fecha_baja or self.hoy
            inicio = ind.alta
            tramos = []
            while inicio <= fin:
                duracion = self.rng.randint(110, 220)
                tramos.append((inicio, min(inicio + dt.timedelta(days=duracion - 1), fin)))
                inicio = inicio + dt.timedelta(days=duracion)
            registros = []
            for n_tramo, (desde, hasta) in enumerate(tramos):
                factor = self.rng.uniform(0.9, 1.1)
                peso_ref = self._peso_en(ind, desde)
                dieta = Dieta.objects.create(
                    individuo=ind, empresa_id=ind.empresa_id, fecha_inicio=desde,
                    fecha_fin=None if (hasta == fin and not ind.fecha_baja) else hasta,
                    motivo="Dieta inicial" if n_tramo == 0 else self.rng.choice(
                        ["Ajuste por peso", "Cambio estacional", "Revisión veterinaria", "Variedad de presas"]),
                    creado_por=self.vet, modificado_por=self.vet)
                lineas = []
                for orden, (nombre_toma, hora, alimentos) in enumerate(plantilla, start=1):
                    toma = TomaDieta.objects.create(dieta=dieta, orden=orden, nombre=nombre_toma,
                                                    hora=dt.time.fromisoformat(hora))
                    for nombre_alimento, g_por_kg in alimentos:
                        gramos = max(5, round(g_por_kg * peso_ref * factor / 5) * 5)
                        unidad, cantidad = ("kg", D(gramos) / 1000) if gramos >= 1000 else ("g", D(gramos))
                        lineas.append(LineaDieta(toma=toma, alimento=self.alimentos[nombre_alimento],
                                                 cantidad=cantidad, unidad=unidad))
                LineaDieta.objects.bulk_create(lineas)
                for d in self.dias(desde, min(hasta, self.hoy)):
                    apetito = self._normal(0.97, 0.06, 0.55, 1.12)
                    rechazo = self.rng.random() < 0.01
                    for linea in lineas:
                        pautado = linea.gramos
                        consumido = D(0) if rechazo else (pautado * D(str(round(apetito, 3)))).quantize(D("1"))
                        a = linea.alimento
                        registros.append(RegistroAlimentacion(
                            individuo=ind, empresa_id=ind.empresa_id, fecha=d, toma=linea.toma.nombre,
                            orden_toma=linea.toma.orden, hora=linea.toma.hora, alimento=a, pautado_g=pautado,
                            consumido_g=consumido, kcal=a.kcal(consumido),
                            observaciones="Rechaza la toma" if rechazo else ""))
                        consumo_sede[d][a.pk] += consumido / 1000
            RegistroAlimentacion.objects.bulk_create(registros, batch_size=LOTE)

    # --- personal y diario de entrenos ------------------------------------------------------
    def _personal(self, empresa, equipo, cuidador):
        """3-5 personas por equipo; la primera es la ficha del usuario cuidador del equipo."""
        gente = []
        nombres = self.rng.sample(NOMBRES_PERSONAL, k=5)
        for i in range(self.rng.randint(3, 5)):
            usuario = cuidador if i == 0 else None
            p = Personal(empresa=empresa, nombre=nombres[i],
                         apellidos=f"{self.rng.choice(APELLIDOS)} {self.rng.choice(APELLIDOS)}",
                         puesto="Cuidador/a" if i else "Responsable de equipo", usuario=usuario,
                         email=f"personal.{equipo.pk}.{i}@demo.invalid")
            p.save()
            p.equipos.add(equipo)
            gente.append(p)
        return gente

    def _config_diario(self, nodo, nivel, perfil=None, **campos):
        cfg = ConfiguracionDiario(nivel=nivel, **{nivel: nodo}, **campos)
        cfg.antes_de_validar()
        cfg.save()
        if perfil:
            ReglaComportamiento.objects.bulk_create(
                ReglaComportamiento(configuracion=cfg, comportamiento=self.comportamientos[n], incluir=True)
                for n in sorted(PERFILES_DIARIO[perfil]))
        return cfg

    def _diario(self, equipo, individuos, personal, perfil):
        """Sesiones de los últimos años con la configuración que resulta de la herencia."""
        from diario.configuracion import resolver

        # Ajustes por equipo e individuo para que se vea la herencia.
        if perfil == "marino":
            self._config_diario(equipo, "equipo", entrenadores_min=2, entrenadores_max=3, duracion_defecto=20,
                                pedir_tipo_sesion=True)
        elif perfil == "ave":
            self._config_diario(equipo, "equipo", entrenadores_max=2, duracion_defecto=10)
        if individuos and perfil in ("marino", "terrestre"):
            cfg = self._config_diario(individuos[0], "individuo", pedir_interacciones=True)
            ReglaComportamiento.objects.create(configuracion=cfg, comportamiento=self.comportamientos["Ecografía"
                                               if perfil == "marino" else "Toma de temperatura"], incluir=False)
        laborable, finde = FRECUENCIA[perfil]
        horas = [dt.time(9, 30), dt.time(11, 15), dt.time(13, 0), dt.time(16, 0), dt.time(17, 30)]
        dias_total = (self.hoy - self.inicio).days or 1
        sesiones, extra = [], []
        for ind in individuos:
            config = resolver(individuo=ind)
            comps = list(config.comportamientos)
            base = {c.pk: self.rng.uniform(0.25, 0.55) for c in comps}  # nivel inicial (fracción del rango)
            for d in self.dias(max(ind.alta, self.inicio)):
                if not self._activo(ind, d):
                    continue
                n = laborable if d.weekday() < 5 else finde
                n = int(n) + (1 if self.rng.random() < n - int(n) else 0)
                for numero, hora in enumerate(sorted(self.rng.sample(horas, k=min(n, len(horas)))), start=1):
                    s = SesionDiario(individuo=ind, fecha=d, numero=numero, hora_inicio=hora,
                                     duracion_min=self.rng.choice([config.duracion_defecto, 10, 15, 20, 30]),
                                     tipo_sesion=self.rng.choice(TIPOS_SESION) if config.pedir_tipo_sesion else "",
                                     interacciones=self.rng.randint(5, 40) if config.pedir_interacciones else None,
                                     comentario=self.rng.choice(COMENTARIOS), creado_por=None)
                    s.asignar_nodo(equipo)
                    sesiones.append(s)
                    k = self.rng.randint(config.entrenadores_min, min(config.entrenadores_max, len(personal)))
                    elegidos = self.rng.sample(personal, k=max(1, k))
                    progreso = (d - self.inicio).days / dias_total
                    valores = []
                    for c in self.rng.sample(comps, k=min(len(comps), self.rng.randint(3, 6))):
                        mn, mx, paso = float(c.minimo or 0), float(c.maximo or 5), float(c.paso or 1)
                        if c.unidad == "veces":
                            v = max(0, round(self.rng.expovariate(1.5)))
                        else:
                            frac = min(1.0, base[c.pk] + (0.85 - base[c.pk]) * progreso + self.rng.gauss(0, 0.1))
                            v = mn + max(0.0, frac) * (mx - mn)
                            v = round(v / paso) * paso
                        valores.append((c, D(str(min(mx, max(mn, v))))))
                    extra.append((elegidos, valores))
        SesionDiario.objects.bulk_create(sesiones, batch_size=LOTE)
        participantes, valores = [], []
        rol_principal, rol_apoyo = self.roles_entreno[0], self.roles_entreno[1]
        for s, (elegidos, vals) in zip(sesiones, extra):
            for i, p in enumerate(elegidos, start=1):
                participantes.append(ParticipanteSesion(sesion=s, personal=p, orden=i,
                                                        rol=rol_principal if i == 1 else rol_apoyo))
            for c, v in vals:
                valores.append(ValorComportamiento(sesion=s, comportamiento=c, valor=v))
        ParticipanteSesion.objects.bulk_create(participantes, batch_size=LOTE)
        ValorComportamiento.objects.bulk_create(valores, batch_size=LOTE)
        # Parte de la ración se da en los entrenos (últimos 6 meses): ya está incluida en lo consumido.
        if perfil in ("marino", "terrestre"):
            desde = self.hoy - dt.timedelta(days=180)
            primera = {}
            for r in (RegistroAlimentacion.objects.filter(individuo__in=individuos, fecha__gte=desde, pautado_g__gt=0,
                                                          consumido_g__gt=0)
                      .order_by("individuo_id", "fecha", "orden_toma").only("pk", "individuo_id", "fecha",
                                                                            "consumido_g")):
                primera.setdefault((r.individuo_id, r.fecha), r)
            aportes = []
            for s in sesiones:
                r = primera.get((s.individuo_id, s.fecha))
                if r is not None and s.numero == 1 and self.rng.random() < 0.7:
                    aportes.append(AlimentoSesion(sesion=s, registro=r,
                                                  gramos=(r.consumido_g * D("0.3")).quantize(D("1"))))
            AlimentoSesion.objects.bulk_create(aportes, batch_size=LOTE)

    # --- enriquecimiento --------------------------------------------------------------------
    def _enriquecimiento(self, equipo, individuos):
        catalogo = []
        for tipo, nombres in ENRIQUECIMIENTO.items():
            for nombre in self.rng.sample(nombres, k=self.rng.randint(2, 4)):
                a = ActividadEnriquecimiento(nombre=nombre, tipo=tipo, duracion_min=self.rng.choice([15, 30, 60]),
                                             descripcion=f"{nombre} adaptado a {equipo.nombre.lower()}.")
                a.asignar_nodo(equipo)
                a.save()
                catalogo.append(a)
        for anio in range(self.inicio.year, self.hoy.year + 1):
            desde = max(dt.date(anio, 1, 1), self.inicio)
            hasta = dt.date(anio, 12, 31)
            modo = ["equitativo", "proporcional", "personalizado"][anio % 3]
            plan = PlanEnriquecimiento(nombre=f"Plan {anio} · {equipo.nombre}", fecha_inicio=desde,
                                       fecha_fin=hasta, modo=modo,
                                       pesos={"motriz": 25, "sensorial": 20, "alimentacion": 25, "estructural": 10,
                                              "cognitivo": 20} if modo == "personalizado" else {})
            plan.asignar_nodo(equipo)
            plan.save()
            plan.actividades.set(catalogo)
            plan.individuos.set([i for i in individuos if i.alta <= hasta and (not i.fecha_baja or i.fecha_baja >= desde)])
            filas = []
            for fecha, orden, actividad in generar_calendario(desde, hasta, catalogo, modo, 1, plan.pesos,
                                                              semilla=plan.pk):
                pasada = fecha <= self.hoy
                filas.append(SesionEnriquecimiento(
                    plan=plan, empresa_id=plan.empresa_id, fecha=fecha, orden=orden, actividad=actividad,
                    realizada=(self.rng.random() > 0.08) if pasada else None,
                    valoracion=self.rng.choices([2, 3, 4, 5], [5, 25, 45, 25])[0] if pasada else None))
            SesionEnriquecimiento.objects.bulk_create(filas, batch_size=LOTE)

    # --- almacenes ------------------------------------------------------------------------
    def _movimientos(self, empresa, almacenes, consumo_sede):
        """Entradas semanales de proveedor al almacén según conservación, traspasos diarios a
        la nevera de la cocina y salida diaria a alimentación igual a lo consumido."""
        if not consumo_sede:
            return
        alimentos = {a.pk: a for a in Alimento.objects.filter(pk__in={k for d in consumo_sede.values() for k in d})}
        nevera = almacenes["nevera"]
        movimientos = []
        tz = timezone.get_current_timezone()
        fechas = sorted(consumo_sede)
        semana = defaultdict(D)
        for i, d in enumerate(fechas):
            if d.weekday() == 0 or i == 0:
                # Pedido de la semana: consumo de los próximos 7 días + 10 %
                semana = defaultdict(D)
                for d2 in fechas[i:i + 7]:
                    for a, kg in consumo_sede[d2].items():
                        semana[a] += kg
                for a, kg in semana.items():
                    if kg <= 0:
                        continue
                    alimento = alimentos[a]
                    movimientos.append(MovimientoAlimento(
                        empresa=empresa, tipo="entrada", fecha=dt.datetime.combine(d, dt.time(7, 30), tzinfo=tz),
                        alimento=alimento, cantidad_kg=(kg * D("1.10")).quantize(D("0.001")),
                        destino=almacenes[alimento.conservacion], lote=f"L{d:%y%m%d}-{a}",
                        caducidad=d + dt.timedelta(days=365 if alimento.conservacion == "congelado" else 10),
                        proveedor=self.rng.choice(["Pescados del Cantábrico", "Frutas Huerta Sur", "Nutrición Zoo"]),
                        documento=f"ALB-{d:%Y%m%d}-{a}"))
            for a, kg in consumo_sede[d].items():
                if kg <= 0:
                    continue
                alimento = alimentos[a]
                cantidad = kg.quantize(D("0.001"))
                if cantidad <= 0:
                    continue
                movimientos.append(MovimientoAlimento(
                    empresa=empresa, tipo="traspaso", fecha=dt.datetime.combine(d, dt.time(7, 45), tzinfo=tz),
                    alimento=alimento, cantidad_kg=cantidad, origen=almacenes[alimento.conservacion], destino=nevera))
                movimientos.append(MovimientoAlimento(
                    empresa=empresa, tipo="consumo", fecha=dt.datetime.combine(d, dt.time(18, 0), tzinfo=tz),
                    alimento=alimento, cantidad_kg=cantidad, origen=nevera))
            if d.weekday() == 6 and self.rng.random() < 0.3 and semana:
                a = self.rng.choice(list(semana))
                merma = (semana[a] * D("0.02")).quantize(D("0.001"))
                if merma > 0:
                    movimientos.append(MovimientoAlimento(
                        empresa=empresa, tipo="merma", fecha=dt.datetime.combine(d, dt.time(19, 0), tzinfo=tz),
                        alimento=alimentos[a], cantidad_kg=merma, origen=almacenes[alimentos[a].conservacion],
                        notas="Producto en mal estado"))
        MovimientoAlimento.objects.bulk_create(movimientos, batch_size=LOTE)
        self.log(f"  {len(movimientos)} movimientos de almacén")
