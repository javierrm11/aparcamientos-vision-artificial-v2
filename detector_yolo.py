"""
================================================================================
MÓDULO CORE: MOTOR DE INFERENCIA SENSORIAL Y GEOMETRÍA COMPUTACIONAL
================================================================================
Asignatura: Visión Artificial | Proyecto: Gestión de Aparcamiento Inteligente
Desarrollado por: Javier y Pako
================================================================================
"""

import cv2
import json
import numpy as np
import argparse
from pathlib import Path
from datetime import datetime

# REFACTORIZACIÓN INTEGRAL: Importación estricta de vuestros parámetros validados
from config import (
    SPOTS_JSON, OUTPUT_DIR, ESTADO_ACTUAL, NUM_PLAZAS, CONF_UMBRAL,
    SOLAPAMIENTO_MIN, MODELO_YOLO, COL_LIBRE, COL_PARCIAL, COL_OCUPADA,
    COL_YOLO, UMBRAL_PARCIAL, CLASES_VEHICULO,
    PROHIBIDAS_JSON, SOLAPAMIENTO_PROHIBIDA, COL_PROHIBIDA,
)


def cargar_spots(path: Path) -> list:
    """Deserializa de forma segura el archivo de configuración de plazas."""
    if not path.exists():
        print(f"⚠ Alerta: Archivo de plazas no encontrado en '{path}'")
        return []
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def cargar_prohibidas(path: Path) -> list:
    """Zonas prohibidas: son opcionales, así que si no hay fichero se devuelve lista vacía."""
    if not path.exists():
        return []
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def bbox_en_zona(x1, y1, x2, y2, puntos, umbral=SOLAPAMIENTO_MIN) -> bool:
    """
    GEOMETRÍA COMPUTACIONAL (IoU LOCAL):
    Calcula la fracción del Bounding Box de la IA contenida dentro de la ROI de la plaza.
    Aplica una operación matricial binaria de conteo de densidades distintas de cero.
    """
    w, h = x2 - x1, y2 - y1
    if w <= 0 or h <= 0:
        return False
    
    # Translación lineal al espacio de coordenadas local de la caja delimitadora
    pts_local = np.array([[p[0] - x1, p[1] - y1] for p in puntos], dtype=np.int32)
    mask = np.zeros((h, w), dtype=np.uint8)
    
    # Rellenamos la ROI local en la máscara de bits
    cv2.fillPoly(mask, [pts_local], 255)
    
    # Evaluación matemática de coincidencia contra el umbral (por defecto SOLAPAMIENTO_MIN)
    return np.count_nonzero(mask) / (w * h) >= umbral


def detectar(model, frame, conf) -> list:
    """Ejecuta la inferencia sobre el tensor de imagen y extrae las bounding boxes.
    Solo se quedan las clases de CLASES_VEHICULO (coches, motos, autobuses, camiones)."""
    results = model(frame, conf=conf, classes=CLASES_VEHICULO, verbose=False)[0]
    boxes = []
    for box in results.boxes:
        x1, y1, x2, y2 = map(int, box.xyxy[0])
        boxes.append((x1, y1, x2, y2))
    return boxes


def calcular_resultados(spots, boxes) -> list:
    """Evalúa de forma espacial cuántas entidades YOLO intersectan en cada ROI."""
    resultados = []
    for s in spots:
        coches = [b for b in boxes if bbox_en_zona(*b, s["points"])]
        resultados.append({
            "id":            s["id"],
            "coches_dentro": len(coches),
        })
    return resultados


def calcular_infracciones(prohibidas, boxes) -> list:
    """
    MAL APARCADOS: para cada zona prohibida (calle, paso, salida...) devuelve los
    vehículos cuyo bbox está dentro al menos en SOLAPAMIENTO_PROHIBIDA.
    Solo se incluyen las zonas que tienen algún vehículo dentro.
    """
    infracciones = []
    for z in prohibidas:
        dentro = [b for b in boxes if bbox_en_zona(*b, z["points"], umbral=SOLAPAMIENTO_PROHIBIDA)]
        if dentro:
            infracciones.append({
                "id":        z["id"],
                "nombre":    z.get("nombre", f"Zona prohibida {z['id']}"),
                "vehiculos": dentro,
            })
    return infracciones


