# Detector de Aparcamiento con Visión Artificial

Sistema de detección de plazas libres/ocupadas en aparcamientos mediante cámara de vigilancia, YOLO11 y bot de Telegram.

---

## Cómo funciona

```
marcar_plazas.py  →  spots.json  →  detector_yolo.py  →  bot_telegram.py
  (dibujar ROIs)     (zonas)        (detectar + contar)   (responder por Telegram)
```

1. **`marcar_plazas.py`**: se ejecuta una sola vez para dibujar polígonos (zonas ROI) sobre una captura del aparcamiento. Guarda las zonas en `imgs/spots.json`.
2. **`detector_yolo.py`**: carga las zonas y analiza una imagen, un vídeo o la webcam con YOLO11x. Calcula `Libres = NUM_PLAZAS − coches_detectados` y guarda el resultado en `imgs/estado_actual.json`.
3. **`bot_telegram.py`**: bot de Telegram que, al recibir `/estado`, analiza la siguiente imagen de prueba (rotando en orden `imgs/1.png` → `2.png` → `3.png` → `1.png`…) y responde con la foto anotada y las plazas libres.

Todos los parámetros (número de plazas, umbrales, modelo, colores) están centralizados en **`config.py`**.

### Detección de solapamiento

El sistema no usa el centro del bounding box para decidir si un coche ocupa una plaza. En su lugar calcula el **porcentaje del bbox que está dentro del polígono ROI** mediante una máscara de píxeles. Solo cuenta el coche si supera `SOLAPAMIENTO_MIN` (por defecto 10 %).

```
Libres   = NUM_PLAZAS − objetos con solapamiento ≥ SOLAPAMIENTO_MIN
Ocupadas = NUM_PLAZAS − Libres
```

---

## Requisitos

- Python 3.9+
- Entorno virtual recomendado

```bash
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux/Mac
```

```bash
pip install ultralytics opencv-python numpy "python-telegram-bot[job-queue]" python-dotenv
```

El modelo `yolo11x.pt` se descarga automáticamente la primera vez.

---

## Estructura de archivos

```
aparcamiento/
├── config.py                 # Configuración centralizada (plazas, umbrales, modelo, colores)
├── marcar_plazas.py          # Herramienta para marcar zonas ROI
├── detector_yolo.py          # Detector principal (imagen, vídeo o webcam)
├── bot_telegram.py           # Bot de Telegram
├── collab_v1/                # Primera versión en notebook (Google Colab)
├── .env                      # Token del bot (no subir al repositorio)
├── .gitignore
├── yolo11x.pt                # Modelo YOLO11x (se descarga automáticamente)
└── imgs/
    ├── 1.png                 # Imágenes de prueba del aparcamiento (capturas de la cámara)
    ├── 2.png
    ├── 3.png
    ├── video.webm            # Vídeo de prueba de la misma cámara
    ├── ejemplo1-3.png        # Ejemplos de salida para este README
    ├── spots.json            # Zonas ROI guardadas
    ├── estado_actual.json    # Estado más reciente (generado automáticamente)
    └── capturas/             # Histórico (al analizar una imagen o pulsar G en vídeo)
        ├── captura_YYYYMMDD_HHMMSS.png
        └── estado_YYYYMMDD_HHMMSS.json
```

---

## Paso 1 — Marcar las zonas ROI

Coloca una captura del aparcamiento en `imgs/1.png` y ejecuta:

```bash
python marcar_plazas.py
```

### Controles

| Acción | Resultado |
|--------|-----------|
| Clic izquierdo | Añadir vértice al polígono |
| Doble clic | Cerrar zona (mínimo 3 puntos) |
| `U` | Deshacer último punto o última zona |
| `C` | Cancelar zona en curso |
| `S` | Guardar `spots.json` |
| `Q` / `ESC` | Salir (pregunta si guardar) |

Cada zona representa un **grupo de plazas**. Al cerrar cada zona, la consola pregunta cuántas plazas reales tiene; ese valor se guarda como `capacidad` en `spots.json`. El total global se configura con `NUM_PLAZAS` en `config.py`.

---

## Paso 2 — Ejecutar el detector

El modo se elige solo según la fuente: imagen, vídeo o webcam.

```bash
python detector_yolo.py --fuente imgs/1.png        # Imagen estática
python detector_yolo.py --fuente imgs/video.webm   # Vídeo (se repite en bucle)
python detector_yolo.py                            # Webcam (cámara 0)
```

### Opciones

| Argumento | Por defecto | Descripción |
|-----------|-------------|-------------|
| `--fuente` | `0` | Ruta a una imagen o vídeo, o número de webcam |
| `--conf` | `0.15` (`CONF_UMBRAL`) | Confianza mínima YOLO (0.0 – 1.0) |
| `--cada` | `5` | En vídeo/webcam, analiza 1 de cada N fotogramas |
| `--visual` | off | En imagen, guarda también la imagen anotada en `imgs/capturas/` |
| `--spots` | `imgs/spots.json` | Ruta al archivo de zonas |

