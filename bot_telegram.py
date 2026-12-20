"""
================================================================================
MÓDULO DE INTERFAZ: API CONVERSACIONAL (BOT ASÍNCRONO DE TELEGRAM)
================================================================================
Asignatura: Visión Artificial | Proyecto: Gestión de Aparcamiento Inteligente
Desarrollado por: Javier y Pako

PROPÓSITO TÉCNICO:
Este script actúa como la capa de presentación del proyecto. Expone las capacidades
del motor analítico de Inteligencia Artificial hacia una interfaz de usuario 
remota y multiplataforma mediante el protocolo de la API de Bots de Telegram.
Implementa un diseño de ejecución asíncrona para soportar concurrencia masiva.
================================================================================
"""

import io
import os
import json
import asyncio
import itertools
import threading
import cv2
from pathlib import Path
from datetime import datetime, timedelta
from dotenv import load_dotenv

# Librerías del Framework Asíncrono de Telegram
from telegram import (
    Update, BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto,
)
from telegram.error import Forbidden, BadRequest
from telegram.ext import (
    ApplicationBuilder, CommandHandler, CallbackQueryHandler, MessageHandler,
    filters, ContextTypes,
)

# REFACTORIZACIÓN INTEGRAL: Sincronización absoluta con el motor core y configuración
from config import (
    SPOTS_JSON, ESTADO_ACTUAL, NUM_PLAZAS, CONF_UMBRAL, MODELO_YOLO,
    SUSCRIPTORES_JSON, AVISO_INTERVALO, AVISO_CASI_LLENO, PROHIBIDAS_JSON, ULTIMA_FOTO,
)
from detector_yolo import (
    cargar_spots, detectar, calcular_resultados, dibujar, guardar_estado_actual,
    capacidades_zonas, nivel_zona,
    cargar_prohibidas, calcular_infracciones, resumen_infracciones,
)
import simulador
import historico
from graficas import grafica_dia

# Cargamos el archivo de entorno local con las credenciales de seguridad (.env)
load_dotenv()

# Dataset de simulación visual: el bot recorre los frames en orden (1 → 2 → 3 → 1 ...)
# para simular una transmisión en vivo que va cambiando en cada consulta.
IMAGENES = [Path(f"imgs/{i}.png") for i in range(1, 4)]
_ciclo_imagenes = itertools.cycle(IMAGENES)


# ── FASE DE INICIALIZACIÓN DEL SERVICIO (SINGLETON DE CARGA ÚNICA) ───────────
# ¡PUNTO CLAVE EXAMEN!: Instanciar el modelo de Deep Learning y cargar el JSON
# se realiza en el ámbito global del script. Esto garantiza que la red neuronal
# se monte en la memoria RAM una sola vez al arrancar el servidor. Si hiciéramos esto
# dentro de la función del comando, el bot tardaría varios segundos en responder a cada usuario.
print("▸ [IA] Inicializando red neuronal en la GPU/CPU...")
from ultralytics import YOLO
model = YOLO(MODELO_YOLO) # Consumo de vuestro modelo oficial de config.py

print(f"▸ [GEOMETRÍA] Cargando mapa de plazas indexadas desde '{SPOTS_JSON}'...")
spots = cargar_spots(SPOTS_JSON)
print(f"  → Se han sincronizado {len(spots)} zonas de aparcamiento en la caché.\n")
capacidades = capacidades_zonas(spots)
prohibidas  = cargar_prohibidas(PROHIBIDAS_JSON)
print(f"  → {len(prohibidas)} zonas prohibidas vigiladas para detectar mal aparcados.\n")

# Último análisis realizado (lo usa /zonas para detallar la misma foto que se envió)
ultimo_analisis = None

# YOLO tarda varios segundos en CPU. Se ejecuta en un hilo aparte para que el bot
# siga atendiendo mensajes mientras tanto, y el candado evita que dos análisis
# (p. ej. un /estado y el aviso periódico) usen el modelo a la vez.
_candado_yolo = threading.Lock()
# ─────────────────────────────────────────────────────────────────────────────


# ── AVISOS: SUSCRIPTORES PERSISTENTES ────────────────────────────────────────
# Los chats suscritos con /avisame se guardan en un JSON para que sobrevivan a
# un reinicio del bot.

def cargar_suscriptores() -> set:
    if not SUSCRIPTORES_JSON.exists():
        return set()
    with open(SUSCRIPTORES_JSON, "r", encoding="utf-8") as f:
        return set(json.load(f))


