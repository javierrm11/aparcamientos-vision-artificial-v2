"""
================================================================================
MÓDULO DE AFORO DINÁMICO: CONTADOR DE ENTRADAS Y SALIDAS
================================================================================
Asignatura: Visión Artificial | Proyecto: Gestión de Aparcamiento Inteligente
Desarrollado por: Javier y Pako

PROPÓSITO TÉCNICO:
El detector principal cuenta coches en una foto fija. Este módulo añade la
dimensión temporal: sigue a cada vehículo entre fotogramas (tracking con
ByteTrack, integrado en ultralytics) y cuenta cuántos cruzan una línea virtual
dibujada en la entrada del aparcamiento, distinguiendo el sentido del cruce.

    Entrada = el vehículo pasa del lado "fuera" al lado "dentro" de la línea.
    Salida  = el vehículo pasa del lado "dentro" al lado "fuera".

Uso:
    python contador_entradas.py --marcar                  # Dibujar la línea
    python contador_entradas.py --fuente imgs/video.webm  # Contar en un vídeo
    python contador_entradas.py --fuente 0                # Contar en la webcam
================================================================================
"""

import argparse
import csv
import json
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from config import (
    CONF_UMBRAL, MODELO_YOLO, CLASES_VEHICULO,
    LINEA_JSON, MOVIMIENTOS_CSV, TRACKER, MARGEN_LINEA,
)

COL_LINEA   = (255, 200, 0)    # Azul claro (BGR) — línea virtual
COL_ENTRADA = (0, 220, 80)     # Verde — entradas
COL_SALIDA  = (0, 0, 220)      # Rojo — salidas
COL_TRACK   = (30, 200, 255)   # Amarillo — cajas y estelas de los vehículos


# ── LÓGICA DE CRUCE (independiente de YOLO, testeable por separado) ──────────

class ContadorLinea:
    """
    Cuenta cruces de una línea A→B por parte de objetos con identificador estable.

    - "Dentro" es el lado que queda a la DERECHA al ir de A a B (en la imagen).
      Con invertir=True se usa el lado contrario.
    - Hay una zona muerta de `margen` píxeles a cada lado de la línea: mientras el
      punto esté dentro de ella no cambia de lado, así los temblores del bbox de un
      coche parado sobre la línea no generan cruces falsos.
    - Solo cuenta si el cruce ocurre a la altura del segmento A–B (no de la recta
      infinita), para no contar coches que pasan por otra parte de la imagen.
    """

    def __init__(self, a, b, invertir=False, margen=MARGEN_LINEA, olvido=30):
        self.a = np.array(a, dtype=float)
        self.b = np.array(b, dtype=float)
        self.invertir = invertir
        self.margen = margen
        self.olvido = olvido          # Fotogramas sin ver un vehículo antes de olvidarlo
        self.entradas = 0
        self.salidas = 0
        self._lado = {}               # track_id -> último lado claro (+1 dentro / -1 fuera)
        self._visto = {}              # track_id -> último fotograma en que apareció
        self._frame = 0

    def distancia(self, p) -> float:
        """Distancia con signo del punto a la recta AB (positiva = lado 'dentro')."""
        ab = self.b - self.a
        ap = np.array(p, dtype=float) - self.a
        d = (ab[0] * ap[1] - ab[1] * ap[0]) / (np.linalg.norm(ab) or 1.0)
        return -d if self.invertir else d

    def a_la_altura_del_segmento(self, p) -> bool:
        """True si la proyección del punto sobre AB cae entre A y B."""
        ab = self.b - self.a
        t = np.dot(np.array(p, dtype=float) - self.a, ab) / (np.dot(ab, ab) or 1.0)
        return 0.0 <= t <= 1.0

    def actualizar(self, puntos: dict) -> list:
        """
        puntos: {track_id: (x, y)} del fotograma actual.
        Devuelve la lista de eventos nuevos: [(track_id, "entrada" | "salida"), ...]
        """
        self._frame += 1
        eventos = []

        for tid, p in puntos.items():
            self._visto[tid] = self._frame
            d = self.distancia(p)
            if abs(d) < self.margen:
                continue                      # Zona muerta: se mantiene el lado anterior

            lado = 1 if d > 0 else -1
            previo = self._lado.get(tid)
            self._lado[tid] = lado

            if previo is None or previo == lado or not self.a_la_altura_del_segmento(p):
                continue

            if lado == 1:
                self.entradas += 1
                eventos.append((tid, "entrada"))
            else:
                self.salidas += 1
                eventos.append((tid, "salida"))

        # Olvidar vehículos que llevan tiempo sin aparecer (evita crecer sin límite)
        for tid in [t for t, f in self._visto.items() if self._frame - f > self.olvido]:
            self._visto.pop(tid)
            self._lado.pop(tid, None)

        return eventos


