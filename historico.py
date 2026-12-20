"""
================================================================================
ANÁLISIS DEL HISTÓRICO Y PREDICCIÓN DE OCUPACIÓN
================================================================================
Asignatura: Visión Artificial | Proyecto: Gestión de Aparcamiento Inteligente
Desarrollado por: Javier y Pako
================================================================================
Lee las lecturas de datos/historico.db (una cada 5 minutos) y calcula:

  - el PATRÓN HABITUAL de un día: mediana y banda p10-p90 de los últimos días
    parecidos (mismo día de la semana si es lectivo, días no lectivos si no);
  - la PREVISIÓN: el patrón habitual, corregido con la última lectura de hoy
    (si ahora hay más coches de lo normal, se asume que seguirá así un rato y
    la corrección se va apagando con una vida media de 1 hora);
  - las MEJORES HORAS para encontrar sitio;
  - el ERROR de la predicción, probándola contra días que ya han pasado;
  - el MAPA DE CALOR de ocupación media por día de la semana y hora.

Lo usan el panel web (panel_web.py) y el bot de Telegram (/historial, /prediccion).
================================================================================
"""

import re
import json
import warnings
from datetime import date, datetime, timedelta

import numpy as np

from config import NUM_PLAZAS, SIM_INTERVALO_MIN, AVISO_CASI_LLENO
from simulador import es_lectivo, LECTURAS_POR_DIA

DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

SEMANAS_PATRON = 6            # Cuántos días parecidos se usan para el patrón habitual
SUAVIZADO_MIN = 30            # Ventana de la media móvil del patrón (quita el ruido de pocos días)
VIDA_MEDIA_CORRECCION = 60    # Minutos que tarda en reducirse a la mitad la corrección
HORA_APERTURA, HORA_CIERRE = 7, 22   # Franja en la que tiene sentido buscar sitio
SITIO_MINIMO = AVISO_CASI_LLENO + 1  # Plazas libres para decir que "hay sitio"


# ── LECTURA DEL HISTÓRICO ────────────────────────────────────────────────────

def indice(momento: datetime) -> int:
    """Posición de la lectura dentro del día (0 = 00:00, 1 = 00:05, ...)."""
    return (momento.hour * 60 + momento.minute) // SIM_INTERVALO_MIN


def hora_de(i: int) -> str:
    minutos = i * SIM_INTERVALO_MIN
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def cargar_dias(con, desde: date, hasta: date, origen="simulado") -> dict:
    """{fecha: array de LECTURAS_POR_DIA plazas ocupadas} (NaN donde no hay lectura)."""
    filas = con.execute(
        "SELECT timestamp, ocupadas FROM lecturas "
        "WHERE origen = ? AND timestamp >= ? AND timestamp < ?",
        (origen, desde.isoformat(), (hasta + timedelta(days=1)).isoformat()),
    ).fetchall()
    dias = {}
    for ts, ocupadas in filas:
        m = datetime.fromisoformat(ts)
        serie = dias.setdefault(m.date(), np.full(LECTURAS_POR_DIA, np.nan))
        serie[indice(m)] = ocupadas
    return dias


def ultima_lectura(con, origen="simulado"):
    """La lectura más reciente como dict, o None si la base está vacía."""
    fila = con.execute(
        "SELECT timestamp, total_plazas, libres, ocupadas, mal_aparcados, zonas "
        "FROM lecturas WHERE origen = ? AND timestamp <= ? ORDER BY timestamp DESC LIMIT 1",
        (origen, datetime.now().isoformat(timespec="seconds")),
    ).fetchone()
    if not fila:
        return None
    claves = ["timestamp", "total_plazas", "libres", "ocupadas", "mal_aparcados", "zonas"]
    lectura = dict(zip(claves, fila))
    lectura["zonas"] = json.loads(lectura["zonas"])
    return lectura


# ── PATRÓN HABITUAL Y PREVISIÓN ──────────────────────────────────────────────

def dias_parecidos(dia: date, disponibles) -> list:
    """Días ANTERIORES a `dia` que se comportan igual: mismo día de la semana si es
    lectivo (los lunes con los lunes) o cualquier día no lectivo si no lo es."""
    previos = sorted(d for d in disponibles if d < dia)
    if es_lectivo(dia):
        parecidos = [d for d in previos if es_lectivo(d) and d.weekday() == dia.weekday()]
        if len(parecidos) < 2:                      # poco histórico: cualquier día lectivo
            parecidos = [d for d in previos if es_lectivo(d)]
    else:
        parecidos = [d for d in previos if not es_lectivo(d)]
    return parecidos[-SEMANAS_PATRON:]