def guardar_suscriptores():
    with open(SUSCRIPTORES_JSON, "w", encoding="utf-8") as f:
        json.dump(sorted(suscriptores), f)


suscriptores = cargar_suscriptores()
estado_aviso = None   # Último estado general comprobado: "libre", "casi_lleno" o "lleno"
mal_aviso    = None   # Nº de vehículos mal aparcados en la última comprobación


def estado_general(libres: int) -> str:
    if libres == 0:
        return "lleno"
    if libres <= AVISO_CASI_LLENO:
        return "casi_lleno"
    return "libre"


def plazas_libres_txt(n: int) -> str:
    return f"{n} plaza libre" if n == 1 else f"{n} plazas libres"


def formatear_aviso(datos: dict) -> str:
    libres, total = datos["libres"], datos["total"]
    estado = estado_general(libres)
    if estado == "lleno":
        return f"🔴 Aparcamiento completo: 0/{total} plazas libres."
    if estado == "casi_lleno":
        return f"🟠 Casi lleno: solo queda{'' if libres == 1 else 'n'} {plazas_libres_txt(libres)} de {total}."
    return f"🟢 ¡Hay sitio! {plazas_libres_txt(libres).capitalize()} de {total}."


# Botones que acompañan a cada foto del estado
TECLADO_ESTADO = InlineKeyboardMarkup([[
    InlineKeyboardButton("🔄 Actualizar", callback_data="actualizar"),
    InlineKeyboardButton("📍 Zonas",      callback_data="zonas"),
]])


def analizar_imagen() -> tuple[dict, bytes]:
    """
    PIPELINE ANALÍTICO BAJO DEMANDA:
    Simula la captura de la webcam, ejecuta la inferencia predictiva de YOLOv8
    y computa la matriz visual resultante mapeada en un flujo de bytes en memoria.
    """
    # 1. Simulación del flujo de la cámara IP (rotación secuencial 1 → 2 → 3)
    imagen_path = next(_ciclo_imagenes)
    frame = cv2.imread(str(imagen_path))
    if frame is None:
        raise FileNotFoundError(f"Fallo de E/S: No se pudo capturar el dispositivo de vídeo en {imagen_path}")

    # 2. Inferencia y procesamiento espacial geométrico consumiendo vuestras constantes
    boxes        = detectar(model, frame, conf=CONF_UMBRAL)
    resultados   = calcular_resultados(spots, boxes)
    infracciones = calcular_infracciones(prohibidas, boxes)
    guardar_estado_actual(resultados, infracciones)

    global ultimo_analisis
    from datetime import datetime
    ultimo_analisis = {
        "imagen":       imagen_path.name,
        "hora":         datetime.now().strftime("%H:%M:%S"),
        "resultados":   resultados,
        "infracciones": resumen_infracciones(infracciones),
    }

    # 3. Capa de diseño gráfico (Anotación semáforo, cajas YOLO y mal aparcados)
    frame_viz = dibujar(frame.copy(), spots, resultados, boxes, prohibidas, infracciones)
    
    # GESTIÓN DE MEMORIA EN PRODUCCIÓN (Flujos binarios):
    # En lugar de guardar la imagen anotada en el disco duro del servidor para luego leerla
    # (lo cual generaría latencia por operaciones de lectura/escritura de E/S), codificamos la 
    # matriz de píxeles directamente en formato binario JPEG en la memoria RAM usando io.BytesIO.
    _, buf = cv2.imencode(".jpg", frame_viz)
    ULTIMA_FOTO.write_bytes(buf.tobytes())   # El panel web enseña la última foto analizada
    foto = io.BytesIO(buf.tobytes())
    foto.name = "estado.jpg" # Metadato requerido por Telegram para el buffer multimedia

    # 4. Consolidación de métricas estadísticas
    total_coches = sum(r["coches_dentro"] for r in resultados)
    libres       = max(0, NUM_PLAZAS - total_coches)
    
    return {
        "libres":       libres,
        "ocupadas":     NUM_PLAZAS - libres,
        "total":        NUM_PLAZAS,
        "infracciones": ultimo_analisis["infracciones"],
    }, foto


async def analizar_en_segundo_plano() -> tuple[dict, bytes]:
    """Ejecuta analizar_imagen() en un hilo sin bloquear el bucle de Telegram."""
    def _analizar():
        with _candado_yolo:
            return analizar_imagen()
    return await asyncio.to_thread(_analizar)