# ── PERSISTENCIA DE LA LÍNEA Y DE LOS MOVIMIENTOS ────────────────────────────

def cargar_linea(path: Path):
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as f:
        datos = json.load(f)
    return datos["a"], datos["b"], datos.get("invertir", False)


def guardar_linea(path: Path, a, b, invertir):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"a": list(a), "b": list(b), "invertir": invertir}, f, indent=2)


def registrar_movimiento(fuente, frame_n, tid, evento):
    """Añade una fila al CSV de movimientos (se crea con cabecera la primera vez)."""
    MOVIMIENTOS_CSV.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not MOVIMIENTOS_CSV.exists()
    with open(MOVIMIENTOS_CSV, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(["timestamp", "fuente", "fotograma", "track_id", "evento"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), fuente, frame_n, tid, evento])


# ── VISUALIZACIÓN ────────────────────────────────────────────────────────────

def dibujar_linea(frame, contador: ContadorLinea):
    a = tuple(int(v) for v in contador.a)
    b = tuple(int(v) for v in contador.b)
    cv2.line(frame, a, b, COL_LINEA, 3, cv2.LINE_AA)

    # Flecha perpendicular desde el centro de la línea hacia el lado "dentro"
    centro = (contador.a + contador.b) / 2
    ab = contador.b - contador.a
    normal = np.array([-ab[1], ab[0]]) / (np.linalg.norm(ab) or 1.0)   # derecha de A→B
    if contador.invertir:
        normal = -normal
    punta = centro + normal * 45
    cv2.arrowedLine(frame, tuple(int(v) for v in centro), tuple(int(v) for v in punta),
                    COL_ENTRADA, 3, cv2.LINE_AA, tipLength=0.35)
    cv2.putText(frame, "ENTRADA", (int(punta[0]) + 8, int(punta[1]) + 5),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, COL_ENTRADA, 2, cv2.LINE_AA)


