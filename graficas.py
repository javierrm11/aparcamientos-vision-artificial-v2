"""
================================================================================
GRÁFICAS DEL HISTÓRICO PARA EL BOT DE TELEGRAM (matplotlib → PNG en memoria)
================================================================================
"""

import io
from datetime import date, datetime

import numpy as np
# Se usa Figure directamente (sin pyplot): no abre ventanas y es seguro desde hilos
from matplotlib.figure import Figure

from config import NUM_PLAZAS, SIM_INTERVALO_MIN
from historico import indice, DIAS_SEMANA

# Paleta (validada para daltonismo): azul para los datos, gris para la referencia
AZUL        = "#257de0"
AZUL_BANDA  = "#cce3fd"
GRIS        = "#8a8a8a"
TINTA       = "#191919"
TINTA_SUAVE = "#666666"
REJILLA     = "#e7e7e7"
EJE         = "#c2c2c2"


def grafica_dia(dia: date, real, habitual, pred, ahora: datetime = None, total=NUM_PLAZAS) -> bytes:
    """Ocupación de `dia`: lo que ha pasado (línea azul), lo habitual (gris) y la
    previsión del resto del día (azul discontinua con banda de días buenos/malos)."""
    horas = np.arange(len(pred["mediana"])) * SIM_INTERVALO_MIN / 60
    fig = Figure(figsize=(8, 4.2), dpi=130, facecolor="white")
    ax = fig.subplots()

    # `corte`: cuántas lecturas del día ya han pasado (el resto es previsión)
    ahora = ahora or datetime.now()
    if ahora.date() == dia:
        corte = indice(ahora) + 1
    else:
        corte = 0 if ahora.date() < dia else len(horas)

    # Lo habitual en un día así (gris, de fondo)
    ax.plot(horas, habitual["mediana"], color=GRIS, lw=1.5, label="Lo habitual", zorder=2)

    # Previsión desde ahora (banda + línea discontinua)
    if corte < len(horas):
        h = horas[max(corte - 1, 0):]
        ax.fill_between(h, pred["p10"][max(corte - 1, 0):], pred["p90"][max(corte - 1, 0):],
                        color=AZUL_BANDA, lw=0, label="Margen (días buenos/malos)", zorder=1)
        ax.plot(h, pred["mediana"][max(corte - 1, 0):], color=AZUL, lw=2, ls=(0, (4, 3)),
                label="Previsión", zorder=3)

    # Lo que ha pasado hoy
    if real is not None and corte > 0:
        ax.plot(horas[:corte], real[:corte], color=AZUL, lw=2, label="Ocupación", zorder=4)
        ultimo = np.flatnonzero(~np.isnan(real[:corte]))
        if len(ultimo) and ahora.date() == dia:
            i = ultimo[-1]
            ax.plot(horas[i], real[i], "o", ms=8, color=AZUL, mec="white", mew=2, zorder=5)
            ax.annotate(f"ahora: {total - int(real[i])} libres", (horas[i], real[i]),
                        xytext=(8, 10), textcoords="offset points", color=TINTA, fontsize=9)

    ax.axhline(total, color=EJE, lw=1, ls=":", zorder=0)
    ax.text(0.2, total + 0.3, f"Capacidad ({total} plazas)", color=TINTA_SUAVE, fontsize=8, va="bottom")

    ax.set_xlim(0, 24)
    ax.set_ylim(0, total + 2.5)
    ax.set_xticks(range(0, 25, 3), [f"{h}:00" for h in range(0, 25, 3)])
    ax.set_ylabel("Plazas ocupadas", color=TINTA_SUAVE, fontsize=9)
    ax.tick_params(colors=TINTA_SUAVE, labelsize=8.5, length=0)
    ax.grid(axis="y", color=REJILLA, lw=0.8)
    ax.set_axisbelow(True)
    for lado in ("top", "right", "left"):
        ax.spines[lado].set_visible(False)
    ax.spines["bottom"].set_color(EJE)

    titulo = f"{DIAS_SEMANA[dia.weekday()]} {dia:%d/%m/%Y}"
    ax.set_title(titulo, loc="left", color=TINTA, fontsize=12, fontweight="bold", pad=22)
    ax.text(0, 1.03, "Datos simulados · una lectura cada 5 minutos", transform=ax.transAxes,
            color=TINTA_SUAVE, fontsize=8.5)
    ax.legend(loc="upper right", bbox_to_anchor=(1, 1.13), ncol=4, frameon=False,
              fontsize=8, labelcolor=TINTA_SUAVE, handlelength=1.8)

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    return buf.getvalue()