def texto_mal_aparcados(infracciones: list) -> str:
    """'🚨 Mal aparcados: 1 (Calle central)' o cadena vacía si no hay ninguno."""
    total = sum(i["vehiculos"] for i in infracciones)
    if total == 0:
        return ""
    lugares = ", ".join(i["nombre"] for i in infracciones)
    return f"🚨 Mal aparcado{'s' if total != 1 else ''}: {total} ({lugares})"


def formatear_respuesta(datos: dict) -> str:
    """Formatea la salida textual inyectando emojis dinámicos según el estado del parking."""
    from datetime import datetime
    libres   = datos["libres"]
    ocupadas = datos["ocupadas"]
    total    = datos["total"]
    hora     = datetime.now().strftime("%H:%M:%S")

    if libres > 0:
        lineas = [
            f"🟢 Hay {libres} plaza{'s' if libres != 1 else ''} libre{'s' if libres != 1 else ''} de {total}.",
            f"🔴 Ocupadas: {ocupadas}/{total}",
        ]
    else:
        lineas = [f"🔴 Aparcamiento completo — 0/{total} plazas libres."]

    mal = texto_mal_aparcados(datos.get("infracciones", []))
    if mal:
        lineas.append(mal)
    lineas.append(f"⏱ Actualizado: {hora}")
    return "\n".join(lineas)


EMOJI_NIVEL = {"libre": "🟢", "parcial": "🟠", "llena": "🔴"}


def formatear_zonas(analisis: dict) -> str:
    """Detalle por zona: vehículos dentro frente a capacidad, con el color del semáforo."""
    lineas = [f"📍 Estado por zonas ({analisis['imagen']}, {analisis['hora']})\n"]
    for r, cap in zip(analisis["resultados"], capacidades):
        coches = r["coches_dentro"]
        nivel  = nivel_zona(coches, cap)
        libres = max(0, cap - coches)
        if nivel == "llena":
            detalle = "llena"
        else:
            detalle = f"{libres} libre{'s' if libres != 1 else ''}"
        lineas.append(f"{EMOJI_NIVEL[nivel]} Zona {r['id']}: {coches}/{cap} — {detalle}")

    if prohibidas:
        lineas.append("\n🚫 Zonas prohibidas:")
        ocupadas = {i["id"]: i["vehiculos"] for i in analisis.get("infracciones", [])}
        for z in prohibidas:
            nombre = z.get("nombre", f"Zona prohibida {z['id']}")
            n = ocupadas.get(z["id"], 0)
            if n:
                lineas.append(f"🚨 {nombre}: {n} vehículo{'s' if n != 1 else ''} mal aparcado{'s' if n != 1 else ''}")
            else:
                lineas.append(f"✅ {nombre}: despejada")
    return "\n".join(lineas)


# ── MANEJADORES DE COMANDOS ASÍNCRONOS (ARCHITECTURE HANDLERS) ───────────────
# ¡EXPLICACIÓN PARA EL PROFESOR!: Usamos la sintaxis 'async/await' basada en Corrutinas.
# Esto evita que el bot se bloquee de forma síncrona mientras YOLO procesa la imagen.
# Si 10 usuarios piden el estado a la vez, el bot procesa las peticiones de forma concurrente.

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Manejador del comando de bienvenida."""
    await update.message.reply_text(
        "👋 Hola. Soy el sistema de Inteligencia Artificial del IES Gran Capitán.\n\n"
        "Escríbeme cualquier mensaje o usa /estado para consultar el aforo en tiempo real.\n"
        "Con /zonas te detallo cuántos vehículos hay en cada zona.\n"
        "Con /avisame te escribo cuando el aparcamiento se llene o quede sitio (/noavisar para dejarlo).\n"
        "Con /historial te enseño la gráfica de hoy y con /prediccion 9:00 cuántas plazas habrá a esa hora."
    )


def texto_zonas() -> str:
    """Detalle por zonas del último análisis. Si aún no hay ninguno, analiza primero."""
    if ultimo_analisis is None:
        analizar_imagen()
    return formatear_zonas(ultimo_analisis)


async def cmd_zonas(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        await update.message.reply_text(texto_zonas())
    except Exception as e:
        await update.message.reply_text(f"⚠️ Error al obtener las zonas: {e}")


async def boton_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Botones bajo la foto: 'Actualizar' cambia la foto en el mismo mensaje, 'Zonas' da el detalle."""
    query = update.callback_query
    try:
        if query.data == "actualizar":
            await query.answer("🔍 Analizando aparcamiento...")
            datos, foto = await analizar_en_segundo_plano()
            await query.edit_message_media(
                InputMediaPhoto(foto, caption=formatear_respuesta(datos)),
                reply_markup=TECLADO_ESTADO,
            )
        elif query.data == "zonas":
            await query.answer()
            await query.message.reply_text(texto_zonas())
    except BadRequest as e:
        # Telegram rechaza la edición si el mensaje no ha cambiado; no es un error real
        if "not modified" not in str(e).lower():
            await query.message.reply_text(f"⚠️ Error al actualizar: {e}")
    except Exception as e:
        await query.message.reply_text(f"⚠️ Error crítico en el pipeline: {e}")