def dibujar_hud(frame, contador: ContadorLinea):
    texto = (f"Entradas: {contador.entradas} | Salidas: {contador.salidas} | "
             f"Balance: {contador.entradas - contador.salidas:+d}")
    (tw, _), _ = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 1)
    cv2.rectangle(frame, (0, 0), (tw + 24, 36), (30, 30, 30), -1)
    cv2.putText(frame, texto, (12, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                (255, 255, 255), 1, cv2.LINE_AA)


# ── HERRAMIENTA PARA MARCAR LA LÍNEA ─────────────────────────────────────────

def marcar_linea(fuente, path: Path):
    """Muestra el primer fotograma: 2 clics definen A y B, I invierte, S guarda, Q sale."""
    src = int(fuente) if str(fuente).isdigit() else str(fuente)
    cap = cv2.VideoCapture(src)
    ok, base = cap.read()
    cap.release()
    if not ok:
        raise RuntimeError(f"No se pudo leer un fotograma de {fuente}")

    previa = cargar_linea(path)
    puntos = [list(previa[0]), list(previa[1])] if previa else []
    invertir = previa[2] if previa else False

    def on_mouse(event, x, y, flags, param):
        nonlocal puntos
        if event == cv2.EVENT_LBUTTONDOWN:
            puntos = [[x, y]] if len(puntos) >= 2 else puntos + [[x, y]]

    win = "Marcar linea de entrada"
    cv2.namedWindow(win)
    cv2.setMouseCallback(win, on_mouse)
    print("Clic: punto A y punto B | I: invertir sentido | S: guardar | Q/ESC: salir")

    while True:
        frame = base.copy()
        for p in puntos:
            cv2.circle(frame, tuple(p), 5, COL_LINEA, -1, cv2.LINE_AA)
        if len(puntos) == 2:
            dibujar_linea(frame, ContadorLinea(puntos[0], puntos[1], invertir))
        h = frame.shape[0]
        cv2.rectangle(frame, (0, h - 32), (frame.shape[1], h), (30, 30, 30), -1)
        cv2.putText(frame, "Clic: A y B | I: invertir sentido | S: guardar | Q: salir",
                    (12, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.imshow(win, frame)

        key = cv2.waitKey(20) & 0xFF
        if key in (27, ord("q"), ord("Q")):
            break
        if key in (ord("i"), ord("I")):
            invertir = not invertir
        if key in (ord("s"), ord("S")) and len(puntos) == 2:
            guardar_linea(path, puntos[0], puntos[1], invertir)
            print(f"✓ Línea guardada en {path}")
    cv2.destroyAllWindows()


# ── BUCLE PRINCIPAL DE CONTEO ────────────────────────────────────────────────

def contar(model, fuente, contador: ContadorLinea, conf, cada, mostrar, guardar):
    src = int(fuente) if str(fuente).isdigit() else str(fuente)
    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        raise RuntimeError(f"No se pudo abrir la fuente: {fuente}")

    escritor = None
    estelas = {}          # track_id -> últimos puntos, para dibujar el recorrido
    frame_n = 0

    while True:
        ok, frame = cap.read()
        if not ok:
            break                         # El vídeo se procesa una sola vez: en bucle contaría doble
        frame_n += 1
        if frame_n % cada:
            continue

        # persist=True mantiene los identificadores entre llamadas (tracking)
        res = model.track(frame, persist=True, conf=conf, classes=CLASES_VEHICULO,
                          tracker=TRACKER, verbose=False)[0]

        puntos = {}
        if res.boxes.id is not None:
            for (x1, y1, x2, y2), tid in zip(res.boxes.xyxy.int().tolist(),
                                             res.boxes.id.int().tolist()):
                # Centro inferior del bbox: el punto donde el coche toca el suelo
                p = ((x1 + x2) // 2, y2)
                puntos[tid] = p
                estelas.setdefault(tid, deque(maxlen=30)).append(p)
                cv2.rectangle(frame, (x1, y1), (x2, y2), COL_TRACK, 1, cv2.LINE_AA)
                cv2.putText(frame, f"#{tid}", (x1, max(15, y1 - 5)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, COL_TRACK, 1, cv2.LINE_AA)

        for tid, evento in contador.actualizar(puntos):
            print(f"  {'→ ENTRADA' if evento == 'entrada' else '← SALIDA '} vehículo #{tid} "
                  f"(fotograma {frame_n})")
            registrar_movimiento(fuente, frame_n, tid, evento)

        for tid, pts in estelas.items():
            if tid in puntos and len(pts) > 1:
                cv2.polylines(frame, [np.array(pts, dtype=np.int32)], False, COL_TRACK, 2, cv2.LINE_AA)
        dibujar_linea(frame, contador)
        dibujar_hud(frame, contador)

        if guardar:
            if escritor is None:
                h, w = frame.shape[:2]
                fps = cap.get(cv2.CAP_PROP_FPS)
                fps = fps if 0 < fps <= 120 else 25
                escritor = cv2.VideoWriter(str(guardar), cv2.VideoWriter_fourcc(*"mp4v"),
                                           fps / cada, (w, h))
            escritor.write(frame)

        if mostrar:
            cv2.imshow("Contador de entradas y salidas", frame)
            if (cv2.waitKey(1) & 0xFF) in (27, ord("q"), ord("Q")):
                break

    cap.release()
    if escritor is not None:
        escritor.release()
    cv2.destroyAllWindows()


def main():
    parser = argparse.ArgumentParser(description="Contador de entradas y salidas con tracking")
    parser.add_argument("--fuente", default="imgs/video.webm", help="Vídeo o número de webcam")
    parser.add_argument("--linea", default=str(LINEA_JSON), help="JSON con la línea virtual")
    parser.add_argument("--marcar", action="store_true", help="Dibujar la línea sobre el primer fotograma")
    parser.add_argument("--conf", type=float, default=CONF_UMBRAL, help="Confianza mínima YOLO")
    parser.add_argument("--cada", type=int, default=1, help="Procesar 1 de cada N fotogramas")
    parser.add_argument("--modelo", default=MODELO_YOLO, help="Pesos YOLO (p. ej. yolo11n.pt, más rápido)")
    parser.add_argument("--guardar", help="Guardar el vídeo anotado (p. ej. salida.mp4)")
    parser.add_argument("--sin-ventana", action="store_true", help="No mostrar ventana (servidores)")
    args = parser.parse_args()

    linea_path = Path(args.linea)
    if args.marcar:
        marcar_linea(args.fuente, linea_path)
        return

    linea = cargar_linea(linea_path)
    if linea is None:
        print(f"⚠ No hay línea definida en '{linea_path}'. Créala con: "
              f"python contador_entradas.py --marcar --fuente {args.fuente}")
        return

    print(f"▸ Cargando {args.modelo}...")
    from ultralytics import YOLO
    model = YOLO(args.modelo)

    contador = ContadorLinea(*linea)
    print(f"▸ Contando en {args.fuente} (línea {linea[0]} → {linea[1]})\n")
    contar(model, args.fuente, contador, args.conf, max(1, args.cada),
           mostrar=not args.sin_ventana, guardar=args.guardar)

    e, s = contador.entradas, contador.salidas
    print(f"\n✓ Resultado: {e} entrada{'s' if e != 1 else ''}, {s} salida{'s' if s != 1 else ''} "
          f"(balance {e - s:+d})")
    if contador.entradas or contador.salidas:
        print(f"  Movimientos registrados en {MOVIMIENTOS_CSV}")


if __name__ == "__main__":
    main()