def suavizar(serie, minutos=SUAVIZADO_MIN):
    """Media móvil centrada que ignora los huecos (NaN)."""
    ancho = max(1, minutos // SIM_INTERVALO_MIN) | 1          # impar
    nucleo = np.ones(ancho)
    validos = ~np.isnan(serie)
    relleno = ancho // 2
    valores = np.pad(np.where(validos, serie, 0.0), relleno, mode="edge")
    pesos = np.pad(validos.astype(float), relleno, mode="edge")
    suma = np.convolve(valores, nucleo, mode="valid")
    n = np.convolve(pesos, nucleo, mode="valid")
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n > 0, suma / n, np.nan)


def patron_habitual(dias: dict, dia: date):
    """Mediana y banda p10-p90 por cada franja de 5 minutos. None si no hay histórico."""
    parecidos = dias_parecidos(dia, dias.keys())
    if not parecidos:
        return None
    matriz = np.vstack([dias[d] for d in parecidos])
    if np.all(np.isnan(matriz)):
        return None
    with warnings.catch_warnings():                 # franjas sin ningún dato → NaN, sin avisos
        warnings.simplefilter("ignore", RuntimeWarning)
        return {
            "mediana": suavizar(np.nanmedian(matriz, axis=0)),
            "p10":     suavizar(np.nanpercentile(matriz, 10, axis=0)),
            "p90":     suavizar(np.nanpercentile(matriz, 90, axis=0)),
            "dias":    parecidos,
        }


def prevision(dias: dict, dia: date, ahora: datetime = None, total=NUM_PLAZAS):
    """Previsión de plazas ocupadas para todo `dia`.

    Si `dia` es hoy y hay lecturas, el patrón se corrige con la diferencia entre
    lo que hay ahora y lo habitual a esta hora; la corrección se va apagando."""
    patron = patron_habitual(dias, dia)
    if patron is None:
        return None
    pred = {k: patron[k].copy() for k in ("mediana", "p10", "p90")}
    ahora = ahora or datetime.now()
    hoy = dias.get(dia)
    if dia == ahora.date() and hoy is not None:
        i = indice(ahora)
        validos = np.flatnonzero(~np.isnan(hoy[:i + 1]))
        if len(validos) and not np.isnan(patron["mediana"][validos[-1]]):
            j = validos[-1]
            desvio = hoy[j] - patron["mediana"][j]
            pasos = np.arange(LECTURAS_POR_DIA) - j
            peso = np.where(pasos >= 0, 0.5 ** (pasos * SIM_INTERVALO_MIN / VIDA_MEDIA_CORRECCION), 0)
            for k in pred:
                pred[k] = pred[k] + desvio * peso
    for k in pred:
        pred[k] = np.clip(pred[k], 0, total)
    pred["dias"] = patron["dias"]
    return pred


def prevision_en(dias: dict, momento: datetime, ahora: datetime = None, total=NUM_PLAZAS):
    """Previsión para un momento concreto: {'ocupadas', 'libres', 'min_libres', 'max_libres'}."""
    pred = prevision(dias, momento.date(), ahora, total)
    if pred is None:
        return None
    i = indice(momento)
    ocupadas = int(round(pred["mediana"][i]))
    return {
        "momento":    momento.replace(second=0, microsecond=0),
        "ocupadas":   ocupadas,
        "libres":     total - ocupadas,
        "min_libres": total - int(round(pred["p90"][i])),   # día malo
        "max_libres": total - int(round(pred["p10"][i])),   # día bueno
    }


def mejores_horas(ocupadas_previstas, total=NUM_PLAZAS, minimo=SITIO_MINIMO,
                  desde=HORA_APERTURA, hasta=HORA_CIERRE) -> list:
    """Franjas [(inicio, fin), ...] entre `desde` y `hasta` en las que se esperan
    al menos `minimo` plazas libres. Solo franjas de 15 minutos o más."""
    ini, fin = desde * 60 // SIM_INTERVALO_MIN, hasta * 60 // SIM_INTERVALO_MIN
    hay_sitio = [(total - o) >= minimo for o in np.nan_to_num(ocupadas_previstas, nan=total)[ini:fin]]
    franjas, comienzo = [], None
    for k, ok in enumerate(hay_sitio + [False]):
        if ok and comienzo is None:
            comienzo = k
        elif not ok and comienzo is not None:
            if k - comienzo >= 15 // SIM_INTERVALO_MIN:
                franjas.append((hora_de(ini + comienzo), hora_de(ini + k)))
            comienzo = None
    return franjas


def texto_franjas(franjas) -> str:
    if not franjas:
        return "ninguna franja con sitio asegurado"
    return ", ".join(f"{a}–{b}" for a, b in franjas)


# ── EVALUACIÓN DE LA PREDICCIÓN ──────────────────────────────────────────────

