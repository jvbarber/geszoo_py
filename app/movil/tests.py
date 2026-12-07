"""Pruebas del trabajo sin conexión desde tabletas (API de sincronización).
Ejecutar:  docker compose run --rm -e GESZOO_TESTS=1 web python manage.py test movil"""
import base64
import datetime as dt
import hashlib
import io
import json
import shutil
import tempfile
import uuid
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from actividades.models import Conducta, Sesion, TipoActividad
from alimentacion.models import Alimento, Dieta, GrupoAlimento, LineaDieta, RegistroAlimentacion, TomaDieta
from cuentas.catalogo import sincronizar_permisos
from cuentas.models import AmbitoUsuario, AsignacionRol, Permiso, Rol, Usuario
from cuentas.tests import organigrama
from individuos.models import Especie, FotoRegistro, Individuo, Observacion
from instalaciones.models import Control, Instalacion, Parametro, ParametroInstalacion
from salud.models import Lesion, Peso, SeguimientoLesion

from .models import Dispositivo, OperacionSync, PinUsuario

MEDIA = tempfile.mkdtemp(prefix="gz-test-media-")


def jpeg(ancho=40, alto=30):
    from PIL import Image

    salida = io.BytesIO()
    Image.new("RGB", (ancho, alto), (200, 50, 50)).save(salida, "JPEG")
    return salida.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class BaseMovil(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        sincronizar_permisos()
        self.e, self.s, self.d, self.dep, self.eq1, self.eq2 = organigrama("Zoo A")
        self.especie = Especie.objects.create(nombre="Delfín mular")
        self.ind = self._individuo("Nala", self.eq1)
        self.compartido = self._individuo("Kira", self.eq2)
        self.compartido.equipos_compartidos.add(self.eq1)
        self.ajeno = self._individuo("Otro", self.eq2)
        rol = Rol.objects.create(nombre="Cuidador")
        rol.permisos.set(Permiso.objects.filter(codigo__in=[
            "individuos.ver", "peso.ver", "peso.crear", "peso.editar", "alimentacion.ver", "alimentacion.editar",
            "controles.ver", "controles.crear", "controles.editar", "entrenamientos.ver", "entrenamientos.crear",
            "fichas_medicas.ver", "fichas_medicas.crear", "fichas_medicas.editar", "observaciones.ver",
            "observaciones.crear", "observaciones.editar"]))
        self.ana = self._persona("ana@a.test", "Ana", rol, "equipo", self.eq1)
        self.sin_pin = self._persona("luis@a.test", "Luis", rol, "equipo", self.eq1, pin=None)
        self.otro_equipo = self._persona("eva@a.test", "Eva", rol, "equipo", self.eq2)
        self.disp = Dispositivo.objects.create(nombre="Tableta delfines", equipo=self.eq1, creado_por=self.ana)
        codigo = self.disp.nuevo_codigo()
        r = self.client.post(reverse("movil:api_vincular"), json.dumps({"codigo": codigo}), content_type="application/json")
        self.token = r.json()["token"]

    def _individuo(self, nombre, equipo):
        ind = Individuo(nombre=nombre, especie=self.especie, equipo=equipo)
        ind.asignar_nodo(equipo)
        ind.save()
        return ind

    def _persona(self, email, nombre, rol, nivel, nodo, pin="482915"):
        u = Usuario.objects.create_user(email, "x", nombre=nombre, empresa=self.e)
        AsignacionRol.objects.create(usuario=u, rol=rol)
        a = AmbitoUsuario(usuario=u, nivel=nivel, empresa=self.e, **{nivel: nodo})
        a.full_clean()
        a.save()
        if pin:
            PinUsuario.establecer(u, pin)
        return u

    def api(self, nombre, cuerpo=None, token=None):
        cabeceras = {"HTTP_AUTHORIZATION": f"Dispositivo {token or self.token}"}
        url = reverse(f"movil:api_{nombre}")
        if cuerpo is None:
            return self.client.get(url, **cabeceras)
        return self.client.post(url, json.dumps(cuerpo), content_type="application/json", **cabeceras)

    def op(self, tipo, datos, usuario=None, uid=None):
        return {"uuid": str(uid or uuid.uuid4()), "tipo": tipo, "usuario": (usuario or self.ana).pk,
                "momento": timezone.now().isoformat(), "datos": datos}

    def enviar(self, *ops):
        r = self.api("enviar", {"operaciones": list(ops)})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["resultados"]


class VinculacionTests(BaseMovil):
    def test_codigo_de_un_solo_uso_y_token(self):
        self.assertEqual(self.api("estado").status_code, 200)
        self.assertEqual(self.api("estado", token="falso").status_code, 401)
        self.disp.refresh_from_db()
        self.assertEqual(self.disp.token_hash, hashlib.sha256(self.token.encode()).hexdigest())
        self.assertEqual(self.disp.codigo_hash, "")

    def test_codigo_caducado_o_erroneo(self):
        codigo = self.disp.nuevo_codigo()
        Dispositivo.objects.filter(pk=self.disp.pk).update(codigo_caduca=timezone.now() - dt.timedelta(minutes=1))
        r = self.client.post(reverse("movil:api_vincular"), json.dumps({"codigo": codigo}), content_type="application/json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(reverse("movil:api_vincular"), json.dumps({"codigo": "AAAAA-BBBBB"}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_revocar_corta_el_acceso(self):
        self.disp.revocar(self.ana)
        self.assertEqual(self.api("datos").status_code, 401)
        self.assertEqual(self.api("enviar", {"operaciones": []}).status_code, 401)


class DatosTests(BaseMovil):
    def test_alcance_del_equipo(self):
        datos = self.api("datos").json()
        nombres = {i["nombre"] for i in datos["individuos"]}
        self.assertEqual(nombres, {"Nala", "Kira"})  # el suyo y el compartido, nunca el ajeno
        usuarios = {u["nombre"] for u in datos["usuarios"]}
        self.assertEqual(usuarios, {"Ana"})  # sin PIN o de otro equipo: no aparecen
        ana = datos["usuarios"][0]
        self.assertNotIn("usuarios.ver", ana["permisos"])
        self.assertIn("peso.crear", ana["permisos"])
        # El verificador del PIN es PBKDF2 y la tableta puede comprobarlo sin conexión.
        pin = ana["pin"]
        esperado = base64.b64encode(hashlib.pbkdf2_hmac(
            "sha256", b"482915", base64.b64decode(pin["sal"]), pin["iteraciones"])).decode()
        self.assertEqual(esperado, pin["verificador"])
        self.assertNotIn("482915", json.dumps(datos))

    def test_hoja_diaria_generada(self):
        grupo = GrupoAlimento.objects.create(nombre="Pescado")
        arenque = Alimento.objects.create(nombre="Arenque", grupo=grupo, kcal_kg=Decimal("1500"))
        dieta = Dieta(individuo=self.ind, fecha_inicio=timezone.localdate() - dt.timedelta(days=30))
        dieta.save()
        toma = TomaDieta.objects.create(dieta=dieta, orden=1, nombre="Mañana")
        LineaDieta.objects.create(toma=toma, alimento=arenque, cantidad=Decimal("1.5"), unidad="kg")
        datos = self.api("datos").json()
        hoy = [r for r in datos["alimentacion"] if r["fecha"] == timezone.localdate().isoformat()]
        self.assertEqual(len(hoy), 1)
        self.assertEqual(hoy[0]["pautado_g"], "1500")  # sin notación científica


class OperacionesTests(BaseMovil):
    def test_peso_idempotente_y_atribuido(self):
        op = self.op("peso.crear", {"individuo": self.ind.pk, "fecha": timezone.localdate().isoformat(),
                                    "peso_kg": "152,5", "notas": "tras la toma"})
        [r1] = self.enviar(op)
        self.assertEqual(r1["estado"], "aplicada", r1)
        [r2] = self.enviar(op)  # la wifi se cortó tras enviar: se reenvía lo mismo
        self.assertTrue(r2.get("repetida"))
        self.assertEqual(Peso.objects.count(), 1)
        peso = Peso.objects.get()
        self.assertEqual(peso.usuario, self.ana)
        self.assertEqual(peso.peso_kg, Decimal("152.5"))
        registro = OperacionSync.objects.get()
        self.assertEqual((registro.dispositivo, registro.usuario), (self.disp, self.ana))

    def test_correccion_con_conflicto(self):
        [r] = self.enviar(self.op("peso.crear", {"individuo": self.ind.pk, "fecha": timezone.localdate().isoformat(),
                                                 "peso_kg": "150"}))
        base = r["objeto"]["modificado"]
        # Otra persona lo cambia en la web mientras la tableta está sin conexión.
        peso = Peso.objects.get()
        peso.notas = "corregido en la web"
        peso.save()
        [c] = self.enviar(self.op("peso.editar", {"id": peso.pk, "base": base, "fecha": peso.fecha.isoformat(),
                                                  "peso_kg": "151"}))
        self.assertEqual(c["estado"], "conflicto")
        self.assertEqual(c["actual"]["notas"], "corregido en la web")
        peso.refresh_from_db()
        self.assertEqual(peso.peso_kg, Decimal("150"))
        # Con la versión actual sí se aplica.
        [ok] = self.enviar(self.op("peso.editar", {"id": peso.pk, "base": c["actual"]["modificado"],
                                                   "fecha": peso.fecha.isoformat(), "peso_kg": "151"}))
        self.assertEqual(ok["estado"], "aplicada", ok)

    def test_fuera_de_ventana_de_correccion(self):
        peso = Peso.objects.create(individuo=self.ind, fecha=timezone.localdate() - dt.timedelta(days=30),
                                   peso_kg=Decimal("140"))
        [r] = self.enviar(self.op("peso.editar", {"id": peso.pk, "base": peso.modificado.isoformat(),
                                                  "fecha": peso.fecha.isoformat(), "peso_kg": "141"}))
        self.assertEqual(r["estado"], "error")

    def test_alcance_permisos_y_datos_maestros(self):
        hoy = timezone.localdate().isoformat()
        r_ajeno, r_sin_permiso, r_maestro, r_usuario = self.enviar(
            self.op("peso.crear", {"individuo": self.ajeno.pk, "fecha": hoy, "peso_kg": "10"}),
            self.op("peso.borrar", {"id": 1, "base": "x"}),
            self.op("individuo.editar", {"id": self.ind.pk, "nombre": "Cambiado"}),
            self.op("peso.crear", {"individuo": self.ind.pk, "fecha": hoy, "peso_kg": "10"}, usuario=self.otro_equipo),
        )
        self.assertEqual([r["estado"] for r in (r_ajeno, r_sin_permiso, r_maestro, r_usuario)], ["error"] * 4)
        self.assertIn("peso.borrar", r_sin_permiso["error"])
        self.ind.refresh_from_db()
        self.assertEqual(self.ind.nombre, "Nala")
        self.assertFalse(Peso.objects.exists())
        # El individuo compartido con el equipo sí se puede registrar.
        [ok] = self.enviar(self.op("peso.crear", {"individuo": self.compartido.pk, "fecha": hoy, "peso_kg": "80"}))
        self.assertEqual(ok["estado"], "aplicada", ok)

    def test_un_error_no_frena_el_resto(self):
        hoy = timezone.localdate().isoformat()
        resultados = self.enviar(
            self.op("peso.crear", {"individuo": self.ind.pk, "fecha": hoy, "peso_kg": "abc"}),
            self.op("peso.crear", {"individuo": self.ind.pk, "fecha": hoy, "peso_kg": "100"}),
            self.op("peso.crear", {"individuo": self.ind.pk, "fecha": hoy, "peso_kg": "101"}),  # mismo día: único
        )
        self.assertEqual([r["estado"] for r in resultados], ["error", "aplicada", "error"])

    def test_hoja_diaria_anotar(self):
        grupo = GrupoAlimento.objects.create(nombre="Pescado")
        arenque = Alimento.objects.create(nombre="Arenque", grupo=grupo, kcal_kg=Decimal("1500"))
        fila = RegistroAlimentacion.objects.create(individuo=self.ind, fecha=timezone.localdate(), toma="Mañana",
                                                   alimento=arenque, pautado_g=Decimal("1500"))
        [r] = self.enviar(self.op("alimentacion.anotar", {"id": fila.pk, "base": fila.modificado.isoformat(),
                                                          "consumido_g": "1200", "observaciones": "dejó dos"}))
        self.assertEqual(r["estado"], "aplicada", r)
        fila.refresh_from_db()
        self.assertEqual((fila.consumido_g, fila.kcal, fila.usuario), (Decimal("1200"), Decimal("1800.0"), self.ana))
        # Una segunda tableta con la versión antigua entra en conflicto.
        [c] = self.enviar(self.op("alimentacion.anotar", {"id": fila.pk, "base": r["objeto"]["modificado"][:10],
                                                          "consumido_g": "0"}))
        self.assertEqual(c["estado"], "error")  # base mal formada
        viejo = (fila.modificado - dt.timedelta(seconds=5)).isoformat()
        [c] = self.enviar(self.op("alimentacion.anotar", {"id": fila.pk, "base": viejo, "consumido_g": "0"}))
        self.assertEqual(c["estado"], "conflicto")

    def test_control_de_instalacion(self):
        piscina = Instalacion(nombre="Piscina A", tipo="animales", subtipo="piscina")
        piscina.asignar_nodo(self.eq1)
        piscina.save()
        temp = Parametro.objects.create(nombre="Temperatura", codigo="temp", unidad="ºC")
        cloro = Parametro.objects.create(nombre="Cloro libre", codigo="cloro", unidad="mg/l")
        limpio = Parametro.objects.create(nombre="Limpieza", codigo="limpieza", tipo="si_no")
        ParametroInstalacion.objects.create(instalacion=piscina, parametro=temp, minimo=18, maximo=24)
        ParametroInstalacion.objects.create(instalacion=piscina, parametro=cloro, minimo=Decimal("0.5"), maximo=2)
        ParametroInstalacion.objects.create(instalacion=piscina, parametro=limpio, obligatorio=False)
        self.assertEqual([i["nombre"] for i in self.api("datos").json()["instalaciones"]], ["Piscina A"])
        momento = timezone.now().isoformat()
        falta, ok = self.enviar(
            self.op("control.crear", {"instalacion": piscina.pk, "fecha_hora": momento, "valores": {str(temp.pk): "21"}}),
            self.op("control.crear", {"instalacion": piscina.pk, "fecha_hora": momento,
                                      "valores": {str(temp.pk): "26,5", str(cloro.pk): "1.2", str(limpio.pk): False}}),
        )
        self.assertEqual(falta["estado"], "error")
        self.assertIn(str(cloro.pk), falta["campos"])
        self.assertEqual(ok["estado"], "aplicada", ok)
        self.assertEqual(ok["incidencias"], 2)  # temperatura alta y sin limpiar
        control = Control.objects.get()
        self.assertEqual((control.usuario, control.valores.count()), (self.ana, 3))

    def test_entrenamiento_con_conductas(self):
        tipo = TipoActividad.objects.create(nombre="Sesión médica", categoria="entrenamiento")
        conducta = Conducta.objects.create(nombre="Presentar aleta")
        [r] = self.enviar(self.op("sesion.crear", {
            "tipo": tipo.pk, "fecha": timezone.localdate().isoformat(), "hora": "10:30", "duracion_min": "15",
            "participantes": [{"individuo": self.ind.pk, "valoracion": "4",
                               "evaluaciones": [{"conducta": conducta.pk, "nivel": 3}]}]}))
        self.assertEqual(r["estado"], "aplicada", r)
        sesion = Sesion.objects.get()
        self.assertEqual((sesion.equipo, sesion.responsable), (self.eq1, self.ana))
        self.assertEqual(sesion.participaciones.get().evaluaciones.get().nivel, 3)
        # Sin permiso de actividades (solo entrenamientos) no puede crear actividades.
        actividad = TipoActividad.objects.create(nombre="Juego", categoria="actividad")
        [r] = self.enviar(self.op("sesion.crear", {"tipo": actividad.pk, "fecha": timezone.localdate().isoformat(),
                                                   "participantes": [{"individuo": self.ind.pk}]}))
        self.assertEqual(r["estado"], "error")

    def test_lesion_seguimiento_y_fotos_creados_sin_conexion(self):
        hoy = timezone.localdate().isoformat()
        lesion = self.op("lesion.crear", {"individuo": self.ind.pk, "fecha_inicio": hoy, "zona": "Aleta dorsal",
                                          "descripcion": "Rozadura", "gravedad": "leve"})
        seguimiento = self.op("seguimiento.crear", {"lesion_ref": lesion["uuid"], "fecha": hoy,
                                                    "evolucion": "Mejora", "alta": True})
        r1, r2 = self.enviar(lesion, seguimiento)
        self.assertEqual((r1["estado"], r2["estado"]), ("aplicada", "aplicada"), (r1, r2))
        les = Lesion.objects.get()
        self.assertEqual((les.creado_por, les.fecha_fin), (self.ana, timezone.localdate()))
        self.assertEqual(SeguimientoLesion.objects.get().creado_por, self.ana)
        foto = self.op("foto.subir", {"destino": "seguimiento", "ref": seguimiento["uuid"], "fecha_hora": timezone.now().isoformat()})
        r = self.client.post(reverse("movil:api_foto"), {"operacion": json.dumps(foto),
                                                         "foto": SimpleUploadedFile("x.jpg", jpeg(), "image/jpeg")},
                             HTTP_AUTHORIZATION=f"Dispositivo {self.token}")
        self.assertEqual(r.json()["resultado"]["estado"], "aplicada", r.content)
        f = FotoRegistro.objects.get()
        self.assertEqual((f.lesion, f.individuo, f.usuario), (les, self.ind, self.ana))
        # No es una imagen: se rechaza.
        malo = self.op("foto.subir", {"destino": "lesion", "id": les.pk})
        r = self.client.post(reverse("movil:api_foto"), {"operacion": json.dumps(malo),
                                                         "foto": SimpleUploadedFile("x.jpg", b"<script>", "image/jpeg")},
                             HTTP_AUTHORIZATION=f"Dispositivo {self.token}")
        self.assertEqual(r.json()["resultado"]["estado"], "error")
        self.assertEqual(FotoRegistro.objects.count(), 1)

    def test_referencia_a_operacion_rechazada(self):
        obs = self.op("observacion.crear", {"individuo": self.ajeno.pk, "fecha_hora": timezone.now().isoformat(),
                                            "texto": "Nada"})
        foto = self.op("foto.subir", {"destino": "observacion", "ref": obs["uuid"]})
        [r] = self.enviar(obs)
        self.assertEqual(r["estado"], "error")
        r = self.client.post(reverse("movil:api_foto"), {"operacion": json.dumps(foto),
                                                         "foto": SimpleUploadedFile("x.jpg", jpeg(), "image/jpeg")},
                             HTTP_AUTHORIZATION=f"Dispositivo {self.token}")
        self.assertEqual(r.json()["resultado"]["estado"], "error")
        # Corregida la observación (mismo uuid), la foto ya se puede enviar.
        obs["datos"]["individuo"] = self.ind.pk
        [r] = self.enviar(obs)
        self.assertEqual(r["estado"], "aplicada", r)
        r = self.client.post(reverse("movil:api_foto"), {"operacion": json.dumps(foto),
                                                         "foto": SimpleUploadedFile("x.jpg", jpeg(), "image/jpeg")},
                             HTTP_AUTHORIZATION=f"Dispositivo {self.token}")
        self.assertEqual(r.json()["resultado"]["estado"], "aplicada", r.content)
        self.assertEqual(Observacion.objects.get().fotos.count(), 1)


class WebTests(BaseMovil):
    def test_pin_y_gestion_de_tabletas(self):
        self.client.force_login(self.sin_pin)
        r = self.client.post(reverse("movil:pin"), {"pin": "1234", "repetir": "1234"})
        self.assertEqual(r.status_code, 200)  # demasiado fácil
        self.assertFalse(PinUsuario.objects.filter(usuario=self.sin_pin).exists())
        self.client.post(reverse("movil:pin"), {"pin": "730519", "repetir": "730519"})
        self.assertTrue(PinUsuario.objects.get(usuario=self.sin_pin).comprobar("730519"))
        # Sin permiso de tabletas no ve la gestión.
        self.assertEqual(self.client.get(reverse("movil:tabletas")).status_code, 403)

    def test_admin_crea_y_revoca(self):
        admin = Usuario.objects.create_user("admin@a.test", "x", nombre="Admin", empresa=self.e, es_admin_empresa=True)
        self.client.force_login(admin)
        r = self.client.post(reverse("movil:nueva_tableta"), {"nombre": "Tableta 2", "equipo": self.eq2.pk})
        nueva = Dispositivo.objects.get(nombre="Tableta 2")
        r = self.client.get(r["Location"])
        self.assertContains(r, "-")  # el código se muestra una vez
        self.assertTrue(nueva.vinculable)
        self.client.post(reverse("movil:tableta_revocar", args=[self.disp.pk]))
        self.assertEqual(self.api("estado").status_code, 401)

    def test_aplicacion_y_service_worker(self):
        r = self.client.get(reverse("movil:app"))
        self.assertContains(r, 'id="gz-config"')
        self.assertContains(r, "Vincular esta tableta")
        self.assertContains(r, "Vincular esta tauleta")  # valencià
        self.assertContains(r, "Link this tablet")       # english
        r = self.client.get(reverse("movil:sw"))
        self.assertEqual(r["Content-Type"], "text/javascript; charset=utf-8")
        self.assertIn(b"importScripts", r.content)
        self.assertEqual(self.client.get(reverse("movil:manifest")).json()["display"], "standalone")