def resumen_infracciones(infracciones) -> list:
    """Versión para JSON: nombre de la zona y número de vehículos, sin coordenadas."""
    return [{"id": i["id"], "nombre": i["nombre"], "vehiculos": len(i["vehiculos"])}
            for i in infracciones]


def capacidades_zonas(spots) -> list:
    """Capacidad por zona: usa "capacidad" del JSON si existe, si no estima por área."""
    areas = [cv2.contourArea(np.array(s.get("points", []), dtype=np.float32)) for s in spots]
    total_area = sum(areas) or 1
    return [
        s["capacidad"] if "capacidad" in s
        else max(1, round(a / total_area * NUM_PLAZAS))
        for s, a in zip(spots, areas)
    ]


def nivel_zona(coches, capacidad) -> str:
    """Clasifica la ocupación de una zona: 'libre', 'parcial' o 'llena'."""
    if coches == 0:
        return "libre"
    ratio = coches / capacidad
    if ratio >= 1.0:
        return "llena"       # rojo
    if ratio >= UMBRAL_PARCIAL:
        return "parcial"     # naranja: >50%
    return "libre"           # verde: <50%


COLORES_NIVEL = {"libre": COL_LIBRE, "parcial": COL_PARCIAL, "llena": COL_OCUPADA}


def dibujar(frame, spots, resultados, boxes, prohibidas=(), infracciones=()) -> np.ndarray:
    """Capa de visualización: Genera la superposición de colores semáforo y cajas YOLO.
    Si se pasan zonas prohibidas, las dibuja en magenta y resalta los mal aparcados."""
    overlay = frame.copy()

    total_coches = sum(r["coches_dentro"] for r in resultados)
    libres       = max(0, NUM_PLAZAS - total_coches)
    ocupadas     = NUM_PLAZAS - libres

    caps = capacidades_zonas(spots)

    def color_zona(coches, capacidad):
        return COLORES_NIVEL[nivel_zona(coches, capacidad)]

    # Relleno semitransparente — solo sobre overlay, antes del blend
    for s, r, cap in zip(spots, resultados, caps):
        pts_np = np.array(s["points"], dtype=np.int32)
        cv2.fillPoly(overlay, [pts_np], color_zona(r["coches_dentro"], cap))

    # Blend de transparencia
    cv2.addWeighted(overlay, 0.25, frame, 0.75, 0, frame)

    # Zonas prohibidas: relleno magenta muy suave si están vacías, intenso si hay infracción
    con_infraccion = {i["id"] for i in infracciones}
    for z in prohibidas:
        pts_np = np.array(z["points"], dtype=np.int32)
        alpha  = 0.40 if z["id"] in con_infraccion else 0.10
        capa   = frame.copy()
        cv2.fillPoly(capa, [pts_np], COL_PROHIBIDA)
        cv2.addWeighted(capa, alpha, frame, 1 - alpha, 0, frame)
        cv2.polylines(frame, [pts_np], isClosed=True, color=COL_PROHIBIDA, thickness=2, lineType=cv2.LINE_AA)

        # Etiqueta centrada en la parte baja de la zona, con fondo para que se lea
        etiqueta = f"PROHIBIDO: {z.get('nombre', z['id'])}"
        (tw, th), _ = cv2.getTextSize(etiqueta, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        tx = int(pts_np[:, 0].mean() - tw / 2)
        ty = int(pts_np[:, 1].max() - 12)
        cv2.rectangle(frame, (tx - 4, ty - th - 6), (tx + tw + 4, ty + 6), COL_PROHIBIDA, -1)
        cv2.putText(frame, etiqueta, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (255, 255, 255), 1, cv2.LINE_AA)

    # Contornos y texto DESPUÉS del blend → sin efecto fantasma
    for s, r, cap in zip(spots, resultados, caps):
        color  = color_zona(r["coches_dentro"], cap)
        pts_np = np.array(s["points"], dtype=np.int32)
        cv2.polylines(frame, [pts_np], isClosed=True, color=color, thickness=2, lineType=cv2.LINE_AA)
        cx = int(pts_np[:, 0].mean())
        cy = int(pts_np[:, 1].mean())
        cv2.putText(frame, f"Z{s['id']}: {r['coches_dentro']} veh",
                    (cx - 35, cy + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)

    # Renderizado de los Bounding Boxes de YOLO (Color Naranja Corporativo)
    for x1, y1, x2, y2 in boxes:
        cv2.rectangle(frame, (x1, y1), (x2, y2), COL_YOLO, 1, lineType=cv2.LINE_AA)
        cv2.circle(frame, ((x1+x2)//2, (y1+y2)//2), 4, (0, 0, 255), -1)

    # Vehículos mal aparcados: caja gruesa magenta con etiqueta
    mal_aparcados = 0
    for inf in infracciones:
        for x1, y1, x2, y2 in inf["vehiculos"]:
            mal_aparcados += 1
            cv2.rectangle(frame, (x1, y1), (x2, y2), COL_PROHIBIDA, 3, lineType=cv2.LINE_AA)
            etiqueta = "MAL APARCADO"
            (tw, th), _ = cv2.getTextSize(etiqueta, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            y_txt = max(y1, th + 8)
            cv2.rectangle(frame, (x1, y_txt - th - 8), (x1 + tw + 8, y_txt), COL_PROHIBIDA, -1)
            cv2.putText(frame, etiqueta, (x1 + 4, y_txt - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (255, 255, 255), 1, cv2.LINE_AA)

    # Panel de control de usuario (HUD Superior)
    hud = f"Libres: {libres}/{NUM_PLAZAS} | Ocupadas: {ocupadas}/{NUM_PLAZAS}"
    if prohibidas:
        hud += f" | Mal aparcados: {mal_aparcados}"
    (tw, _), _ = cv2.getTextSize(hud, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
    cv2.rectangle(frame, (0, 0), (tw + 24, 35), (30, 30, 30), -1)
    cv2.putText(frame, hud, (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                (255, 255, 255), 1, cv2.LINE_AA)

    return frame


def dibujar_leyenda_video(frame) -> np.ndarray:
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (0, h - 30), (w, h), (30, 30, 30), -1)
    cv2.putText(frame, "[G] Guardar Captura   [Q/ESC] Salir",
                (15, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1, cv2.LINE_AA)
    return frame


def guardar_estado_actual(resultados, infracciones=()):
    """Vuelca el estado transaccional numérico en un archivo JSON plano."""
    total_coches = sum(r["coches_dentro"] for r in resultados)
    libres       = max(0, NUM_PLAZAS - total_coches)
    datos = {
        "timestamp":     datetime.now().isoformat(timespec="seconds"),
        "total_plazas":  NUM_PLAZAS,
        "libres":        libres,
        "ocupadas":      NUM_PLAZAS - libres,
        "zonas":         resultados,
        "mal_aparcados": sum(len(i["vehiculos"]) for i in infracciones),
        "infracciones":  resumen_infracciones(infracciones),
    }
    ESTADO_ACTUAL.parent.mkdir(parents=True, exist_ok=True)
    with open(ESTADO_ACTUAL, "w", encoding="utf-8") as f:
        json.dump(datos, f, indent=2, ensure_ascii=False)


def guardar_captura(resultados, fuente, frame=None, infracciones=()):
    """Almacena auditorías históricas multimedia en el disco."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    total_coches = sum(r["coches_dentro"] for r in resultados)
    libres       = max(0, NUM_PLAZAS - total_coches)
    datos = {
        "timestamp":     datetime.now().isoformat(timespec="seconds"),
        "fuente":        str(fuente),
        "total_plazas":  NUM_PLAZAS,
        "libres":        libres,
        "ocupadas":      NUM_PLAZAS - libres,
        "zonas":         resultados,
        "mal_aparcados": sum(len(i["vehiculos"]) for i in infracciones),
        "infracciones":  resumen_infracciones(infracciones),
    }

    json_path = OUTPUT_DIR / f"estado_{ts}.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(datos, f, indent=2, ensure_ascii=False)

    if frame is not None:
        img_path = OUTPUT_DIR / f"captura_{ts}.png"
        cv2.imwrite(str(img_path), frame)
        print(f"✓ Guardado: {img_path.name} y {json_path.name}")
    else:
        print(f"✓ JSON guardado: {json_path.name}")


def modo_imagen(model, path: Path, spots, conf, guardar_visual, prohibidas=()):
    print(f"▸ Modo IMAGEN: {path}")
    frame = cv2.imread(str(path))
    if frame is None:
        raise FileNotFoundError(f"No se encontró el recurso: {path}")

    boxes = detectar(model, frame, conf)
    print(f"  → {len(boxes)} vehículos detectados")

    resultados   = calcular_resultados(spots, boxes)
    infracciones = calcular_infracciones(prohibidas, boxes)
    for inf in infracciones:
        print(f"  ⚠ Mal aparcado: {len(inf['vehiculos'])} en '{inf['nombre']}'")
    frame_viz    = dibujar(frame.copy(), spots, resultados, boxes, prohibidas, infracciones)

    guardar_estado_actual(resultados, infracciones)
    guardar_captura(resultados, path, frame=frame_viz if guardar_visual else None,
                    infracciones=infracciones)

    cv2.imshow("Detector aparcamiento — Modo Estatico", frame_viz)
    cv2.waitKey(0)
    cv2.destroyAllWindows()


def modo_video(model, fuente, spots, conf, cada, prohibidas=()):
    src  = int(fuente) if str(fuente).isdigit() else str(fuente)
    tipo = "WEBCAM" if isinstance(src, int) else f"VÍDEO ({fuente})"
    print(f"▸ Modo {tipo}")

    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        raise RuntimeError(f"No se pudo inicializar la fuente: {fuente}")

    resultados   = [{"id": s["id"], "coches_dentro": 0} for s in spots]
    infracciones = []
    boxes        = []
    frame_count  = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            # Bucle continuo si es un archivo de vídeo fijo
            if isinstance(src, str):
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            break

        frame_count += 1

        # Optimización computacional: Inferencia diferida 1 de cada N fotogramas
        if frame_count % cada == 0:
            boxes        = detectar(model, frame, conf)
            resultados   = calcular_resultados(spots, boxes)
            infracciones = calcular_infracciones(prohibidas, boxes)

        frame_viz = dibujar(frame.copy(), spots, resultados, boxes, prohibidas, infracciones)
        frame_viz = dibujar_leyenda_video(frame_viz)
        cv2.imshow("Detector de Aparcamiento Inteligente", frame_viz)

        key = cv2.waitKey(1) & 0xFF
        if key in (27, ord('q'), ord('Q')):
            break
        elif key in (ord('g'), ord('G')):
            guardar_captura(resultados, fuente, frame=frame_viz, infracciones=infracciones)

    cap.release()
    cv2.destroyAllWindows()


EXTENSIONES_IMAGEN = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp"}
EXTENSIONES_VIDEO  = {".webm", ".mp4", ".avi", ".mov", ".mkv"}


def detectar_modo(fuente: str) -> str:
    sufijo = Path(fuente).suffix.lower()
    if sufijo in EXTENSIONES_IMAGEN:
        return "imagen"
    return "video"


def main():
    parser = argparse.ArgumentParser(description="Detector de aparcamiento — pipeline core")
    parser.add_argument("--fuente",  default="0", help="Recurso multimedia o ID cámara web")
    parser.add_argument("--conf",    type=float, default=CONF_UMBRAL, help="Umbral analítico")
    parser.add_argument("--cada",    type=int, default=5, help="Muestreo adaptativo de frames")
    parser.add_argument("--visual",  action="store_true", help="Salida gráfica en disco")
    parser.add_argument("--spots",   default=str(SPOTS_JSON), help="Ruta al mapa JSON")
    parser.add_argument("--prohibidas", default=str(PROHIBIDAS_JSON),
                        help="Ruta al JSON de zonas prohibidas (opcional)")
    args = parser.parse_args()

    print(f"▸ Inicializando Framework de IA: {MODELO_YOLO}...")
    from ultralytics import YOLO
    # Aquí instanciamos de verdad el modelo matemático con la clase YOLO
    model_instanciado = YOLO(MODELO_YOLO)

    spots = cargar_spots(Path(args.spots))
    print(f"  → {len(spots)} zonas cargadas en la caché estructural")
    prohibidas = cargar_prohibidas(Path(args.prohibidas))
    print(f"  → {len(prohibidas)} zonas prohibidas\n")

    modo = detectar_modo(args.fuente)

    if modo == "imagen":
        modo_imagen(model_instanciado, Path(args.fuente), spots, args.conf, args.visual, prohibidas)
    else:
        modo_video(model_instanciado, args.fuente, spots, args.conf, args.cada, prohibidas)


if __name__ == "__main__":
    main()