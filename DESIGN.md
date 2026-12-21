# DESIGN.md — Panel web del aparcamiento

Un solo diseño: **asfalto visto desde arriba**. Fondo carbón como el pavimento, blanco de pintura vial para el texto y los datos, y amarillo de calle prohibida solo para lo que es aviso (mal aparcados, foco del teclado). La pieza principal es la **última foto analizada por YOLO**, en grande arriba: es la prueba real de que el sistema funciona.

Archivos: `templates/panel.html`, `templates/_iconos.html`, `static/panel/panel.css`, `static/panel/panel.js`.

## Composición

- **Escritorio (más de 980 px):** a la izquierda, un carril fijo de 300 px, como la caseta de la entrada. Contiene la marca, las plazas libres en grande, los indicadores, las zonas y cuándo suele haber sitio. A la derecha, de arriba abajo: la foto, la gráfica del día y el mapa de calor.
- **Móvil:** primero la foto, después el contenido del carril y por último las gráficas.
- La foto va directamente sobre el asfalto, sin tarjeta. La gráfica y el mapa de calor van en superficies un tono más claras (`--superficie`) con radio de 8 px.

## Colores (`:root` en panel.css)

| Token | Valor | Uso |
|---|---|---|
| `--fondo` | `#2a2c2f` | asfalto (fondo de la página) |
| `--carril` | `#1d1e20` | carril lateral |
| `--superficie` | `#323539` | tarjetas de la gráfica y del mapa |
| `--tinta` / `--pintura` | `#efeee8` | texto y series (pintura vial) |
| `--tinta-suave` | `#b4b6b8` | etiquetas y texto secundario |
| `--amarillo` | `#f2c230` | mal aparcados, «casi lleno», foco |
| `--bueno` | `#6fd08c` | «hay sitio» |
| `--critico` | `#ff6b5e` | «lleno» |
| `--calor-0` … `--calor-6` | grises hasta el blanco | mapa de calor (una sola tinta, de oscuro a claro) |

El estado nunca depende solo del color: lleva texto («Hay sitio», «Casi lleno», «Lleno») y un cuadrado que va de vacío a medio lleno a lleno.

## Tipografía

- **Barlow** 400/600 para el texto y **Barlow Condensed** 600/700 para la marca, las cifras grandes y los títulos en versalitas con espaciado. Es letra de rotulación vial.
- Van incluidas en `static/fonts/` (licencia OFL), así que el panel funciona sin internet.
- Las cifras usan `font-variant-numeric: tabular-nums` para que no bailen al refrescarse.

## Componentes

- **Foto:** `<img id="foto">` con `src` inicial `/foto`. El JS la recarga cada minuto y escribe debajo la fecha, o avisa de que es la foto de ejemplo si el bot aún no ha analizado ninguna.
- **Gráfica del día (Chart.js):** ocupación real, lo habitual, previsión y banda de días buenos/malos. Lleva cruceta con tooltip y una tabla alternativa en `<details>`. Por debajo de 520 px muestra una etiqueta de hora cada 6 h.
- **Mapa de calor:** rejilla de 7 × 24 con celdas de 2:1 en escritorio y 1:1,1 en móvil, tooltip por celda y escala de 0 a 100 %.
- **Zonas:** una barra por zona (`role="meter"`) con las plazas libres en texto.
- **Controles:** Ayer / Hoy / Mañana como botones segmentados, más un selector de fecha; todos con objetivo táctil de 44 px.

## Reglas

- Todo lo simulado lleva la etiqueta «Datos simulados»; la foto se presenta como real.
- El texto que viene de la API se inserta con `textContent`, nunca con `innerHTML`.
- Se respeta `prefers-reduced-motion`.
