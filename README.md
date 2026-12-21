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
pip install ultralytics opencv-python numpy "python-telegram-bot[job-queue]" python-dotenv flask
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
├── simulador.py              # Simulador de histórico: una lectura cada 5 minutos (datos simulados)
├── historico.py              # Análisis del histórico: patrón habitual, predicción, mejores horas, mapa de calor
├── graficas.py               # Gráfica PNG del día para el bot (/historial)
├── panel_web.py              # Panel web (Flask) con gráficas y previsión
├── templates/panel.html      # Página del panel (y _iconos.html con sus iconos SVG)
├── static/panel/             # panel.css y panel.js
├── static/fonts/             # Fuentes Barlow (incluidas, licencia OFL)
├── static/vendor/            # Chart.js (incluido, funciona sin internet)
├── tests/                    # Tests (python tests/test_simulador.py, python tests/test_historico.py)
├── datos/                    # historico.db y historico.csv (generados, no se suben)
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
    ├── ejemplo_mal_aparcado.jpg
    ├── spots.json            # Zonas ROI guardadas
    ├── prohibidas.json       # Zonas prohibidas (calles, pasos, salidas) para detectar mal aparcados
    ├── estado_actual.json    # Estado más reciente (generado automáticamente)
    ├── ultima_foto.jpg       # Última foto anotada por el bot (la muestra el panel; no se sube)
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

### Zonas prohibidas (mal aparcados)

Con la misma herramienta se marcan las zonas donde **no se puede aparcar**: la calle de circulación, pasos de peatones, salidas de emergencia, vados...

```bash
python marcar_plazas.py --prohibidas
```

Los controles son los mismos. Al cerrar cada zona, la consola pide un nombre (por ejemplo `Salida de emergencia`), que es el que aparece en la imagen y en los avisos del bot. Se guardan en `imgs/prohibidas.json`, que es opcional: si no existe, el sistema funciona igual sin detectar mal aparcados.

El repositorio incluye una zona de ejemplo, la **calle central** del aparcamiento de prueba.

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
| `--prohibidas` | `imgs/prohibidas.json` | Ruta al archivo de zonas prohibidas (opcional) |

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
| `/historial` | Gráfica de la ocupación de hoy (real, habitual y previsión) con las franjas en las que suele haber sitio |
| `/prediccion [mañana] [hora]` | Plazas libres previstas a esa hora, p. ej. `/prediccion 9:00` o `/prediccion mañana 8:30`. Sin hora: dentro de una hora |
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

Si hay algún vehículo en una zona prohibida, se añade una línea:

```
🟢 Hay 7 plazas libres de 22.
🔴 Ocupadas: 15/22
🚨 Mal aparcado: 1 (Calle central)
⏱ Actualizado: 17:42:05
```

### Ejemplo de `/zonas`

