"""
================================================================================
PANEL WEB DEL APARCAMIENTO (Flask + Chart.js)
================================================================================
Asignatura: Visión Artificial | Proyecto: Gestión de Aparcamiento Inteligente
Desarrollado por: Javier y Pako
================================================================================
Muestra en el navegador:
  - las plazas libres ahora, lo habitual a esta hora y la previsión a 1 hora;
  - la gráfica de ocupación de cualquier día (real + habitual + previsión);
  - el mapa de calor de ocupación por día de la semana y hora;
  - la ocupación por zonas y la última foto analizada por YOLO en el bot.

Los números salen de datos/historico.db (DATOS SIMULADOS, ver simulador.py).

Uso:
    python panel_web.py                    # http://127.0.0.1:5000
    python panel_web.py --host 0.0.0.0     # accesible desde el móvil en la misma red
================================================================================
"""

import argparse
import math
from datetime import date, datetime, timedelta

from flask import Flask, jsonify, render_template, request, send_file, abort

import historico
import simulador
from config import NUM_PLAZAS, ULTIMA_FOTO
from pathlib import Path

FOTO_EJEMPLO = Path("imgs/ejemplo1.png")    # Si el bot aún no ha analizado ninguna foto

app = Flask(__name__)
CAPACIDADES = simulador.capacidades_parking()


def _con():
    """Conexión al histórico, rellenando antes lo que falte hasta ahora."""
    con = simulador.conectar()
    simulador.poner_al_dia(con, CAPACIDADES)
    return con


def _lista(serie, desde=0, hasta=None):
    """Array de numpy → lista JSON (NaN → null), con null fuera de [desde, hasta)."""
    if serie is None:
        return None
    hasta = len(serie) if hasta is None else hasta
    return [
        None if (i < desde or i >= hasta or math.isnan(v)) else round(float(v), 2)
        for i, v in enumerate(serie)
    ]


def _franjas(franjas):
    return [{"inicio": a, "fin": b} for a, b in franjas]


@app.get("/")
def inicio():
    return render_template("panel.html")


@app.get("/api/resumen")
def api_resumen():
    con = _con()
    try:
        d = historico.datos_hoy(con)
    finally:
        con.close()
    lectura = d["lectura"]
    if lectura:
        for zona, capacidad in zip(lectura["zonas"], CAPACIDADES):
            zona["capacidad"] = capacidad
    p = d["prevision_1h"]
    return jsonify({
        "simulado":        True,
        "ahora":           d["ahora"].isoformat(timespec="seconds"),
        "lectura":         lectura,
        "libres_habitual": d["libres_habitual"],
        "prevision_1h":    None if p is None else {**p, "momento": p["momento"].strftime("%H:%M")},
        "franjas_resto":   _franjas(d["franjas_resto"]),
        "franjas_manana":  _franjas(d["franjas_manana"]),
        "evaluacion":      d["evaluacion"],
        "casi_lleno":      historico.SITIO_MINIMO - 1,
    })


@app.get("/api/dia")
def api_dia():
    """Serie de un día: lo que ha pasado, lo habitual y la previsión (lo que falta)."""
    ahora = datetime.now()
    try:
        dia = date.fromisoformat(request.args.get("fecha", ahora.date().isoformat()))
    except ValueError:
        abort(400, "Fecha no válida (formato AAAA-MM-DD)")
    if abs((dia - ahora.date()).days) > 365:
        abort(400, "Fecha fuera de rango")

    con = _con()
    try:
        dias = historico.cargar_dias(con, dia - timedelta(days=7 * (historico.SEMANAS_PATRON + 2)),
                                     min(dia, ahora.date()))
    finally:
        con.close()

    total_lecturas = simulador.LECTURAS_POR_DIA
    if dia < ahora.date():
        corte = total_lecturas                       # día pasado: todo es real
    elif dia > ahora.date():
        corte = 0                                    # día futuro: todo es previsión
    else:
        corte = historico.indice(ahora) + 1

    habitual = historico.patron_habitual(dias, dia)
    pred = historico.prevision(dias, dia, ahora) if corte < total_lecturas else None
    inicio_pred = max(corte - 1, 0)                  # empalma con la última lectura real

    return jsonify({
        "fecha":     dia.isoformat(),
        "titulo":    f"{historico.DIAS_SEMANA[dia.weekday()]} {dia:%d/%m/%Y}",
        "lectivo":   simulador.es_lectivo(dia),
        "total":     NUM_PLAZAS,
        "horas":     [historico.hora_de(i) for i in range(total_lecturas)],
        "real":      _lista(dias.get(dia), 0, corte),
        "habitual":  _lista(habitual["mediana"]) if habitual else None,
        "prevision": None if pred is None else {
            k: _lista(pred[k], inicio_pred) for k in ("mediana", "p10", "p90")
        },
        "franjas":   _franjas(historico.mejores_horas(
            (pred or habitual)["mediana"])) if (pred or habitual) else [],
    })


@app.get("/api/mapa_calor")
def api_mapa_calor():
    semanas = max(1, min(int(request.args.get("semanas", 4)), 26))
    hoy = date.today()
    con = _con()
    try:
        dias = historico.cargar_dias(con, hoy - timedelta(weeks=semanas), hoy)
    finally:
        con.close()
    return jsonify({
        "dias":    historico.DIAS_SEMANA,
        "valores": historico.mapa_calor(dias),
        "semanas": semanas,
    })


@app.get("/foto")
def foto():
    """Última foto anotada por el bot (es real, no simulada) o una de ejemplo."""
    ruta = ULTIMA_FOTO if ULTIMA_FOTO.exists() else FOTO_EJEMPLO
    if not ruta.exists():
        abort(404)
    respuesta = send_file(ruta.resolve(), max_age=0)
    respuesta.headers["X-Foto-Fecha"] = datetime.fromtimestamp(ruta.stat().st_mtime).isoformat(timespec="seconds")
    respuesta.headers["X-Foto-Ejemplo"] = "1" if ruta == FOTO_EJEMPLO else "0"
    return respuesta


def main():
    parser = argparse.ArgumentParser(description="Panel web del aparcamiento")
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 para abrirlo desde otros dispositivos")
    parser.add_argument("--puerto", type=int, default=5000)
    args = parser.parse_args()
    print(f"▸ Panel en http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.puerto}")
    app.run(host=args.host, port=args.puerto, debug=False)


if __name__ == "__main__":
    main()
