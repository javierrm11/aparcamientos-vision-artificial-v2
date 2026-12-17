"""
Tests de la lógica de cruce de ContadorLinea (sin YOLO ni vídeo).
Ejecutar desde la raíz del proyecto:  python tests/test_contador.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from contador_entradas import ContadorLinea

# Línea horizontal de (100, 200) a (500, 200). Yendo de A a B (hacia la derecha),
# la derecha en la imagen es hacia abajo (y mayor) → "dentro" = abajo.
A, B = (100, 200), (500, 200)


def recorrer(contador, tid, ys, x=300):
    eventos = []
    for y in ys:
        eventos += contador.actualizar({tid: (x, y)})
    return eventos


def test_entrada_bajando():
    c = ContadorLinea(A, B, margen=10)
    assert recorrer(c, 1, range(100, 320, 20)) == [(1, "entrada")]
    assert (c.entradas, c.salidas) == (1, 0)


def test_salida_subiendo():
    c = ContadorLinea(A, B, margen=10)
    assert recorrer(c, 1, range(320, 100, -20)) == [(1, "salida")]
    assert (c.entradas, c.salidas) == (0, 1)


def test_invertir_cambia_el_sentido():
    c = ContadorLinea(A, B, invertir=True, margen=10)
    assert recorrer(c, 1, range(100, 320, 20)) == [(1, "salida")]


def test_temblor_sobre_la_linea_no_cuenta():
    c = ContadorLinea(A, B, margen=10)
    # Coche parado encima de la línea con el bbox temblando ±8 px
    assert recorrer(c, 1, [150, 195, 205, 193, 207, 198, 204] * 5) == []


def test_ida_y_vuelta():
    c = ContadorLinea(A, B, margen=10)
    eventos = recorrer(c, 1, list(range(100, 320, 20)) + list(range(320, 100, -20)))
    assert eventos == [(1, "entrada"), (1, "salida")]


def test_cruce_fuera_del_segmento_no_cuenta():
    c = ContadorLinea(A, B, margen=10)
    assert recorrer(c, 1, range(100, 320, 20), x=700) == []   # pasa a la derecha de B


def test_primera_aparicion_no_cuenta():
    c = ContadorLinea(A, B, margen=10)
    # Un coche que aparece ya dentro (p. ej. aparcado) no es una entrada
    assert recorrer(c, 1, [300, 305, 310]) == []


def test_varios_vehiculos_a_la_vez():
    c = ContadorLinea(A, B, margen=10)
    eventos = []
    for paso in range(12):
        eventos += c.actualizar({
            1: (200, 100 + paso * 20),   # baja → entrada
            2: (400, 320 - paso * 20),   # sube → salida
        })
    assert sorted(eventos) == [(1, "entrada"), (2, "salida")]


def test_olvida_vehiculos_que_desaparecen():
    c = ContadorLinea(A, B, margen=10, olvido=3)
    c.actualizar({1: (300, 100)})
    for _ in range(5):
        c.actualizar({})
    # Reaparece al otro lado: se trata como nuevo, no como un cruce
    assert c.actualizar({1: (300, 300)}) == []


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