```
📍 Estado por zonas (1.png, 17:42:05)

🔴 Zona 0: 2/2 — llena
🟠 Zona 1: 5/9 — 4 libres
🟠 Zona 2: 8/11 — 3 libres

🚫 Zonas prohibidas:
🚨 Calle central: 1 vehículo mal aparcado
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

Si hay zonas prohibidas, también avisa de los **mal aparcados**:

- Cuando aparece un vehículo nuevo en una zona prohibida, envía la **foto anotada** con el vehículo marcado:
  ```
  🔔 Aviso del aparcamiento
  🚨 Mal aparcado: 1 (Calle central)
  ```
- Cuando ya no queda ninguno: `✅ Ya no hay vehículos mal aparcados.`

Detalles:

- La tarea solo analiza si hay alguien suscrito, para no gastar CPU.
- Los chats suscritos se guardan en `suscriptores.json` (no se sube al repositorio), así que siguen suscritos aunque se reinicie el bot.
- Si un usuario bloquea el bot, se le da de baja automáticamente.
- Con la cámara simulada, la comprobación periódica también avanza la rotación `1.png → 2.png → 3.png`, igual que haría una cámara real que cambia con el tiempo.

---

## Paso 4 — Histórico simulado (una lectura cada 5 minutos)

Solo tenemos **3 fotos reales** de la cámara del instituto, y para hacer gráficas, estadísticas o predicciones hace falta un histórico. `simulador.py` **genera** una lectura cada 5 minutos con un perfil de ocupación realista y la guarda en SQLite (`datos/historico.db`).

> ⚠ **Son datos simulados, no medidas reales.** Cada lectura se guarda con `origen = 'simulado'`; si algún día hay cámara, las lecturas reales irían en la misma tabla con `origen = 'real'`.

```bash
python simulador.py rellenar --dias 30   # genera el histórico de los últimos 30 días (8.640 lecturas)
python simulador.py ahora                # guarda la lectura de este momento
python simulador.py continuo             # una lectura cada 5 minutos (Ctrl+C para parar)
python simulador.py resumen              # ocupación media por hora y por día de la semana
python simulador.py exportar             # vuelca todo a datos/historico.csv (se abre con Excel)
```

### Cómo se simula

- **Perfil de un día lectivo**: casi vacío de noche, se llena entre las 7:30 y las 9:00, pico a media mañana, bajón a las 14:45 (se va el turno de mañana), repunte a las 15:30 (llega el de tarde) y se vacía a partir de las 21:00. El viernes por la tarde viene menos gente.
- **Calibrado con las 3 fotos reales** (lo que detecta YOLO en cada una):

  | Foto | Momento | Real (YOLO) | Media simulada |
  |------|---------|-------------|----------------|
  | `3.png` | martes 13:48 | 18 ocupadas | 18,5 |
  | `1.png` | martes 17:42 | 15 ocupadas | 14,9 |
  | `2.png` | lunes 19:00 | 11 ocupadas | 11,5 |

- **Calendario escolar**: fines de semana, festivos, Navidad, Semana Santa (calculada a partir de la Pascua) y julio-agosto casi vacíos.
- **Variación**: cada día tiene un factor propio (días más llenos y más vacíos) y un ruido suave, para que un coche que entra o sale no cambie el parking de golpe.
- **Zonas**: los coches se reparten entre las zonas según su `capacidad` en `spots.json`, sin pasarse nunca.
- **Mal aparcados**: en hora punta, de vez en cuando alguien deja el coche en la calle central durante 10-60 minutos.
- **Determinista**: la misma fecha y hora dan siempre la misma lectura, así que volver a ejecutar `rellenar` no cambia ni duplica datos. El modo `continuo`, el panel y el bot rellenan solos lo que falte hasta el momento actual, así que no hace falta dejar el simulador encendido.

### Tabla `lecturas`

| Columna | Ejemplo |
|---------|---------|
| `timestamp` | `2026-03-17T13:45:00` |
| `origen` | `simulado` |
| `total_plazas` / `libres` / `ocupadas` | `22` / `4` / `18` |
| `mal_aparcados` | `1` |
| `zonas` | `[{"id": 0, "coches_dentro": 2}, {"id": 1, "coches_dentro": 8}, ...]` |

---

## Paso 5 — Panel web, `/historial` y predicción

### Panel web

```bash
python panel_web.py                  # abrir http://localhost:5000
python panel_web.py --host 0.0.0.0   # para abrirlo desde el móvil en la misma red (http://IP-del-PC:5000)
```

- **Última foto analizada por YOLO**, en grande arriba: la que guardó el bot en el último `/estado` (esta sí es real; si aún no hay ninguna, se ve `imgs/ejemplo1.png`).
- **Indicadores** en la columna de la izquierda: plazas libres ahora, lo habitual a esta hora, previsión a 1 hora (con margen), mal aparcados y error de la predicción.
- **Gráfica del día** (Ayer / Hoy / Mañana o cualquier fecha): ocupación real, lo habitual y la previsión del resto del día con su banda de días buenos/malos. Al pasar el ratón muestra todos los valores de esa hora, y debajo hay una tabla con los datos. Se puede enlazar un día concreto con `?fecha=AAAA-MM-DD`.
- **Mapa de calor**: ocupación media por día de la semana y hora (últimas 4 semanas).
- **Zonas** y **cuándo suele haber sitio**.
- Tema oscuro tipo asfalto (pintura blanca y amarillo de calle prohibida). Se refresca solo cada minuto. En el móvil la foto queda arriba y el resto debajo. Chart.js y las fuentes van incluidos, así que funciona sin internet.

API (JSON): `/api/resumen`, `/api/dia?fecha=AAAA-MM-DD`, `/api/mapa_calor?semanas=4`, y `/foto`.

### Bot: `/historial` y `/prediccion`

```
/prediccion mañana 9:00

