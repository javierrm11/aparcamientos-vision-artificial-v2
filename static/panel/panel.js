// Panel web del aparcamiento: pide los datos a la API de panel_web.py y pinta
// cada pieza de la página (por id). Se refresca solo cada minuto.
// Todo el texto que viene de la API se inserta con textContent (nunca innerHTML).

(() => {
  const estado = { resumen: null, dia: null, mapa: null };
  const DIAS_CORTOS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];
  let grafica = null;

  const $ = (sel) => document.querySelector(sel);
  const css = (v, nodo = document.body) => getComputedStyle(nodo).getPropertyValue(v).trim();

  function el(tag, clase, texto) {
    const e = document.createElement(tag);
    if (clase) e.className = clase;
    if (texto !== undefined && texto !== null) e.textContent = texto;
    return e;
  }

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
  const coma = (n, dec = 1) => n.toFixed(dec).replace(".", ",");

  // Nivel del aparcamiento según las plazas libres (mismo criterio que el bot)
  function nivel(libres, casiLleno = 5) {
    if (libres <= 0) return { clave: "lleno", texto: "Lleno" };
    if (libres <= casiLleno) return { clave: "casi", texto: "Casi lleno" };
    return { clave: "sitio", texto: "Hay sitio" };
  }

  function textoFranjas(franjas) {
    if (!franjas || !franjas.length) return "ninguna franja con sitio asegurado";
    return franjas.map((f) => `${f.inicio}–${f.fin}`).join(", ");
  }

  function poner(sel, texto) {
    const nodo = $(sel);
    if (nodo) nodo.textContent = texto;
  }

  // ── Resumen ────────────────────────────────────────────────────────────────
  function pintarResumen(r) {
    const l = r.lectura;
    const hora = new Date(r.ahora).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
    poner("#actualizado", l ? `Última lectura ${l.timestamp.slice(11, 16)} · actualizado ${hora}` : "Sin datos");
    if (!l) return;
    const n = nivel(l.libres, r.casi_lleno);
    document.body.dataset.nivel = n.clave;
    poner("#libres", l.libres);
    poner("#total", l.total_plazas);
    poner("#ocupadas", l.ocupadas);
    const est = $("#estado");
    if (est) { est.textContent = n.texto; est.dataset.nivel = n.clave; }
    poner("#habitual", r.libres_habitual ?? "–");
    const p = r.prevision_1h;
    poner("#prevision", p ? p.libres : "–");
    poner("#prevision-hora", p ? p.momento : "");
    poner("#prevision-detalle", p ? `a las ${p.momento} · entre ${p.min_libres} y ${p.max_libres}` : "");
    poner("#mal", l.mal_aparcados);
    document.body.dataset.malAparcados = l.mal_aparcados > 0 ? "si" : "no";
    const ev = r.evaluacion;
    poner("#error", ev.error_medio == null ? "–" : `±${coma(ev.error_medio)}`);
    poner("#error-detalle", ev.error_medio == null ? "Aún sin días para probarla"
      : `${coma(ev.acierto_2)} % de aciertos (±2) en ${ev.dias} días`);

    const despuesCierre = new Date(r.ahora).getHours() >= 22;
    const franjas = r.franjas_resto.length ? r.franjas_resto : (despuesCierre ? r.franjas_manana : []);
    poner("#mejores-horas", r.franjas_resto.length
      ? `Lo que queda de hoy: ${textoFranjas(r.franjas_resto)}`
      : despuesCierre ? `Mañana: ${textoFranjas(r.franjas_manana)}` : "Lo que queda de hoy suele estar casi lleno");
    poner("#siguiente-franja", franjas.length ? franjas[0].inicio : "—");

    if ($("#zonas")) pintarZonas(l.zonas);
  }

  function pintarZonas(zonas) {
    $("#zonas").replaceChildren(...zonas.map((z) => {
      const fila = el("div", "zona");
      const pista = el("div", "zona-pista");
      const relleno = el("div", "zona-relleno");
      relleno.style.width = `${Math.min(100, (z.coches_dentro / z.capacidad) * 100)}%`;
      pista.append(relleno);
      pista.setAttribute("role", "meter");
      pista.setAttribute("aria-valuemin", "0");
      pista.setAttribute("aria-valuemax", String(z.capacidad));
      pista.setAttribute("aria-valuenow", String(z.coches_dentro));
      pista.setAttribute("aria-label", `Zona ${z.id}: ${z.coches_dentro} de ${z.capacidad} ocupadas`);
      const libres = z.capacidad - z.coches_dentro;
      fila.append(
        el("span", "zona-nombre", `Zona ${z.id}`), pista,
        el("span", "zona-valor", libres === 0 ? "completa" : `${libres} libre${libres === 1 ? "" : "s"}`),
      );
      return fila;
    }));
  }

  // ── Gráfica del día ────────────────────────────────────────────────────────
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
    const serie = css("--serie");
    const conjuntos = [];
    const hayReal = d.real && d.real.some((v) => v !== null);
    if (d.prevision) {
      conjuntos.push(
        { label: "p90", data: d.prevision.p90, borderWidth: 0, fill: false, banda: true },
        { label: "Margen (días buenos/malos)", data: d.prevision.p10, borderWidth: 0, fill: "-1",
          backgroundColor: css("--serie-banda"), banda: true },
      );
    }
    // En un día futuro la previsión ES lo habitual: no se repite la línea
    if (d.habitual && (hayReal || !d.prevision)) {
      conjuntos.push({ label: "Lo habitual", data: d.habitual, borderColor: css("--referencia"), borderWidth: 1.5 });
    }
    if (d.prevision) {
      conjuntos.push({ label: "Previsión", data: d.prevision.mediana, borderColor: serie, borderWidth: 2, borderDash: [5, 4] });
    }
    if (hayReal) conjuntos.push({ label: "Ocupación", data: d.real, borderColor: serie, borderWidth: 2.5 });
    for (const c of conjuntos) {
      Object.assign(c, { pointRadius: 0, pointHoverRadius: c.banda ? 0 : 4, tension: 0, spanGaps: false,
        pointBackgroundColor: c.borderColor });
    }
    return conjuntos;
  }

  function pintarGrafica(d) {
    const lienzo = $("#grafica-dia");
    if (!lienzo || !window.Chart) return;
    const tinta = css("--tinta-suave");
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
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
            ticks: { color: tinta, autoSkip: false, maxRotation: 0,
              callback(v, i) { const paso = this.chart.width < 520 ? 72 : 36; return i % paso === 0 ? d.horas[i] : ""; } },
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
                let texto = `${Math.round(item.raw)} ocupadas · ${item.dataset.label}`;
                if (item.dataset.label === "Previsión" && d.prevision) {
                  texto += ` (${Math.round(d.prevision.p10[item.dataIndex])}–${Math.round(d.prevision.p90[item.dataIndex])})`;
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
    grafica = new Chart(lienzo, config);
  }

  function pintarDia(d) {
    pintarGrafica(d);
    poner("#titulo-dia", d.titulo);
    poner("#subtitulo-dia", `${d.lectivo ? "Día lectivo" : "Día no lectivo"} · datos simulados, una lectura cada 5 minutos`);
    poner("#franjas-dia", textoFranjas(d.franjas));
    const tabla = $("#tabla-dia");
    if (tabla) {
      const fmt = (v) => (v === null || v === undefined ? "–" : String(Math.round(v)));
      const filas = [];
      for (let i = 0; i < d.horas.length; i += 12) {
        const tr = el("tr");
        tr.append(el("td", null, d.horas[i]), el("td", null, fmt(d.real && d.real[i])),
          el("td", null, fmt(d.habitual && d.habitual[i])), el("td", null, fmt(d.prevision && d.prevision.mediana[i])));
        filas.push(tr);
      }
      tabla.replaceChildren(...filas);
    }
  }

  let fechaElegida = (() => {
    const f = new URLSearchParams(location.search).get("fecha");
    return /^\d{4}-\d{2}-\d{2}$/.test(f || "") ? f : isoLocal(new Date());
  })();

  async function cargarDia(fecha) {
    fechaElegida = fecha;
    const entrada = $("#fecha");
    if (entrada) entrada.value = fecha;
    const hoy = isoLocal(new Date());
    document.querySelectorAll("[data-desplazamiento]").forEach((b) => {
      b.setAttribute("aria-pressed", String(sumarDias(hoy, Number(b.dataset.desplazamiento)) === fecha));
    });
    const caja = $("#grafica-dia") && $("#grafica-dia").parentElement;
    if (caja) caja.classList.add("cargando");      // mantiene la gráfica anterior mientras carga
    try {
      estado.dia = await pedir(`/api/dia?fecha=${fecha}`);
      pintarDia(estado.dia);
    } finally {
      if (caja) caja.classList.remove("cargando");
    }
  }

  // ── Mapa de calor estándar ─────────────────────────────────────────────────
  const tooltip = () => $("#tooltip");
  function mostrarTooltip(x, y, valor, etiqueta) {
    const t = tooltip();
    if (!t) return;
    t.replaceChildren(el("strong", null, valor), document.createTextNode(" " + etiqueta));
    t.hidden = false;
    t.style.left = `${Math.min(x + 14, window.innerWidth - t.offsetWidth - 8)}px`;
    t.style.top = `${Math.max(8, y - t.offsetHeight - 10)}px`;
  }
  function ocultarTooltip() { const t = tooltip(); if (t) t.hidden = true; }

  function pasoCalor(pct) {
    if (pct === null) return "--calor-vacio";
    return `--calor-${Math.min(6, Math.floor(pct / (100 / 7)))}`;
  }

  function celdaCalor(pct, etiquetaTexto) {
    const celda = el("span", "celda");
    celda.style.background = css(pasoCalor(pct));
    const valor = pct === null ? "sin datos" : `${Math.round(pct)} %`;
    celda.tabIndex = 0;
    celda.setAttribute("role", "cell");
    celda.setAttribute("aria-label", `${etiquetaTexto}: ${valor} ocupado`);
    celda.addEventListener("pointermove", (e) => mostrarTooltip(e.clientX, e.clientY, valor, `ocupado · ${etiquetaTexto}`));
    celda.addEventListener("pointerleave", ocultarTooltip);
    celda.addEventListener("focus", () => {
      const r = celda.getBoundingClientRect();
      mostrarTooltip(r.right, r.top, valor, `ocupado · ${etiquetaTexto}`);
    });
    celda.addEventListener("blur", ocultarTooltip);
    return celda;
  }

  function pintarMapa(m) {
    const caja = $("#mapa-calor");
    if (!caja) return;
    const nodos = [el("span")];
    for (let h = 0; h < 24; h++) nodos.push(el("span", "etiqueta-hora", h % 3 === 0 ? String(h) : ""));
    m.valores.forEach((fila, d) => {
      const etiqueta = el("span", "etiqueta-dia", DIAS_CORTOS[d]);
      etiqueta.setAttribute("role", "rowheader");
      nodos.push(etiqueta);
      fila.forEach((pct, h) => nodos.push(celdaCalor(pct, `${m.dias[d]} ${String(h).padStart(2, "0")}:00`)));
    });
    caja.replaceChildren(...nodos);
    poner("#subtitulo-calor", `Media de las últimas ${m.semanas} semanas · datos simulados`);
  }

  async function cargarMapa() {
    estado.mapa = await pedir("/api/mapa_calor?semanas=4");
    pintarMapa(estado.mapa);
  }

  // ── Foto ───────────────────────────────────────────────────────────────────
  async function cargarFoto() {
    const img = $("#foto");
    if (!img) return;
    const r = await fetch(`/foto?t=${Date.now()}`);
    if (!r.ok) return;
    const blob = await r.blob();
    if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src);
    img.src = URL.createObjectURL(blob);
    const fecha = new Date(r.headers.get("X-Foto-Fecha"));
    const cuando = fecha.toLocaleString("es-ES", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    const ejemplo = r.headers.get("X-Foto-Ejemplo") === "1";
    poner("#foto-detalle", ejemplo ? "Foto de ejemplo: aquí saldrá la última que analice el bot con /estado"
      : `Foto real de la cámara analizada por YOLO · ${cuando}`);
  }

  async function cargarResumen() {
    estado.resumen = await pedir("/api/resumen");
    pintarResumen(estado.resumen);
  }

  // ── Arranque ───────────────────────────────────────────────────────────────
  function enlazarControles() {
    document.querySelectorAll("[data-desplazamiento]").forEach((b) => {
      b.addEventListener("click", () => cargarDia(sumarDias(isoLocal(new Date()), Number(b.dataset.desplazamiento))));
    });
    const entrada = $("#fecha");
    if (entrada) entrada.addEventListener("change", (e) => e.target.value && cargarDia(e.target.value));
  }

  function repintar() {
    if (estado.dia) pintarDia(estado.dia);
    if (estado.mapa) pintarMapa(estado.mapa);
  }

  async function refrescar() {
    const tareas = [cargarResumen(), cargarFoto()];
    if (fechaElegida === isoLocal(new Date())) tareas.push(cargarDia(fechaElegida));
    await Promise.allSettled(tareas);
  }

  document.addEventListener("DOMContentLoaded", () => {
    enlazarControles();
    Promise.allSettled([cargarResumen(), cargarDia(fechaElegida), cargarMapa(), cargarFoto()]);
    setInterval(refrescar, 60_000);   // las lecturas cambian cada 5 minutos; se mira cada minuto
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", repintar);
  });
})();
