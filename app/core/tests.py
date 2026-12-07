from django.test import TestCase

from core.models import ConflictoVersion, HistorialCambio
from organizacion.models import Empresa


class VersionadoTests(TestCase):
    def test_conflicto_si_otro_guardo_antes(self):
        e = Empresa(nombre="Zoo").guardar_versionado()
        copia_a = Empresa.objects.get(pk=e.pk)
        copia_b = Empresa.objects.get(pk=e.pk)
        copia_a.notas = "A"
        copia_a.guardar_versionado(version_leida=1)
        copia_b.notas = "B"
        with self.assertRaises(ConflictoVersion):
            copia_b.guardar_versionado(version_leida=1)
        self.assertEqual(Empresa.objects.get(pk=e.pk).notas, "A")
        self.assertEqual(HistorialCambio.objects.filter(objeto_id=e.pk).count(), 2)

    def test_salud(self):
        self.assertEqual(self.client.get("/salud-web/").status_code, 200)



class ExportarTests(TestCase):
    def test_csv_y_pdf(self):
        from core.exportar import Grafico, Kpis, Serie, Tabla, csv_respuesta, pdf_bytes

        r = csv_respuesta("prueba", ["A", "B"], [[1, "x;y"], [None, True]])
        contenido = r.content.decode("utf-8")
        self.assertTrue(contenido.startswith("\ufeff"))
        self.assertIn('"x;y"', contenido)
        pdf = pdf_bytes("Prueba", [Kpis([("n", 1)]), Grafico("g", ["a", "b"], [Serie("s", [1, None])]),
                                   Tabla(["A"], [["<b>&</b>"]])])
        self.assertTrue(pdf.startswith(b"%PDF"))
