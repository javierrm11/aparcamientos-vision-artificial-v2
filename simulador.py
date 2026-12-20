"""
================================================================================
SIMULADOR DE HISTÓRICO DEL APARCAMIENTO (DATOS SIMULADOS, NO REALES)
================================================================================
Asignatura: Visión Artificial | Proyecto: Gestión de Aparcamiento Inteligente
Desarrollado por: Javier y Pako
================================================================================
No tenemos acceso a la cámara del instituto, solo a 3 fotos reales. Para poder
construir gráficas, estadísticas y predicciones necesitamos un histórico, así
que este módulo GENERA una lectura cada 5 minutos con un perfil de ocupación
realista de un día lectivo, calibrado con lo que YOLO detecta en las 3 fotos:

    Foto 3.png  martes 17/03/2026 13:48  →  18 ocupadas de 22
    Foto 1.png  martes 17/03/2026 17:42  →  15 ocupadas de 22
    Foto 2.png  lunes  16/03/2026 19:00  →  11 ocupadas de 22

Cada lectura se guarda en SQLite con origen = 'simulado', para que nunca se
confunda con una lectura real del detector.

La simulación es determinista: la misma fecha y hora dan siempre el mismo
resultado, así que volver a rellenar un periodo no cambia los datos.

Uso:
    python simulador.py rellenar --dias 30    # genera los últimos 30 días
    python simulador.py ahora                 # guarda la lectura de este momento
    python simulador.py continuo              # una lectura cada 5 minutos (Ctrl+C para parar)
    python simulador.py resumen               # ocupación media por hora y por día
    python simulador.py exportar              # vuelca el histórico a CSV (Excel)
================================================================================
"""

import csv
import json
import time
import sqlite3
import argparse
from datetime import date, datetime, timedelta

import numpy as np

from config import (
    SPOTS_JSON, NUM_PLAZAS, HISTORICO_DB, HISTORICO_CSV, SIM_INTERVALO_MIN,
)
from detector_yolo import cargar_spots, capacidades_zonas

LECTURAS_POR_DIA = 24 * 60 // SIM_INTERVALO_MIN   # 288 con 5 minutos

# ── PERFIL DE OCUPACIÓN DE UN DÍA LECTIVO ────────────────────────────────────
# (hora, fracción de plazas ocupadas). Entre dos puntos se interpola en línea
# recta. El centro tiene turno de mañana y de tarde, por eso no se vacía al
# mediodía: a las 14:45 se van los de mañana y a las 15:30 llegan los de tarde.
PERFIL_LECTIVO = [
    ("00:00", 0.05), ("06:30", 0.05), ("07:30", 0.20), ("08:15", 0.70),
    ("09:00", 0.88), ("11:00", 0.92), ("13:00", 0.88), ("14:00", 0.82),
    ("14:45", 0.62), ("15:30", 0.72), ("17:00", 0.70), ("17:45", 0.68),
    ("19:00", 0.52), ("20:30", 0.40), ("21:30", 0.15), ("22:30", 0.06),
    ("24:00", 0.05),
]

# Fines de semana y festivos: casi vacío, algún coche suelto a media mañana.
PERFIL_NO_LECTIVO = [
    ("00:00", 0.04), ("10:00", 0.05), ("12:00", 0.10), ("14:00", 0.06),
    ("24:00", 0.04),
]

FACTOR_VIERNES_TARDE = 0.80   # El viernes por la tarde viene menos gente

# Festivos de fecha fija (día, mes) del calendario escolar de Madrid.
FESTIVOS_FIJOS = {
    (1, 1), (6, 1), (1, 5), (2, 5), (15, 5), (15, 8), (12, 10),
    (1, 11), (9, 11), (6, 12), (8, 12), (25, 12),
}