🔮 Previsión para mañana (lunes) a las 09:00
🅿️ Unas 3 plazas libres de 22 (entre 2 y 4 según el día)
🟠 Lo normal es que esté casi lleno.
✅ Horas con sitio ese día: 07:00–08:30, 14:25–22:00
🎯 Error medio de la predicción: 1,3 plazas (probada en 10 días)
ℹ️ Calculado con el histórico simulado.
```

`/historial` envía una gráfica como la del panel con un resumen: plazas libres ahora, lo habitual a esta hora, previsión para dentro de una hora y franjas con sitio que quedan (o las de mañana si ya es de noche).

### Cómo se predice (`historico.py`)

1. **Días parecidos**: los últimos 6 días del mismo tipo, antes del día a predecir (si es lectivo, el mismo día de la semana: los lunes con los lunes; si no, días no lectivos).
2. **Patrón habitual**: para cada franja de 5 minutos, la **mediana** de esos días y la banda **p10–p90** (día bueno / día malo), suavizadas con una media móvil de 30 minutos.
3. **Corrección con el dato actual**: si ahora hay más (o menos) coches de lo habitual, la previsión se desplaza esa diferencia, y el efecto se reduce a la mitad cada hora.
4. **Mejores horas**: franjas entre las 7:00 y las 22:00 con al menos 6 plazas libres previstas (más de las que el bot considera "casi lleno") durante 15 minutos o más.
5. **Evaluación**: se predicen los últimos 10 días lectivos usando solo los días anteriores a cada uno y se compara con lo que pasó. Con el histórico simulado: **error medio ≈ 1,3 plazas** y **más del 85 % de las franjas con error de 2 plazas o menos**.

> Como los datos son simulados, la evaluación mide si el método funciona, no la realidad del parking. El mismo código serviría con lecturas reales (`origen = 'real'`).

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
SOLAPAMIENTO_PROHIBIDA = 0.40  # Fracción del bbox dentro de una zona prohibida para marcarlo como mal aparcado
HISTORICO_DB      = Path("datos/historico.db")  # Histórico del simulador
SIM_INTERVALO_MIN = 5                          # Minutos entre lecturas simuladas
ULTIMA_FOTO       = Path("imgs/ultima_foto.jpg") # Última foto del bot, la enseña el panel
```

`SOLAPAMIENTO_PROHIBIDA` es más estricto que `SOLAPAMIENTO_MIN` para que un coche bien aparcado cuyo morro asoma un poco a la calle no cuente como mal aparcado.

Solo se cuentan las detecciones de `CLASES_VEHICULO`; personas, bicis y demás objetos se descartan.

Aumentar `SOLAPAMIENTO_MIN` reduce falsos positivos de coches que solo rozan el borde de una zona. `UMBRAL_PARCIAL` controla el umbral entre verde y naranja (por defecto 50%).

### Sistema de colores por zona

| Color | Significado |
|-------|-------------|
| Verde | 0 coches o menos del 50% de la capacidad ocupada |
| Naranja | Entre 50% y 99% de la capacidad ocupada |
| Rojo | Zona llena (100% o más) |
| Magenta | Zona prohibida (relleno intenso y caja `MAL APARCADO` si hay un vehículo dentro) |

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
  ],
  "mal_aparcados": 1,
  "infracciones": [
    { "id": 0, "nombre": "Calle central", "vehiculos": 1 }
  ]
}
```

## Formato de `prohibidas.json`

Igual que `spots.json`, pero con `nombre` en lugar de `capacidad`:

```json
[
  {
    "id": 0,
    "nombre": "Calle central",
    "points": [[640, 180], [900, 180], [1010, 330], ["..."]]
  }
]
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

Con zonas prohibidas: la furgoneta parada en mitad de la calle central se marca como mal aparcada.

![mal aparcado](./imgs/ejemplo_mal_aparcado.jpg)

---
## Mejoras posibles

### Detección

| Mejora | Descripción |
|--------|-------------|
| **Imagen desde cámara IP** | Reemplazar las imágenes de prueba por un frame capturado en tiempo real de una cámara RTSP |

### Bot de Telegram

| Mejora | Descripción |
|--------|-------------|
| **Comando `/foto`** | Devolver la última captura anotada guardada en `imgs/capturas/` |

### Infraestructura

| Mejora | Descripción |
|--------|-------------|
| **API REST** | Endpoint `/api/estado` que devuelve el JSON para integrarlo con otros sistemas |
| **Despliegue como servicio** | Ejecutar el bot como servicio de Windows (`sc create`) o systemd en Linux |

--- 

## Créditos

Desarrollado para el **IES Gran Capitán** como proyecto de visión artificial aplicada a gestión de aparcamientos.

Tecnologías: [YOLO11 (Ultralytics)](https://github.com/ultralytics/ultralytics) · OpenCV · NumPy · python-telegram-bot · Python