def evaluar(dias: dict, ultimos=10) -> dict:
    """Prueba la predicción en los últimos días lectivos completos: para cada uno se
    predice con los días ANTERIORES y se compara con lo que pasó (07:00-22:00).
    Devuelve el error medio en plazas y el % de franjas con error de 2 plazas o menos."""
    ini, fin = HORA_APERTURA * 60 // SIM_INTERVALO_MIN, HORA_CIERRE * 60 // SIM_INTERVALO_MIN
    completos = [d for d in sorted(dias) if es_lectivo(d) and not np.isnan(dias[d][ini:fin]).any()]
    errores = []
    probados = []
    for d in completos[-ultimos:]:
        patron = patron_habitual(dias, d)
        if patron is None:
            continue
        # Se compara la predicción redondeada, que es la que ve el usuario (plazas enteras)
        errores.append(np.abs(np.round(patron["mediana"][ini:fin]) - dias[d][ini:fin]))
        probados.append(d)
    if not errores:
        return {"dias": 0, "error_medio": None, "acierto_2": None}
    todos = np.concatenate(errores)
    return {
        "dias":        len(probados),
        "error_medio": round(float(np.mean(todos)), 2),
        "acierto_2":   round(float(np.mean(todos <= 2) * 100), 1),
    }


# ── MAPA DE CALOR ────────────────────────────────────────────────────────────

def mapa_calor(dias: dict, total=NUM_PLAZAS) -> list:
    """Matriz 7×24 con el % medio de ocupación por día de la semana y hora (None si no hay datos)."""
    suma = np.zeros((7, 24))
    cuenta = np.zeros((7, 24))
    por_hora = 60 // SIM_INTERVALO_MIN
    for d, serie in dias.items():
        horas = serie.reshape(24, por_hora)
        validos = ~np.isnan(horas)
        suma[d.weekday()] += np.where(validos, horas, 0).sum(axis=1)
        cuenta[d.weekday()] += validos.sum(axis=1)
    return [
        [round(float(suma[w, h] / cuenta[w, h] / total * 100), 1) if cuenta[w, h] else None
         for h in range(24)]
        for w in range(7)
    ]


# ── RESUMEN DE HOY (lo usan el bot y el panel) ───────────────────────────────

def datos_hoy(con, ahora: datetime = None, total=NUM_PLAZAS, origen="simulado") -> dict:
    """Todo lo necesario para contar cómo va el día: lectura actual, lo habitual a
    esta hora, previsión para dentro de una hora y franjas con sitio que quedan."""
    ahora = ahora or datetime.now()
    hoy = ahora.date()
    dias = cargar_dias(con, hoy - timedelta(days=7 * (SEMANAS_PATRON + 2)), hoy, origen)
    habitual = patron_habitual(dias, hoy)
    pred = prevision(dias, hoy, ahora, total)
    i = indice(ahora)

    franjas = []
    if pred is not None:
        hora_actual = hora_de(i)
        for a, b in mejores_horas(pred["mediana"], total):
            if b > hora_actual:                       # solo las que aún no han pasado
                franjas.append((max(a, hora_actual), b))

    # Mañana: se predice con los días anteriores a mañana (incluido hoy)
    manana = hoy + timedelta(days=1)
    pred_manana = prevision(dias, manana, ahora, total)
    franjas_manana = mejores_horas(pred_manana["mediana"], total) if pred_manana is not None else []

    en_una_hora = ahora + timedelta(hours=1)
    return {
        "ahora":          ahora,
        "dias":           dias,
        "real":           dias.get(hoy),
        "habitual":       habitual,
        "prevision":      pred,
        "lectura":        ultima_lectura(con, origen),
        "libres_habitual": None if habitual is None or np.isnan(habitual["mediana"][i])
                           else total - int(round(habitual["mediana"][i])),
        "prevision_1h":   prevision_en(dias, en_una_hora, ahora, total),
        "franjas_resto":  franjas,
        "franjas_manana": franjas_manana,
        "evaluacion":     evaluar(dias),
    }


# ── CONSULTAS DEL BOT ────────────────────────────────────────────────────────

def leer_hora_pedida(args, ahora: datetime) -> datetime:
    """Interpreta '/prediccion', '/prediccion 9', '/prediccion 9:30' o '/prediccion mañana 9:00'.
    Sin hora: dentro de una hora. Si la hora ya ha pasado hoy, se entiende que es mañana."""
    texto = " ".join(args).lower()
    manana = "mañana" in texto or "manana" in texto
    hora = re.search(r"\b(\d{1,2})(?:[:.h](\d{2}))?\b", texto)
    if not hora:
        momento = ahora + timedelta(hours=1)
        return momento + timedelta(days=1) if manana else momento
    h, m = int(hora.group(1)), int(hora.group(2) or 0)
    if h > 23 or m > 59:
        raise ValueError("Hora no válida. Ejemplo: /prediccion 9:30")
    momento = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
    if manana:
        momento += timedelta(days=1)
    elif momento < ahora:
        momento += timedelta(days=1)
    return momento
