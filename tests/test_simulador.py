"""
Tests del simulador de histórico (sin YOLO ni cámara).
Ejecutar desde la raíz del proyecto:  python tests/test_simulador.py
"""

import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import simulador as sim

CAPACIDADES = [2, 9, 11]          # Las del parking del instituto (imgs/spots.json)
MARTES = date(2026, 3, 17)        # Día de las fotos 1.png y 3.png
LUNES = date(2026, 3, 16)         # Día de la foto 2.png


def ocupadas_en(dia, hhmm):
    h, m = map(int, hhmm.split(":"))
    return sim.lectura_en(datetime.combine(dia, datetime.min.time()).replace(hour=h, minute=m),
                          CAPACIDADES)["ocupadas"]


def test_un_dia_tiene_288_lecturas_cada_5_minutos():
    lecturas = sim.simular_dia(MARTES, CAPACIDADES)
    assert len(lecturas) == 288
    assert lecturas[0]["timestamp"] == "2026-03-17T00:00:00"
    assert lecturas[1]["timestamp"] == "2026-03-17T00:05:00"
    assert lecturas[-1]["timestamp"] == "2026-03-17T23:55:00"


def test_lecturas_coherentes():
    for dia in (MARTES, LUNES, date(2026, 3, 21)):
        for l in sim.simular_dia(dia, CAPACIDADES):
            assert 0 <= l["ocupadas"] <= 22
            assert l["libres"] + l["ocupadas"] == 22
            assert sum(z["coches_dentro"] for z in l["zonas"]) == l["ocupadas"]
            for z, cap in zip(l["zonas"], CAPACIDADES):
                assert 0 <= z["coches_dentro"] <= cap, l
            assert 0 <= l["mal_aparcados"] <= 2


def test_determinista():
    assert sim.simular_dia(MARTES, CAPACIDADES) == sim.simular_dia(MARTES, CAPACIDADES)


def test_calibrado_con_las_fotos_reales():
    # Fotos: 18 ocupadas a las 13:48, 15 a las 17:42 (martes) y 11 a las 19:00 (lunes).
    # Se admite un margen de ±3 coches por el ruido de la simulación.
    assert abs(ocupadas_en(MARTES, "13:45") - 18) <= 3
    assert abs(ocupadas_en(MARTES, "17:40") - 15) <= 3
    assert abs(ocupadas_en(LUNES, "19:00") - 11) <= 3


def test_noche_y_fin_de_semana_casi_vacios():
    assert ocupadas_en(MARTES, "03:00") <= 4
    sabado = date(2026, 3, 21)
    assert max(l["ocupadas"] for l in sim.simular_dia(sabado, CAPACIDADES)) <= 5
    assert all(l["mal_aparcados"] == 0 for l in sim.simular_dia(sabado, CAPACIDADES))


def test_calendario_escolar():
    assert sim.es_lectivo(MARTES)
    assert not sim.es_lectivo(date(2026, 3, 21))     # sábado
    assert not sim.es_lectivo(date(2026, 12, 8))     # Inmaculada
    assert not sim.es_lectivo(date(2026, 12, 28))    # Navidad
    assert not sim.es_lectivo(date(2026, 7, 15))     # verano
    assert sim.domingo_de_pascua(2026) == date(2026, 4, 5)
    assert sim.domingo_de_pascua(2027) == date(2027, 3, 28)
    assert not sim.es_lectivo(date(2026, 4, 1))      # Semana Santa


def test_reparto_respeta_capacidades():
    rng = np.random.default_rng(0)
    for ocupadas in range(0, 23):
        zonas = sim.repartir_en_zonas(ocupadas, CAPACIDADES, rng)
        assert sum(z["coches_dentro"] for z in zonas) == ocupadas
        assert all(z["coches_dentro"] <= c for z, c in zip(zonas, CAPACIDADES))


def test_rellenar_es_idempotente_y_sin_huecos():
    with tempfile.TemporaryDirectory() as carpeta:
        con = sim.conectar(Path(carpeta) / "historico.db")
        desde = datetime(2026, 3, 16, 22, 0)
        hasta = datetime(2026, 3, 17, 2, 0)
        assert sim.rellenar(con, desde, hasta, CAPACIDADES) == 49      # 4 h × 12 + 1
        sim.rellenar(con, desde, hasta, CAPACIDADES)                   # otra vez: no duplica
        n, = con.execute("SELECT COUNT(*) FROM lecturas").fetchone()
        assert n == 49
        assert sim.ultima_lectura(con) == hasta
        origenes = {o for o, in con.execute("SELECT DISTINCT origen FROM lecturas")}
        assert origenes == {"simulado"}
        con.close()


def test_redondear_a_bloques_de_5_minutos():
    assert sim.redondear(datetime(2026, 3, 17, 17, 43, 12)) == datetime(2026, 3, 17, 17, 40)
    assert sim.redondear(datetime(2026, 3, 17, 17, 45, 0)) == datetime(2026, 3, 17, 17, 45)


if __name__ == "__main__":
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    fallos = 0
    for nombre, f in tests:
        try:
            f()
            print(f"✓ {nombre}")
        except AssertionError as e:
            fallos += 1
            print(f"✗ {nombre}: {e}")
    print(f"\n{len(tests) - fallos}/{len(tests)} tests correctos")
    sys.exit(1 if fallos else 0)
