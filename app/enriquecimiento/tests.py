import datetime as dt
from collections import Counter
from types import SimpleNamespace

from django.test import SimpleTestCase

from .generador import cupos, generar, secuencia_tipos


def acts(**por_tipo):
    pk = 0
    salida = []
    for tipo, n in por_tipo.items():
        for _ in range(n):
            pk += 1
            salida.append(SimpleNamespace(pk=pk, tipo=tipo))
    return salida


class GeneradorTests(SimpleTestCase):
    def test_equitativo_reparte_igual(self):
        c = cupos({"motriz": [1, 2, 3], "sensorial": [1], "cognitivo": [1, 2]}, 30, "equitativo")
        self.assertEqual(c, {"motriz": 10, "sensorial": 10, "cognitivo": 10})

    def test_proporcional_suma_exacta(self):
        c = cupos({"motriz": [1, 2, 3], "sensorial": [1]}, 365, "proporcional")
        self.assertEqual(sum(c.values()), 365)
        self.assertGreater(c["motriz"], c["sensorial"] * 2)

    def test_personalizado(self):
        c = cupos({"motriz": [1], "sensorial": [1]}, 100, "personalizado", {"motriz": 70, "sensorial": 30})
        self.assertEqual(c, {"motriz": 70, "sensorial": 30})

    def test_sin_repetir_tipo_seguido(self):
        orden = secuencia_tipos({"a": 10, "b": 10, "c": 10})
        self.assertTrue(all(x != y for x, y in zip(orden, orden[1:])))

    def test_reparto_uniforme_de_actividades(self):
        cal = generar(dt.date(2026, 1, 1), dt.date(2026, 12, 31), acts(motriz=3, sensorial=2, alimentacion=1,
                                                                        estructural=2, cognitivo=2))
        self.assertEqual(len(cal), 365)
        veces = Counter(a.pk for _, _, a in cal)
        # Mismo tipo => mismas veces ±1
        for tipo in ("motriz", "sensorial", "estructural", "cognitivo"):
            n = [v for (pk, v) in veces.items() if next(a for _, _, a in cal if a.pk == pk).tipo == tipo]
            self.assertLessEqual(max(n) - min(n), 1)
        # Cada tipo aparece en todos los meses
        por_mes = Counter((f.month, a.tipo) for f, _, a in cal)
        self.assertTrue(all(por_mes[(m, t)] > 0 for m in range(1, 13)
                            for t in ("motriz", "sensorial", "alimentacion", "estructural", "cognitivo")))

    def test_varias_por_dia(self):
        cal = generar(dt.date(2026, 3, 1), dt.date(2026, 3, 10), acts(motriz=2, sensorial=2), por_dia=2)
        self.assertEqual(len(cal), 20)
        self.assertEqual({o for _, o, _ in cal}, {1, 2})
