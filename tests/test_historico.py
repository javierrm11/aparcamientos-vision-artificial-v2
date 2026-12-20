"""
Tests del análisis del histórico, la predicción, la gráfica del bot y el panel web.
Usan una base de datos temporal rellenada con el simulador (no tocan datos/historico.db).
Ejecutar desde la raíz del proyecto:  python tests/test_historico.py
"""

import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import simulador as sim
import historico as h

CAPACIDADES = [2, 9, 11]
AHORA = datetime(2026, 3, 19, 11, 22)        # jueves lectivo a media mañana
_tmp = tempfile.TemporaryDirectory()
DB = Path(_tmp.name) / "historico.db"

# Histórico de prueba: 6 semanas hasta AHORA
_con = sim.conectar(DB)
sim.rellenar(_con, AHORA - timedelta(weeks=6), sim.redondear(AHORA), CAPACIDADES)
DIAS = h.cargar_dias(_con, AHORA.date() - timedelta(weeks=7), AHORA.date())


def test_cargar_dias():
    hoy = DIAS[AHORA.date()]
    assert len(hoy) == 288
    assert not np.isnan(hoy[h.indice(AHORA)])            # la lectura de las 11:20 existe
    assert np.isnan(hoy[h.indice(AHORA) + 1])            # el futuro aún no


def test_dias_parecidos():
    parecidos = h.dias_parecidos(AHORA.date(), DIAS.keys())
    assert parecidos and all(d.weekday() == 3 and d < AHORA.date() for d in parecidos)
    sabado = date(2026, 3, 21)
    assert all(not sim.es_lectivo(d) for d in h.dias_parecidos(sabado, DIAS.keys()))


def test_prevision_coherente():
    pred = h.prevision(DIAS, AHORA.date(), AHORA)
    for k in ("mediana", "p10", "p90"):
        assert len(pred[k]) == 288
        assert np.nanmin(pred[k]) >= 0 and np.nanmax(pred[k]) <= 22
    assert np.all(pred["p10"] <= pred["p90"] + 1e-9)


def test_correccion_con_lectura_actual():
    # Si ahora hay 5 coches más de lo habitual, la previsión de dentro de 5 min sube casi 5
    # y la de dentro de 3 horas ya casi no se nota.
    dias = {d: s.copy() for d, s in DIAS.items()}
    i = h.indice(AHORA)
    habitual = h.patron_habitual(dias, AHORA.date())["mediana"]
    dias[AHORA.date()][i] = habitual[i] - 5
    pred = h.prevision(dias, AHORA.date(), AHORA)
    assert abs((pred["mediana"][i + 1] - habitual[i + 1]) - (-5 * 0.5 ** (5 / 60))) < 0.01
    assert abs(pred["mediana"][i + 36] - habitual[i + 36]) < 0.7


def test_prevision_en_y_rango():
    p = h.prevision_en(DIAS, AHORA.replace(day=20, hour=9, minute=0), AHORA)   # mañana 9:00
    assert 0 <= p["min_libres"] <= p["libres"] <= p["max_libres"] <= 22
    assert p["libres"] <= 6                      # a las 9 de un día lectivo está casi lleno


def test_mejores_horas():
    ocupadas = np.full(288, 20.0)                # lleno todo el día...
    ocupadas[h.indice(datetime(2026, 1, 1, 15, 0)):h.indice(datetime(2026, 1, 1, 16, 0))] = 10
    assert h.mejores_horas(ocupadas) == [("15:00", "16:00")]
    ocupadas[h.indice(datetime(2026, 1, 1, 18, 0))] = 10      # 5 minutos sueltos no cuentan
    assert h.mejores_horas(ocupadas) == [("15:00", "16:00")]
    assert h.texto_franjas([]) == "ninguna franja con sitio asegurado"


def test_evaluacion():
    ev = h.evaluar(DIAS)
    assert ev["dias"] > 0
    assert ev["error_medio"] < 2.5               # menos de 2,5 plazas de error medio
    assert ev["acierto_2"] > 70


def test_mapa_calor():
    mapa = h.mapa_calor(DIAS)
    assert len(mapa) == 7 and all(len(f) == 24 for f in mapa)
    jueves_10, domingo_10 = mapa[3][10], mapa[6][10]
    assert jueves_10 > 70 and domingo_10 < 20


def test_datos_hoy():
    d = h.datos_hoy(_con, AHORA)
    assert d["lectura"] is not None
    assert d["prevision_1h"]["momento"] == datetime(2026, 3, 19, 12, 22)
    assert all(b > "11:20" for _, b in d["franjas_resto"])


def test_leer_hora_pedida():
    ahora = datetime(2026, 12, 21, 10, 0)
    assert h.leer_hora_pedida([], ahora) == datetime(2026, 12, 21, 11, 0)
    assert h.leer_hora_pedida(["11:30"], ahora) == datetime(2026, 12, 21, 11, 30)
    assert h.leer_hora_pedida(["9"], ahora) == datetime(2026, 12, 22, 9, 0)        # ya pasó → mañana
    assert h.leer_hora_pedida(["mañana", "8h15"], ahora) == datetime(2026, 12, 22, 8, 15)
    try:
        h.leer_hora_pedida(["25:00"], ahora)
        assert False, "debería rechazar 25:00"
    except ValueError:
        pass


def test_grafica_png():
    from graficas import grafica_dia
    dia = AHORA.date()
    png = grafica_dia(dia, DIAS[dia], h.patron_habitual(DIAS, dia), h.prevision(DIAS, dia, AHORA), AHORA)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 10_000


def test_panel_web():
    import panel_web
    import simulador
    original = simulador.conectar
    simulador.conectar = lambda ruta=DB: original(DB)      # el panel usa la base temporal
    try:
        cliente = panel_web.app.test_client()
        assert cliente.get("/").status_code == 200
        r = cliente.get("/api/resumen").get_json()
        assert r["simulado"] is True and r["lectura"]["total_plazas"] == 22
        assert all("capacidad" in z for z in r["lectura"]["zonas"])
        d = cliente.get("/api/dia?fecha=2026-03-18").get_json()
        assert len(d["horas"]) == 288 and d["prevision"] is None and d["titulo"].startswith("Miércoles")
        assert cliente.get("/api/dia?fecha=no-es-fecha").status_code == 400
        m = cliente.get("/api/mapa_calor").get_json()
        assert len(m["valores"]) == 7
    finally:
        simulador.conectar = original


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
    _con.close()
    print(f"\n{len(tests) - fallos}/{len(tests)} tests correctos")
    sys.exit(1 if fallos else 0)
