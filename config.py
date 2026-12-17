"""
================================================================================
MÓDULO DE CONFIGURACIÓN CENTRALIZADA (SISTEMA GLOBAL)
================================================================================
Este archivo centraliza todas las constantes, rutas de persistencia y 
parámetros analíticos del sistema con los valores calibrados por el equipo.
================================================================================
"""

from pathlib import Path

# ── CONFIGURACIÓN DE ARCHIVOS Y RUTAS DE CONTROL ORIGINALES ──────────────────
SPOTS_JSON        = Path("imgs/spots.json")     # Fichero de coordenadas geométricas ROIs
OUTPUT_DIR        = Path("imgs/capturas")       # Almacén de logs visuales
ESTADO_ACTUAL     = Path("imgs/estado_actual.json") # Estado numérico para el bot
NUM_PLAZAS        = 22                          # Capacidad nominal del parking del centro

# ── PARÁMETROS ANALÍTICOS DE INTELIGENCIA ARTIFICIAL ORIGINALES ──────────────
CONF_UMBRAL       = 0.15                        # Confianza mínima YOLO adaptada al entorno
SOLAPAMIENTO_MIN  = 0.10                        # Fracción mínima del bbox dentro del ROI (0.0-1.0)
MODELO_YOLO       = "yolo11x.pt"                # Modelo base 11x

# Clases COCO que cuentan como vehículo: 2 coche, 3 moto, 5 autobús, 7 camión.
# Cualquier otra detección (personas, bicis, mochilas...) se descarta.
CLASES_VEHICULO   = [2, 3, 5, 7]

# ── ZONAS PROHIBIDAS (MAL APARCADOS) ─────────────────────────────────────────
PROHIBIDAS_JSON        = Path("imgs/prohibidas.json")  # Polígonos de calles, pasos, salidas...
SOLAPAMIENTO_PROHIBIDA = 0.40   # Fracción mínima del bbox dentro de la zona para marcarlo
                                # como mal aparcado (más estricto que en plazas para no
                                # confundir coches bien aparcados que asoman un poco)

# ── CONTADOR DE ENTRADAS Y SALIDAS (contador_entradas.py) ────────────────────
LINEA_JSON        = Path("imgs/linea_entrada.json")   # Línea virtual de la entrada
MOVIMIENTOS_CSV   = OUTPUT_DIR / "movimientos.csv"    # Registro de cada entrada/salida
TRACKER           = "bytetrack.yaml"                  # Algoritmo de seguimiento de ultralytics
MARGEN_LINEA      = 15                                # Píxeles de zona muerta a cada lado de la
                                                      # línea para no contar temblores del bbox

# ── AVISOS DEL BOT DE TELEGRAM (/avisame) ────────────────────────────────────
SUSCRIPTORES_JSON = Path("suscriptores.json")   # Chats suscritos (no se sube al repo)
AVISO_INTERVALO   = 30                          # Segundos entre comprobaciones automáticas
AVISO_CASI_LLENO  = 5                           # Con estas plazas libres o menos: "casi lleno"

# ── PALETA CROMÁTICA GLOBAL BGR (OpenCV) ORIGINAL ────────────────────────────
COL_LIBRE         = (0, 220, 80)                # Verde  — zona con plazas libres
COL_PARCIAL       = (0, 165, 255)               # Naranja — zona parcialmente ocupada
COL_OCUPADA       = (0, 0, 220)                 # Rojo   — zona completa
COL_YOLO          = (30, 200, 255)              # Amarillo claro para cajas YOLO
COL_PROHIBIDA     = (200, 0, 255)               # Magenta — zonas prohibidas y mal aparcados

# Umbral de ocupación a partir del cual la zona pasa a naranja (0.0-1.0)
UMBRAL_PARCIAL    = 0.50