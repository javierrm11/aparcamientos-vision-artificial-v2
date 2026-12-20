// Panel del aparcamiento: pide los datos a la API de panel_web.py y los pinta.
// Todo el texto que viene de la API se inserta con textContent (nunca innerHTML).

const $ = (sel) => document.querySelector(sel);
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const DIAS_CORTOS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];

let grafica = null;
let datosDia = null;
// Se puede abrir un día concreto con ?fecha=AAAA-MM-DD
const fechaUrl = new URLSearchParams(location.search).get("fecha");
let fechaElegida = /^\d{4}-\d{2}-\d{2}$/.test(fechaUrl || "") ? fechaUrl : isoLocal(new Date());

function isoLocal(d) {
  const z = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}`;
}

function sumarDias(iso, n) {
  const [a, m, d] = iso.split("-").map(Number);
  return isoLocal(new Date(a, m - 1, d + n));
}

async function pedir(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

function el(tag, clase, texto) {
  const e = document.createElement(tag);
  if (clase) e.className = clase;
  if (texto !== undefined) e.textContent = texto;
  return e;
}

function textoFranjas(franjas) {
  if (!franjas || !franjas.length) return "ninguna franja con sitio asegurado";
  return franjas.map((f) => `${f.inicio}–${f.fin}`).join(", ");
}

// ── Tooltip compartido (mapa de calor) ───────────────────────────────────────
const tooltip = $("#tooltip");
function mostrarTooltip(evento, valor, etiqueta) {
  tooltip.replaceChildren(el("strong", null, valor), document.createTextNode(" " + etiqueta));
  tooltip.hidden = false;
  const x = Math.min(evento.clientX + 14, window.innerWidth - tooltip.offsetWidth - 8);
  tooltip.style.left = `${x}px`;
  tooltip.style.top = `${evento.clientY - tooltip.offsetHeight - 10}px`;
}
function ocultarTooltip() { tooltip.hidden = true; }

// ── Resumen (indicadores, zonas, mejores horas) ──────────────────────────────
async function cargarResumen() {
  const r = await pedir("/api/resumen");
  const l = r.lectura;
  const hora = new Date(r.ahora).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  $("#actualizado").textContent = l ? `última lectura ${l.timestamp.slice(11, 16)} · actualizado ${hora}` : "sin datos";
  if (!l) return;

  $("#libres").textContent = l.libres;
  $("#total").textContent = l.total_plazas;
  const estado = $("#estado");
  const [color, texto] = l.libres === 0 ? ["--critico", "Lleno"]
    : l.libres <= r.casi_lleno ? ["--aviso", "Casi lleno"] : ["--bueno", "Hay sitio"];
  const punto = el("span", "punto");
  punto.style.background = css(color);
  estado.replaceChildren(punto, document.createTextNode(texto));

  $("#habitual").textContent = r.libres_habitual ?? "–";
  const p = r.prevision_1h;
  $("#prevision").textContent = p ? p.libres : "–";
  $("#prevision-detalle").textContent = p ? `a las ${p.momento} · entre ${p.min_libres} y ${p.max_libres}` : "";
  $("#mal").textContent = l.mal_aparcados;

  const ev = r.evaluacion;
  $("#error").textContent = ev.error_medio == null ? "–" : `±${ev.error_medio.toFixed(1).replace(".", ",")}`;
  $("#error-detalle").textContent = ev.error_medio == null ? "aún sin días para probarla"
    : `${String(ev.acierto_2).replace(".", ",")} % de aciertos (±2) en ${ev.dias} días`;

  const zonas = $("#zonas");
  zonas.replaceChildren(...l.zonas.map((z) => {
    const fila = el("div", "zona-fila");
    const pista = el("div", "pista");
    const relleno = el("div", "relleno");
    relleno.style.width = `${Math.min(100, (z.coches_dentro / z.capacidad) * 100)}%`;
    pista.append(relleno);
    pista.setAttribute("role", "meter");
    pista.setAttribute("aria-valuemin", "0");
    pista.setAttribute("aria-valuemax", String(z.capacidad));
    pista.setAttribute("aria-valuenow", String(z.coches_dentro));
    pista.setAttribute("aria-label", `Zona ${z.id}`);
    fila.append(el("span", "nombre", `Zona ${z.id}`), pista, el("span", "valor", `${z.coches_dentro}/${z.capacidad}`));
    return fila;
  }));

  const mejores = $("#mejores-horas");
  const despuesCierre = new Date(r.ahora).getHours() >= 22;
  mejores.textContent = r.franjas_resto.length
    ? `Lo que queda de hoy: ${textoFranjas(r.franjas_resto)}.`
    : despuesCierre ? `Mañana: ${textoFranjas(r.franjas_manana)}.` : "Lo que queda de hoy suele estar casi lleno.";
}

// ── Gráfica del día ──────────────────────────────────────────────────────────
const lineaVertical = {
  id: "lineaVertical",
  afterDraw(chart) {
    const activos = chart.tooltip && chart.tooltip.getActiveElements();
    if (!activos || !activos.length) return;
    const x = activos[0].element.x;
    const { top, bottom } = chart.chartArea;
    const ctx = chart.ctx;
    ctx.save();
    ctx.strokeStyle = css("--eje");
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, top);
    ctx.lineTo(x, bottom);
    ctx.stroke();
    ctx.restore();
  },
};

function conjuntosDia(d) {
  const azul = css("--serie-1");
  const conjuntos = [];
  if (d.prevision) {
    conjuntos.push(
      { label: "p90", data: d.prevision.p90, borderWidth: 0, pointRadius: 0, fill: false, banda: true },
      { label: "Margen (días buenos/malos)", data: d.prevision.p10, borderWidth: 0, pointRadius: 0,
        fill: "-1", backgroundColor: css("--banda"), pointStyle: "rect", banda: true },
    );
  }
  // En un día futuro la previsión ES lo habitual (no hay lecturas para corregirla): no se repite
  const hayReal = d.real && d.real.some((v) => v !== null);
  if (d.habitual && (hayReal || !d.prevision)) {
    conjuntos.push({ label: "Lo habitual", data: d.habitual, borderColor: css("--gris"), borderWidth: 1.5 });
  }
  if (d.prevision) {
    conjuntos.push({ label: "Previsión", data: d.prevision.mediana, borderColor: azul, borderWidth: 2, borderDash: [5, 4] });
  }
  if (hayReal) {
    conjuntos.push({ label: "Ocupación", data: d.real, borderColor: azul, borderWidth: 2 });
  }
  for (const c of conjuntos) {
    Object.assign(c, { pointRadius: 0, pointHoverRadius: c.banda ? 0 : 4, tension: 0, spanGaps: false });
  }
  return conjuntos;
}

function pintarDia(d) {
  datosDia = d;
  const tinta = css("--tinta-suave");
  const config = {
    type: "line",
    data: { labels: d.horas, datasets: conjuntosDia(d) },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: {
          grid: { display: false },
          border: { color: css("--eje") },
          ticks: {
            color: tinta, autoSkip: false, maxRotation: 0,
            callback: (valor, i) => (i % 36 === 0 ? d.horas[i] : ""),
          },
        },
        y: {
          min: 0, max: d.total,
          grid: { color: css("--rejilla") },
          border: { display: false },
          ticks: { color: tinta, stepSize: 5 },
          title: { display: true, text: "Plazas ocupadas", color: tinta },
        },
      },
      plugins: {
        legend: {
          position: "top", align: "end",
          labels: {
            color: tinta, usePointStyle: true, pointStyle: "line", boxWidth: 24,
            filter: (item) => item.text !== "p90",
            // La banda no tiene borde: su muestra en la leyenda es un rectángulo relleno
            generateLabels: (chart) => Chart.defaults.plugins.legend.labels.generateLabels(chart).map((item) => {
              const ds = chart.data.datasets[item.datasetIndex];
              return ds.banda ? { ...item, pointStyle: "rect", fillStyle: ds.backgroundColor,
                                  strokeStyle: ds.backgroundColor, lineWidth: 1 } : item;
            }),
          },
        },
        tooltip: {
          backgroundColor: css("--superficie"), titleColor: css("--tinta"), bodyColor: css("--tinta"),
          borderColor: css("--borde"), borderWidth: 1, padding: 10, usePointStyle: true,
          filter: (item) => !item.dataset.banda && item.raw !== null,
          callbacks: {
            label: (item) => {
              const v = Math.round(item.raw);
              let texto = `${v} ocupadas · ${item.dataset.label}`;
              if (item.dataset.label === "Previsión" && d.prevision) {
                const lo = Math.round(d.prevision.p10[item.dataIndex]);
                const hi = Math.round(d.prevision.p90[item.dataIndex]);
                texto += ` (${lo}–${hi})`;
              }
              return texto;
            },
          },
        },
      },
    },
    plugins: [lineaVertical],
  };
  if (grafica) grafica.destroy();
  grafica = new Chart($("#grafica-dia"), config);

  $("#titulo-dia").textContent = d.titulo;
  $("#subtitulo-dia").textContent = `${d.lectivo ? "Día lectivo" : "Día no lectivo"} · datos simulados, una lectura cada 5 minutos`;
  const franjas = $("#franjas-dia");
  franjas.replaceChildren(el("strong", null, "Suele haber sitio: "), document.createTextNode(textoFranjas(d.franjas)));
  pintarTablaDia(d);
}

function pintarTablaDia(d) {
  const filas = [];
  const fmt = (v) => (v === null || v === undefined ? "–" : String(Math.round(v)));
  for (let i = 0; i < d.horas.length; i += 12) {
    const tr = el("tr");
    tr.append(
      el("td", null, d.horas[i]),
      el("td", null, fmt(d.real && d.real[i])),
      el("td", null, fmt(d.habitual && d.habitual[i])),
      el("td", null, fmt(d.prevision && d.prevision.mediana[i])),
    );
    filas.push(tr);
  }
  $("#tabla-dia").replaceChildren(...filas);
}

async function cargarDia(fecha) {
  fechaElegida = fecha;
  $("#fecha").value = fecha;
  const hoy = isoLocal(new Date());
  document.querySelectorAll(".segmentos button").forEach((b) => {
    const marcado = sumarDias(hoy, Number(b.dataset.desplazamiento)) === fecha;
    b.setAttribute("aria-pressed", String(marcado));
  });
  const caja = $(".grafica-caja");
  caja.classList.add("cargando");          // mantiene la gráfica anterior mientras carga
  try {
    pintarDia(await pedir(`/api/dia?fecha=${fecha}`));
  } finally {
    caja.classList.remove("cargando");
  }
}

// ── Mapa de calor ────────────────────────────────────────────────────────────
function pasoCalor(pct) {
  if (pct === null) return "--calor-vacio";
  return `--calor-${Math.min(6, Math.floor(pct / (100 / 7)))}`;
}

async function cargarMapaCalor() {
  const m = await pedir("/api/mapa_calor?semanas=4");
  const caja = $("#mapa-calor");
  const nodos = [el("span")];
  for (let h = 0; h < 24; h++) nodos.push(el("span", "etiqueta-hora", h % 3 === 0 ? String(h) : ""));
  m.valores.forEach((fila, d) => {
    const etiqueta = el("span", "etiqueta-dia", DIAS_CORTOS[d]);
    etiqueta.setAttribute("role", "rowheader");
    nodos.push(etiqueta);
    fila.forEach((pct, h) => {
      const celda = el("span", "celda");
      celda.style.background = css(pasoCalor(pct));
      const valor = pct === null ? "sin datos" : `${Math.round(pct)} %`;
      const etiquetaTexto = `${m.dias[d]} ${String(h).padStart(2, "0")}:00`;
      celda.tabIndex = 0;
      celda.setAttribute("role", "cell");
      celda.setAttribute("aria-label", `${etiquetaTexto}: ${valor} ocupado`);
      celda.addEventListener("pointermove", (e) => mostrarTooltip(e, valor, `ocupado · ${etiquetaTexto}`));
      celda.addEventListener("pointerleave", ocultarTooltip);
      celda.addEventListener("focus", () => {
        const r = celda.getBoundingClientRect();
        mostrarTooltip({ clientX: r.right, clientY: r.top }, valor, `ocupado · ${etiquetaTexto}`);
      });
      celda.addEventListener("blur", ocultarTooltip);
      nodos.push(celda);
    });
  });
  caja.replaceChildren(...nodos);
  $("#subtitulo-calor").textContent = `media de las últimas ${m.semanas} semanas · datos simulados`;
}

// ── Foto ─────────────────────────────────────────────────────────────────────
async function cargarFoto() {
  const r = await fetch(`/foto?t=${Date.now()}`);
  if (!r.ok) return;
  const blob = await r.blob();
  const img = $("#foto");
  if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src);
  img.src = URL.createObjectURL(blob);
  const fecha = new Date(r.headers.get("X-Foto-Fecha"));
  const cuando = fecha.toLocaleString("es-ES", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  $("#foto-detalle").textContent = r.headers.get("X-Foto-Ejemplo") === "1"
    ? "foto de ejemplo: aparecerá la última que analice el bot con /estado"
    : `foto real de la cámara analizada por el bot · ${cuando}`;
}

// ── Arranque y refresco ──────────────────────────────────────────────────────
document.querySelectorAll(".segmentos button").forEach((b) => {
  b.addEventListener("click", () => cargarDia(sumarDias(isoLocal(new Date()), Number(b.dataset.desplazamiento))));
});
$("#fecha").addEventListener("change", (e) => e.target.value && cargarDia(e.target.value));

async function refrescar() {
  const tareas = [cargarResumen(), cargarFoto()];
  if (fechaElegida === isoLocal(new Date())) tareas.push(cargarDia(fechaElegida));
  await Promise.allSettled(tareas);
}

// Si cambia el modo claro/oscuro del sistema, se repinta con los colores nuevos
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if (datosDia) pintarDia(datosDia);
  cargarMapaCalor();
  cargarResumen();
});

Promise.allSettled([cargarResumen(), cargarDia(fechaElegida), cargarMapaCalor(), cargarFoto()]);
setInterval(refrescar, 60_000);   // los datos cambian cada 5 minutos; se mira cada minuto