def _minutos(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _tabla(perfil):
    return [_minutos(h) for h, _ in perfil], [v for _, v in perfil]


_TABLA_LECTIVO = _tabla(PERFIL_LECTIVO)
_TABLA_NO_LECTIVO = _tabla(PERFIL_NO_LECTIVO)


def domingo_de_pascua(anio: int) -> date:
    """Algoritmo de Meeus/Jones/Butcher para el calendario gregoriano."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return date(anio, mes, dia)


def es_lectivo(dia: date) -> bool:
    """False en fines de semana, festivos y vacaciones (Navidad, Semana Santa, verano)."""
    if dia.weekday() >= 5:
        return False
    if (dia.day, dia.month) in FESTIVOS_FIJOS:
        return False
    if dia.month in (7, 8):                                   # verano
        return False
    if (dia.month == 12 and dia.day >= 23) or (dia.month == 1 and dia.day <= 7):
        return False                                          # Navidad
    pascua = domingo_de_pascua(dia.year)
    if pascua - timedelta(days=9) <= dia <= pascua + timedelta(days=1):
        return False                                          # Semana Santa
    return True


def ocupacion_esperada(momento: datetime) -> float:
    """Fracción media de plazas ocupadas para esa hora, sin ruido (0.0-1.0)."""
    minuto = momento.hour * 60 + momento.minute
    if es_lectivo(momento.date()):
        xs, ys = _TABLA_LECTIVO
        valor = float(np.interp(minuto, xs, ys))
        if momento.weekday() == 4 and momento.hour >= 14:
            valor *= FACTOR_VIERNES_TARDE
        return valor
    xs, ys = _TABLA_NO_LECTIVO
    return float(np.interp(minuto, xs, ys))


def _semilla(dia: date) -> int:
    return int(dia.strftime("%Y%m%d"))


def simular_dia(dia: date, capacidades: list) -> list:
    """Devuelve las LECTURAS_POR_DIA lecturas del día (una cada SIM_INTERVALO_MIN)."""
    rng = np.random.default_rng(_semilla(dia))
    total = sum(capacidades)

    # Días más llenos y días más vacíos (exámenes, huelgas, lluvia...).
    factor_dia = float(np.clip(rng.normal(1.0, 0.05), 0.85, 1.12))

    # Ruido suave: un coche que llega o se va no cambia el parking de golpe.
    ruido = np.zeros(LECTURAS_POR_DIA)
    for i in range(1, LECTURAS_POR_DIA):
        ruido[i] = 0.9 * ruido[i - 1] + rng.normal(0.0, 0.02)

    inicio = datetime.combine(dia, datetime.min.time())
    momentos = [inicio + timedelta(minutes=i * SIM_INTERVALO_MIN) for i in range(LECTURAS_POR_DIA)]
    base = np.array([ocupacion_esperada(m) for m in momentos])
    ocupadas = np.clip(np.rint(total * (base * factor_dia + ruido)), 0, total).astype(int)

    mal_aparcados = _episodios_mal_aparcados(rng, base, es_lectivo(dia))

    return [
        {
            "timestamp":     m.isoformat(timespec="seconds"),
            "total_plazas":  total,
            "ocupadas":      int(oc),
            "libres":        total - int(oc),
            "zonas":         repartir_en_zonas(int(oc), capacidades, rng),
            "mal_aparcados": int(mal),
        }
        for m, oc, mal in zip(momentos, ocupadas, mal_aparcados)
    ]


def _episodios_mal_aparcados(rng, base, lectivo: bool) -> np.ndarray:
    """Cuando el parking está a tope alguien deja el coche en la calle central
    un rato (10-60 min). Se simulan episodios para que no aparezca y desaparezca
    en lecturas sueltas."""
    cuenta = np.zeros(len(base), dtype=int)
    horas_punta = np.flatnonzero(base >= 0.80)
    if not lectivo or len(horas_punta) == 0:
        return cuenta
    for _ in range(rng.poisson(1.2)):
        empieza = int(rng.choice(horas_punta))
        dura = int(rng.integers(2, 13))                # de 2 a 12 lecturas
        cuenta[empieza:empieza + dura] += 1
    return np.minimum(cuenta, 2)


def repartir_en_zonas(ocupadas: int, capacidades: list, rng) -> list:
    """Reparte los coches entre zonas en proporción a su capacidad, con un poco
    de azar, sin pasarse nunca de la capacidad de ninguna zona."""
    total = sum(capacidades)
    ocupadas = max(0, min(ocupadas, total))
    pesos = np.array(capacidades, dtype=float) * rng.uniform(0.85, 1.15, len(capacidades))
    ideal = ocupadas * pesos / pesos.sum()
    coches = np.minimum(np.floor(ideal).astype(int), capacidades)
    # Los que faltan van a las zonas con más "resto" que aún tengan hueco.
    orden = np.argsort(-(ideal - np.floor(ideal)))
    while coches.sum() < ocupadas:
        for z in orden:
            if coches.sum() < ocupadas and coches[z] < capacidades[z]:
                coches[z] += 1
    return [{"id": i, "coches_dentro": int(c)} for i, c in enumerate(coches)]


def lectura_en(momento: datetime, capacidades: list) -> dict:
    """Lectura simulada del bloque de 5 minutos al que pertenece `momento`."""
    indice = (momento.hour * 60 + momento.minute) // SIM_INTERVALO_MIN
    return simular_dia(momento.date(), capacidades)[indice]


# ── BASE DE DATOS ────────────────────────────────────────────────────────────

def conectar(ruta=HISTORICO_DB) -> sqlite3.Connection:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta)
    con.execute("""
        CREATE TABLE IF NOT EXISTS lecturas (
            timestamp     TEXT    NOT NULL,
            origen        TEXT    NOT NULL,   -- 'simulado' o 'real'
            total_plazas  INTEGER NOT NULL,
            libres        INTEGER NOT NULL,
            ocupadas      INTEGER NOT NULL,
            mal_aparcados INTEGER NOT NULL,
            zonas         TEXT    NOT NULL,   -- JSON: [{"id": 0, "coches_dentro": 2}, ...]
            PRIMARY KEY (timestamp, origen)
        )
    """)
    return con


def guardar(con, lecturas, origen="simulado") -> int:
    filas = [
        (l["timestamp"], origen, l["total_plazas"], l["libres"], l["ocupadas"],
         l["mal_aparcados"], json.dumps(l["zonas"]))
        for l in lecturas
    ]
    with con:
        con.executemany("INSERT OR REPLACE INTO lecturas VALUES (?, ?, ?, ?, ?, ?, ?)", filas)
    return len(filas)


def rellenar(con, desde: datetime, hasta: datetime, capacidades: list) -> int:
    """Guarda todas las lecturas simuladas entre `desde` y `hasta` (ambas incluidas)."""
    guardadas = 0
    dia = desde.date()
    while dia <= hasta.date():
        lecturas = [l for l in simular_dia(dia, capacidades)
                    if desde <= datetime.fromisoformat(l["timestamp"]) <= hasta]
        guardadas += guardar(con, lecturas)
        dia += timedelta(days=1)
    return guardadas


def ultima_lectura(con, origen="simulado"):
    fila = con.execute("SELECT MAX(timestamp) FROM lecturas WHERE origen = ?", (origen,)).fetchone()
    return datetime.fromisoformat(fila[0]) if fila[0] else None


def poner_al_dia(con, capacidades, dias_iniciales=30, max_dias=90) -> int:
    """Rellena desde la última lectura hasta ahora (o los últimos `dias_iniciales`
    si la base está vacía). Así el panel y el bot siempre tienen datos actuales
    aunque nadie haya dejado el modo `continuo` encendido."""
    ahora = redondear(datetime.now())
    ultima = ultima_lectura(con)
    if ultima is None:
        desde = ahora - timedelta(days=dias_iniciales)
    elif ultima >= ahora:
        return 0
    else:
        desde = max(ultima + timedelta(minutes=SIM_INTERVALO_MIN), ahora - timedelta(days=max_dias))
    return rellenar(con, desde, ahora, capacidades)


def capacidades_parking() -> list:
    spots = cargar_spots(SPOTS_JSON)
    return capacidades_zonas(spots) if spots else [NUM_PLAZAS]


def redondear(momento: datetime) -> datetime:
    """Baja al inicio del bloque de 5 minutos (17:43:12 → 17:40:00)."""
    return momento.replace(minute=momento.minute - momento.minute % SIM_INTERVALO_MIN,
                           second=0, microsecond=0)


# ── COMANDOS ─────────────────────────────────────────────────────────────────

def linea(l: dict) -> str:
    zonas = " ".join(f"Z{z['id']}:{z['coches_dentro']}" for z in l["zonas"])
    mal = f"  ⚠ {l['mal_aparcados']} mal aparcado(s)" if l["mal_aparcados"] else ""
    return f"{l['timestamp'].replace('T', ' ')}  libres {l['libres']:>2}/{l['total_plazas']}  [{zonas}]{mal}"


def cmd_rellenar(con, capacidades, dias: int):
    hasta = redondear(datetime.now())
    desde = redondear(hasta - timedelta(days=dias))
    n = rellenar(con, desde, hasta, capacidades)
    print(f"✅ {n} lecturas simuladas guardadas ({desde:%d/%m/%Y} → {hasta:%d/%m/%Y %H:%M}) en {HISTORICO_DB}")


def cmd_ahora(con, capacidades):
    lectura = lectura_en(redondear(datetime.now()), capacidades)
    guardar(con, [lectura])
    print(linea(lectura))


def cmd_continuo(con, capacidades):
    print(f"Simulando una lectura cada {SIM_INTERVALO_MIN} minutos (Ctrl+C para parar)...")
    try:
        while True:
            ahora = redondear(datetime.now())
            # Si el programa estuvo parado, se rellenan también los huecos.
            n = poner_al_dia(con, capacidades)
            if n > 1:
                print(f"↺ Rellenadas {n - 1} lecturas que faltaban")
            print(linea(lectura_en(ahora, capacidades)))
            siguiente = ahora + timedelta(minutes=SIM_INTERVALO_MIN)
            time.sleep(max(1.0, (siguiente - datetime.now()).total_seconds()))
    except KeyboardInterrupt:
        print("\nSimulación detenida.")


def cmd_resumen(con):
    filas = con.execute("SELECT timestamp, ocupadas, total_plazas, mal_aparcados "
                        "FROM lecturas WHERE origen = 'simulado'").fetchall()
    if not filas:
        print("No hay datos. Ejecuta primero: python simulador.py rellenar --dias 30")
        return
    total = filas[0][2]
    por_hora = {h: [] for h in range(24)}
    por_dia = {d: [] for d in range(7)}
    for ts, oc, _, _ in filas:
        m = datetime.fromisoformat(ts)
        por_dia[m.weekday()].append(oc)
        if es_lectivo(m.date()):
            por_hora[m.hour].append(oc)

    print(f"Lecturas simuladas: {len(filas)}  ({filas[0][0][:10]} → {filas[-1][0][:10]})")
    print(f"Lecturas con vehículos mal aparcados: {sum(1 for f in filas if f[3])}\n")
    print("Ocupación media en días lectivos, por hora:")
    for h, valores in por_hora.items():
        if valores:
            media = sum(valores) / len(valores)
            print(f"  {h:02d}:00  {'█' * round(media):<{total}}  {media:4.1f}/{total}")
    print("\nOcupación media por día de la semana (todo el día):")
    nombres = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    for d, valores in por_dia.items():
        if valores:
            print(f"  {nombres[d]:<10} {sum(valores) / len(valores):4.1f}/{total}")


def cmd_exportar(con):
    filas = con.execute("SELECT * FROM lecturas ORDER BY timestamp").fetchall()
    HISTORICO_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(HISTORICO_CSV, "w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig: Excel lo abre bien
        escritor = csv.writer(f, delimiter=";")
        escritor.writerow(["timestamp", "origen", "total_plazas", "libres", "ocupadas",
                           "mal_aparcados", "zonas"])
        escritor.writerows(filas)
    print(f"✅ {len(filas)} lecturas exportadas a {HISTORICO_CSV}")


def main():
    parser = argparse.ArgumentParser(description="Simulador de histórico del aparcamiento (datos simulados)")
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("rellenar", help="Genera el histórico de los últimos días")
    p.add_argument("--dias", type=int, default=30)
    sub.add_parser("ahora", help="Guarda la lectura de este momento")
    sub.add_parser("continuo", help=f"Una lectura cada {SIM_INTERVALO_MIN} minutos")
    sub.add_parser("resumen", help="Estadísticas del histórico")
    sub.add_parser("exportar", help="Exporta el histórico a CSV")
    args = parser.parse_args()

    capacidades = capacidades_parking()
    con = conectar()
    try:
        if args.comando == "rellenar":
            cmd_rellenar(con, capacidades, args.dias)
        elif args.comando == "ahora":
            cmd_ahora(con, capacidades)
        elif args.comando == "continuo":
            cmd_continuo(con, capacidades)
        elif args.comando == "resumen":
            cmd_resumen(con)
        elif args.comando == "exportar":
            cmd_exportar(con)
    finally:
        con.close()


if __name__ == "__main__":
    main()