En modo imagen genera `imgs/estado_actual.json` y guarda el estado en `imgs/capturas/`.

### Controles en vídeo/webcam

| Tecla | Acción |
|-------|--------|
| `G` | Guardar captura anotada y estado en `imgs/capturas/` |
| `Q` / `ESC` | Salir |

---

## Paso 3 — Bot de Telegram

### Configuración

Crea el fichero `.env` en la raíz del proyecto:

```
TELEGRAM_TOKEN=tu_token_aqui
```

Obtén el token creando un bot con [@BotFather](https://t.me/BotFather) en Telegram.

### Arrancar el bot

```bash
python bot_telegram.py
```

### Comandos disponibles

| Comando | Acción |
|---------|--------|
| `/start` | Mensaje de bienvenida |
| `/estado` | Analiza la siguiente imagen de prueba y devuelve la foto anotada con plazas libres/ocupadas |
| `/plazas` | Igual que `/estado` |
| `/zonas` | Detalle por zona del último análisis (vehículos/capacidad y color del semáforo). No avanza a la siguiente imagen |
| `/avisame` | Activa los avisos: el bot te escribe cuando el aparcamiento cambia de estado |
| `/noavisar` | Desactiva los avisos |
| Cualquier texto | Igual que `/estado` |

Al arrancar, el bot publica este menú de comandos en Telegram, así que aparece al escribir `/`.

### Botones bajo la foto

Cada foto de `/estado` lleva dos botones:

- **🔄 Actualizar**: analiza la siguiente imagen y cambia la foto **en el mismo mensaje**, sin llenar el chat.
- **📍 Zonas**: responde con el detalle por zonas (igual que `/zonas`).

### Comportamiento al recibir `/estado`

1. Responde "🔍 Analizando aparcamiento..."
2. Toma la siguiente imagen de la rotación `imgs/1.png` → `imgs/2.png` → `imgs/3.png` → `imgs/1.png`… (simula una cámara en directo que cambia en cada consulta; la rotación empieza por la 1 al arrancar el bot)
3. Ejecuta YOLO11x sobre ella (el modelo se carga una sola vez al arrancar, no en cada consulta)
4. Borra el mensaje de espera
5. Envía la **imagen anotada** (zonas coloreadas + bboxes naranjas) con el resumen como caption

### Ejemplo de respuesta

```
🟢 Hay 11 plazas libres de 22.
🔴 Ocupadas: 11/22
⏱ Actualizado: 17:42:05
```

### Ejemplo de `/zonas`

```
📍 Estado por zonas (2.png, 17:42:05)

🔴 Zona 0: 2/2 — llena
🟢 Zona 1: 3/9 — 6 libres
🟠 Zona 2: 6/11 — 5 libres
```

### Avisos (`/avisame`)

El aparcamiento tiene tres estados generales:

| Estado | Condición |
|--------|-----------|
| 🟢 Libre | Más de `AVISO_CASI_LLENO` plazas libres |
| 🟠 Casi lleno | Entre 1 y `AVISO_CASI_LLENO` plazas libres |
| 🔴 Lleno | 0 plazas libres |

Cada `AVISO_INTERVALO` segundos una tarea periódica analiza la cámara y, **solo si el estado ha cambiado**, avisa a todos los suscritos:

```
🔔 Aviso del aparcamiento
🟠 Casi lleno: solo quedan 4 plazas libres de 22.
```

- La tarea solo analiza si hay alguien suscrito, para no gastar CPU.
- Los chats suscritos se guardan en `suscriptores.json` (no se sube al repositorio), así que siguen suscritos aunque se reinicie el bot.
- Si un usuario bloquea el bot, se le da de baja automáticamente.
- Con la cámara simulada, la comprobación periódica también avanza la rotación `1.png → 2.png → 3.png`, igual que haría una cámara real que cambia con el tiempo.

---

## Configuración principal (`config.py`)

```python
NUM_PLAZAS       = 22     # Total de plazas del aparcamiento
CONF_UMBRAL      = 0.15   # Confianza mínima YOLO (0.0-1.0)
SOLAPAMIENTO_MIN = 0.10   # Fracción mínima del bbox dentro del ROI (0.0-1.0)
UMBRAL_PARCIAL   = 0.50   # Ocupación a partir de la cual la zona pasa a naranja
MODELO_YOLO      = "yolo11x.pt"
CLASES_VEHICULO  = [2, 3, 5, 7]  # COCO: coche, moto, autobús, camión
AVISO_INTERVALO  = 30     # Segundos entre comprobaciones de /avisame
AVISO_CASI_LLENO = 5      # Con estas plazas libres o menos: "casi lleno"
```

Solo se cuentan las detecciones de `CLASES_VEHICULO`; personas, bicis y demás objetos se descartan.

Aumentar `SOLAPAMIENTO_MIN` reduce falsos positivos de coches que solo rozan el borde de una zona. `UMBRAL_PARCIAL` controla el umbral entre verde y naranja (por defecto 50%).

### Sistema de colores por zona

| Color | Significado |
|-------|-------------|
| Verde | 0 coches o menos del 50% de la capacidad ocupada |
| Naranja | Entre 50% y 99% de la capacidad ocupada |
| Rojo | Zona llena (100% o más) |

La capacidad de cada zona se lee del campo `capacidad` en `spots.json`. Si no está definido, se estima proporcionalmente al área del polígono respecto al total.

---

## Formato de `spots.json`

```json
[
  {
    "id": 0,
    "points": [[120, 80], [450, 75], [480, 420], [100, 430]]
  },
  {
    "id": 1,
    "points": [[820, 60], [1100, 55], [1120, 380], [840, 390]]
  }
]
```

Cada entrada define un polígono con sus vértices en coordenadas de la imagen original (sin escalar).

El campo `capacidad` es opcional. Si está presente, el detector lo usa como número real de plazas de esa zona. Si no está, estima la capacidad de forma proporcional al área del polígono.

```json
[
  {
    "id": 0,
    "points": [[366, 575], [333, 713], [806, 714], [786, 553]],
    "capacidad": 2
  },
  {
    "id": 1,
    "points": [[3, 431], [156, 313], ["..."]],
    "capacidad": 9
  },
  {
    "id": 2,
    "points": [[845, 35], [938, 163], ["..."]],
    "capacidad": 11
  }
]
```

Al ejecutar `marcar_plazas.py`, tras cerrar cada zona con doble clic, la consola pregunta:

```
  ¿Cuántas plazas tiene la Zona 0? [Enter = automático]:
```

Escribe el número real de plazas o pulsa Enter para dejar que el detector lo estime por área.

---

## Formato de `estado_actual.json`

```json
{
  "timestamp": "2026-03-17T17:42:05",
  "total_plazas": 22,
  "libres": 11,
  "ocupadas": 11,
  "zonas": [
    { "id": 0, "coches_dentro": 3 },
    { "id": 1, "coches_dentro": 2 },
    { "id": 2, "coches_dentro": 6 }
  ]
}
```

---

## Ejemplo de salida del detector

```
▸ Modo IMAGEN: imgs/1.png
  → 11 objetos detectados
✓ JSON guardado: estado_20260317_174205.json
  🟢 Libres: 11   🔴 Ocupadas: 11
  Zona  0  Coches dentro: 3
  Zona  1  Coches dentro: 2
  Zona  2  Coches dentro: 6
```

![ejemplo](./imgs/ejemplo1.png)
![ejemplo](./imgs/ejemplo2.png)
![ejemplo](./imgs/ejemplo3.png)

---
## Mejoras posibles

### Detección

| Mejora | Descripción |
|--------|-------------|
| **Filtro por clase COCO** | Ignorar personas, bicicletas o bolsas usando las clases COCO (2=car, 3=moto, 5=bus, 7=truck) |
| **Zona de pasillo/exclusión** | Marcar zonas que se excluyen del conteo para ignorar el carril de circulación |
| **Imagen desde cámara IP** | Reemplazar las imágenes de prueba por un frame capturado en tiempo real de una cámara RTSP |

### Bot de Telegram

| Mejora | Descripción |
|--------|-------------|
| **Avisos automáticos** | Notificar a los suscriptores cuando el aparcamiento se llena o vuelve a tener plazas |
| **Actualización periódica** | Capturar automáticamente un frame de la cámara cada N minutos y analizarlo |
| **Lista de usuarios** | Guardar qué usuarios han hecho `/start` para enviarles alertas push |
| **Comando `/foto`** | Devolver la última captura anotada guardada en `imgs/capturas/` |

### Infraestructura

| Mejora | Descripción |
|--------|-------------|
| **Histórico CSV/SQLite** | Registrar el estado cada N minutos para graficar la ocupación a lo largo del día |
| **Panel web** | Dashboard con la imagen en vivo y gráfica de ocupación (Flask + Chart.js) |
| **API REST** | Endpoint `/api/estado` que devuelve el JSON para integrarlo con otros sistemas |
| **Despliegue como servicio** | Ejecutar el bot como servicio de Windows (`sc create`) o systemd en Linux |

--- 

## Créditos

Desarrollado para el **IES Gran Capitán** como proyecto de visión artificial aplicada a gestión de aparcamientos.

Tecnologías: [YOLO11 (Ultralytics)](https://github.com/ultralytics/ultralytics) · OpenCV · NumPy · python-telegram-bot · Python