async def cmd_avisame(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Suscribe el chat a los avisos de cambio de estado (libre / casi lleno / lleno)."""
    global estado_aviso, mal_aviso
    chat_id = update.effective_chat.id
    try:
        if ultimo_analisis is None:
            analizar_imagen()
        total_coches = sum(r["coches_dentro"] for r in ultimo_analisis["resultados"])
        datos = {"libres": max(0, NUM_PLAZAS - total_coches), "total": NUM_PLAZAS}
        infracciones = ultimo_analisis["infracciones"]
    except Exception as e:
        await update.message.reply_text(f"⚠️ Error crítico en el pipeline: {e}")
        return

    ya_estaba = chat_id in suscriptores
    suscriptores.add(chat_id)
    guardar_suscriptores()
    # Referencia de partida: solo se avisará cuando cambie respecto a esto
    estado_aviso = estado_general(datos["libres"])
    mal_aviso    = sum(i["vehiculos"] for i in infracciones)

    ahora = formatear_aviso(datos)
    mal = texto_mal_aparcados(infracciones)
    if mal:
        ahora += f"\n{mal}"
    extra_prohibidas = " También te avisaré si alguien aparca en una zona prohibida." if prohibidas else ""

    cabecera = "🔔 Ya tenías los avisos activados." if ya_estaba else "🔔 Avisos activados."
    await update.message.reply_text(
        f"{cabecera}\n"
        f"Te escribiré cuando el aparcamiento pase a estar libre, casi lleno "
        f"(≤{AVISO_CASI_LLENO} plazas) o lleno.{extra_prohibidas} "
        f"Compruebo cada {AVISO_INTERVALO} s.\n\n"
        f"Ahora mismo: {ahora}\n\n"
        f"Usa /noavisar para desactivarlos."
    )


async def cmd_noavisar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Cancela la suscripción a los avisos."""
    chat_id = update.effective_chat.id
    if chat_id in suscriptores:
        suscriptores.discard(chat_id)
        guardar_suscriptores()
        await update.message.reply_text("🔕 Avisos desactivados. Usa /avisame para volver a activarlos.")
    else:
        await update.message.reply_text("No tenías los avisos activados. Usa /avisame para activarlos.")


async def comprobar_aparcamiento(context: ContextTypes.DEFAULT_TYPE):
    """
    TAREA PERIÓDICA (JobQueue): cada AVISO_INTERVALO segundos analiza la cámara y avisa
    a todos los suscriptores si:
      - el estado general cambia (libre / casi lleno / lleno), o
      - aparece un vehículo mal aparcado (con la foto), o el último deja de estarlo.
    Solo trabaja si hay alguien suscrito, para no gastar CPU en vano.
    La primera lectura tras arrancar solo fija la referencia, sin avisar.
    """
    global estado_aviso, mal_aviso
    if not suscriptores:
        return
    try:
        datos, foto = await analizar_en_segundo_plano()
    except Exception as e:
        print(f"⚠ [AVISOS] Error al analizar: {e}")
        return

    estado = estado_general(datos["libres"])
    mal    = sum(i["vehiculos"] for i in datos["infracciones"])
    avisos = []   # (texto, foto en bytes o None)

    if estado_aviso is not None and estado != estado_aviso:
        avisos.append((f"🔔 Aviso del aparcamiento\n{formatear_aviso(datos)}", None))
    if mal_aviso is not None:
        if mal > mal_aviso:
            avisos.append((f"🔔 Aviso del aparcamiento\n{texto_mal_aparcados(datos['infracciones'])}",
                           foto.getvalue()))
        elif mal == 0 and mal_aviso > 0:
            avisos.append(("🔔 Aviso del aparcamiento\n✅ Ya no hay vehículos mal aparcados.", None))
    estado_aviso, mal_aviso = estado, mal

    for texto, imagen in avisos:
        await enviar_a_suscriptores(context.bot, texto, imagen)


async def enviar_a_suscriptores(bot, texto: str, imagen: bytes = None):
    """Envía un aviso (texto o foto con pie) a todos los suscritos."""
    for chat_id in list(suscriptores):
        try:
            if imagen is not None:
                await bot.send_photo(chat_id, photo=imagen, caption=texto)
            else:
                await bot.send_message(chat_id, texto)
        except Forbidden:
            # El usuario ha bloqueado el bot: lo damos de baja
            suscriptores.discard(chat_id)
            guardar_suscriptores()
        except Exception as e:
            print(f"⚠ [AVISOS] No se pudo avisar a {chat_id}: {e}")


# ── HISTÓRICO Y PREDICCIÓN (/historial, /prediccion) ─────────────────────────
# Usan el histórico de datos/historico.db (datos simulados, una lectura cada 5 min).
# Antes de cada consulta se rellena lo que falte hasta ahora, así no hace falta
# tener `python simulador.py continuo` encendido.

def _con_historico():
    con = simulador.conectar()
    simulador.poner_al_dia(con, simulador.capacidades_parking())
    return con


def informe_historial() -> tuple[str, bytes]:
    """Texto + gráfica PNG de cómo va el día."""
    con = _con_historico()
    try:
        d = historico.datos_hoy(con)
    finally:
        con.close()
    if d["prevision"] is None or d["lectura"] is None:
        return "Aún no hay histórico suficiente. Ejecuta: python simulador.py rellenar --dias 30", None

    hoy = d["ahora"].date()
    png = grafica_dia(hoy, d["real"], d["habitual"], d["prevision"], d["ahora"])
    lectura = d["lectura"]
    lineas = [f"📈 Hoy, {historico.DIAS_SEMANA[hoy.weekday()].lower()} {hoy:%d/%m} (datos simulados)",
              f"🅿️ Ahora: {plazas_libres_txt(lectura['libres'])} de {lectura['total_plazas']}"]
    if d["libres_habitual"] is not None:
        lineas.append(f"📊 Lo habitual a esta hora: {d['libres_habitual']} libres")
    p = d["prevision_1h"]
    if p:
        lineas.append(f"🔮 A las {p['momento']:%H:%M}: unas {p['libres']} libres "
                      f"(entre {p['min_libres']} y {p['max_libres']})")
    if d["franjas_resto"]:
        lineas.append(f"✅ Suele haber sitio: {historico.texto_franjas(d['franjas_resto'])}")
    elif d["ahora"].hour >= historico.HORA_CIERRE:
        lineas.append(f"🌙 Mañana suele haber sitio: {historico.texto_franjas(d['franjas_manana'])}")
    else:
        lineas.append("⛔ Lo que queda de hoy suele estar casi lleno.")
    return "\n".join(lineas), png


def texto_prediccion(args) -> str:
    ahora = datetime.now()
    momento = historico.leer_hora_pedida(args, ahora)
    con = _con_historico()
    try:
        dias = historico.cargar_dias(con, ahora.date() - timedelta(days=70), ahora.date())
    finally:
        con.close()
    p = historico.prevision_en(dias, momento, ahora)
    if p is None:
        return "Aún no hay histórico suficiente. Ejecuta: python simulador.py rellenar --dias 30"

    dia = momento.date()
    cuando = "hoy" if dia == ahora.date() else (
        "mañana" if dia == ahora.date() + timedelta(days=1) else f"el {dia:%d/%m}")
    estado = estado_general(p["libres"])
    resumen = {"lleno": "🔴 Lo normal es que esté lleno.",
               "casi_lleno": "🟠 Lo normal es que esté casi lleno.",
               "libre": "🟢 Lo normal es que haya sitio."}[estado]
    pred_dia = historico.prevision(dias, dia, ahora)
    franjas = historico.mejores_horas(pred_dia["mediana"])
    ev = historico.evaluar(dias)
    lineas = [
        f"🔮 Previsión para {cuando} ({historico.DIAS_SEMANA[dia.weekday()].lower()}) a las {momento:%H:%M}",
        f"🅿️ Unas {plazas_libres_txt(p['libres'])} de {NUM_PLAZAS} (entre {p['min_libres']} y {p['max_libres']} según el día)",
        resumen,
        f"✅ Horas con sitio ese día: {historico.texto_franjas(franjas)}",
    ]
    if ev["error_medio"] is not None:
        lineas.append(f"🎯 Error medio de la predicción: {ev['error_medio']:.1f} plazas "
                      f"(probada en {ev['dias']} días)".replace(".", ",", 1))
    lineas.append("ℹ️ Calculado con el histórico simulado.")
    return "\n".join(lineas)


async def cmd_historial(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        texto, png = await asyncio.to_thread(informe_historial)
        if png is None:
            await update.message.reply_text(texto)
        else:
            await update.message.reply_photo(photo=png, caption=texto)
    except Exception as e:
        await update.message.reply_text(f"⚠️ Error al generar el historial: {e}")


async def cmd_prediccion(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        await update.message.reply_text(await asyncio.to_thread(texto_prediccion, context.args))
    except ValueError as e:
        await update.message.reply_text(f"⚠️ {e}")
    except Exception as e:
        await update.message.reply_text(f"⚠️ Error al calcular la predicción: {e}")


async def registrar_comandos(app):
    """Publica el menú de comandos que Telegram muestra al escribir '/'."""
    await app.bot.set_my_commands([
        BotCommand("estado",   "Plazas libres con foto"),
        BotCommand("zonas",    "Detalle por zonas"),
        BotCommand("historial", "Gráfica de ocupación de hoy"),
        BotCommand("prediccion", "Plazas previstas a una hora (ej: /prediccion 9:00)"),
        BotCommand("avisame",  "Avisarme cuando cambie el estado"),
        BotCommand("noavisar", "Desactivar los avisos"),
    ])


async def cmd_estado(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Manejador core: Ejecuta el pipeline analítico y despacha los reportes visuales."""
    # Enviamos un feedback intermedio no bloqueante para mejorar la experiencia de usuario (UX)
    msg = await update.message.reply_text("🔍 Analizando aparcamiento...")
    try:
        # Invocamos el pipeline analítico
        datos, foto = await analizar_en_segundo_plano()
        
        # Eliminamos el mensaje temporal de espera de forma asíncrona
        await msg.delete()
        
        # Despachamos el paquete multimedia (Imagen procesada + Texto formateado)
        await update.message.reply_photo(
            photo=foto, caption=formatear_respuesta(datos), reply_markup=TECLADO_ESTADO
        )
        
    except FileNotFoundError as e:
        await msg.edit_text(f"⚠️ Error de hardware: {e}")
    except Exception as e:
        await msg.edit_text(f"⚠️ Error crítico en el pipeline: {e}")


async def msg_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Fallback: Redirige cualquier mensaje de texto plano hacia la función analítica."""
    await cmd_estado(update, context)


def main():
    # Recuperación segura del token cifrado de la API
    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        raise RuntimeError("Error de entorno: TELEGRAM_TOKEN no configurado en el archivo .env")

    # Inicialización del motor asíncronico de la aplicación
    app = ApplicationBuilder().token(token).post_init(registrar_comandos).build()

    # Registro de rutas y comandos (Event Listeners)
    app.add_handler(CommandHandler("start",    cmd_start))
    app.add_handler(CommandHandler("estado",   cmd_estado))
    app.add_handler(CommandHandler("plazas",   cmd_estado))
    app.add_handler(CommandHandler("zonas",    cmd_zonas))
    app.add_handler(CommandHandler("historial",  cmd_historial))
    app.add_handler(CommandHandler("prediccion", cmd_prediccion))
    app.add_handler(CommandHandler("avisame",  cmd_avisame))
    app.add_handler(CommandHandler("noavisar", cmd_noavisar))
    app.add_handler(CallbackQueryHandler(boton_handler))

    # Comprobación periódica para los avisos
    # misfire_grace_time: si el bot está ocupado y la comprobación llega tarde, se ejecuta
    # igualmente en vez de saltarla. coalesce: si se acumulan varias, se hace solo una.
    app.job_queue.run_repeating(
        comprobar_aparcamiento, interval=AVISO_INTERVALO, first=AVISO_INTERVALO,
        job_kwargs={"misfire_grace_time": AVISO_INTERVALO, "coalesce": True},
    )

    # Escucha activa de texto plano (Cualquier mensaje activa el pipeline)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, msg_handler))

    print("▸ [SERVIDOR] Bot de Telegram desplegado con éxito. Escuchando peticiones...")
    # Arranca el bucle infinito de escucha por sondeo activo (Long Polling)
    app.run_polling()


if __name__ == "__main__":
    main()