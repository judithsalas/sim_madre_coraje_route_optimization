"use strict";

/* Front de «Recogida en Jerez». No calcula nada: pinta lo que Python dejó en datos.js.
   Dos vistas: la delegada (los dos vehículos, el mapa y los análisis) y el conductor
   (su hoja de ruta, pensada para el móvil, con el parte de recogida). */

(function () {
  const D = window.DATOS;
  const $ = (s, el = document) => el.querySelector(s);
  if (!D) {
    $("#sin-datos").hidden = false;
    return;
  }

  // ---------------------------------------------------------------- Formato

  function num(x, dec = 0) {
    if (x === null || x === undefined || Number.isNaN(x)) return "—";
    const fijo = Math.abs(x).toFixed(dec);
    const [entero, decimales] = fijo.split(".");
    const miles = entero.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    const signo = x < 0 && Number(fijo) !== 0 ? "−" : "";
    return signo + miles + (decimales ? "," + decimales : "");
  }
  const euros = (x, dec = 0) => `${num(x, dec)} €`;
  const esc = (s) =>
    String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const cuantos = (n, uno, varios) => `${num(n)} ${n === 1 ? uno : varios}`;
  const lista = (cosas) =>
    cosas.length <= 1 ? cosas.join("") : `${cosas.slice(0, -1).join(", ")} y ${cosas[cosas.length - 1]}`;

  const BANDAS = [
    { desde: 95, clave: "lleno", nombre: "Lleno", rango: "95 % o más" },
    { desde: 80, clave: "alto", nombre: "Alto", rango: "80–95 %" },
    { desde: 50, clave: "medio", nombre: "Medio", rango: "50–80 %" },
    { desde: 0, clave: "bajo", nombre: "Bajo", rango: "menos del 50 %" },
  ];
  const banda = (nivel) => BANDAS.find((b) => nivel >= b.desde);
  const ESTADOS = ["casi vacío", "medio", "lleno", "desbordado"];
  const MESES = {
    ene: "enero", feb: "febrero", mar: "marzo", abr: "abril", may: "mayo", jun: "junio",
    jul: "julio", ago: "agosto", sep: "septiembre", oct: "octubre", nov: "noviembre", dic: "diciembre",
  };
  const ESCENARIOS = { sensores: "1, con sensores", historico: "2, sin sensores" };
  const PESTANAS = {
    plan: "Plan del día",
    modelo: "Modelo de llenado",
    sensores: "Sensores sí o no",
    diagnostico: "Rutas fijas",
  };
  const residuos = D.parametros.residuos;
  const vehiculo = (codigo) => `${residuos[codigo].vehiculo} de ${residuos[codigo].nombre.toLowerCase()}`;

  // ---------------------------------------------------------------- Estado y dirección

  const url = new URLSearchParams(location.search);
  const estado = {
    vista: url.get("vista") === "conductor" ? "conductor" : "delegada",
    // Quien abre directamente la hoja del conductor ve la política recomendada: sin sensores.
    escenario: url.get("escenario") in D.escenarios ? url.get("escenario") : url.get("vista") === "conductor" ? "historico" : "sensores",
    residuo: url.get("residuo") in residuos ? url.get("residuo") : Object.keys(residuos)[0],
    pestana: url.get("pestana") in PESTANAS ? url.get("pestana") : "plan",
  };

  function direccion(cambios = {}) {
    const e = { ...estado, ...cambios };
    const p = new URLSearchParams({ vista: e.vista, residuo: e.residuo, escenario: e.escenario });
    if (e.vista === "delegada" && e.pestana !== "plan") p.set("pestana", e.pestana);
    return "?" + p;
  }

  const planDe = (escenario, residuo) => D.planes[escenario][residuo];

  /** Las paradas del plan en orden, cada una con los datos de su contenedor. */
  function paradasDe(plan) {
    const porId = Object.fromEntries(plan.contenedores.map((c) => [c.id, c]));
    let orden = 0;
    return plan.viajes.flatMap((v) =>
      v.paradas.map((p) => ({ ...porId[p.id], orden: ++orden, viaje: v.numero, llegada: p.llegada, kg: p.kg })),
    );
  }

  // ---------------------------------------------------------------- Piezas comunes

  function tabla(columnas, filas, { claseFila = () => "" } = {}) {
    const celda = (col, fila) => {
      const valor = typeof col.valor === "function" ? col.valor(fila) : fila[col.valor];
      return `<td class="${col.n ? "n" : ""} ${col.junto ? "junto" : ""}">${valor ?? ""}</td>`;
    };
    return `<div class="tabla-caja"><table>
      <thead><tr>${columnas.map((c) => `<th${c.n ? ' class="n"' : ""} scope="col">${c.titulo}</th>`).join("")}</tr></thead>
      <tbody>${filas.map((f) => `<tr class="${claseFila(f)}">${columnas.map((c) => celda(c, f)).join("")}</tr>`).join("")}</tbody>
    </table></div>`;
  }

  /** Tabla de indicadores: una fila por concepto y una columna por alternativa. */
  function tablaComparada(filas, columnas, destacada = null) {
    return `<div class="tabla-caja"><table>
      <thead><tr><th scope="col"></th>${columnas.map((c) => `<th class="n" scope="col">${esc(c.titulo)}</th>`).join("")}</tr></thead>
      <tbody>${filas
        .map(
          (f) => `<tr class="${f.clave === destacada ? "destacada" : ""}"><th scope="row">${esc(f.titulo)}</th>${columnas
            .map((c) => `<td class="n">${f.formato(c.datos[f.clave])}</td>`)
            .join("")}</tr>`,
        )
        .join("")}</tbody>
    </table></div>`;
  }

  const marcaNivel = (nivel) => `<span class="marca-nivel nivel-${banda(nivel).clave}"></span>`;

  function csv(filas) {
    const celda = (v) => {
      const s = v === null || v === undefined ? "" : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    return filas.map((f) => f.map(celda).join(",")).join("\n") + "\n";
  }

  function descargar(nombre, texto) {
    const enlace = document.createElement("a");
    enlace.href = URL.createObjectURL(new Blob(["﻿" + texto], { type: "text/csv;charset=utf-8" }));
    enlace.download = nombre;
    document.body.append(enlace);
    enlace.click();
    enlace.remove();
    setTimeout(() => URL.revokeObjectURL(enlace.href), 1000);
  }

  function hojaDeRutaCsv(plan) {
    const filas = [["orden", "viaje", "contenedor", "barrio", "ubicacion", "hora_llegada", "kg_esperados", "nivel_pct", "motivo", "accion"]];
    for (const p of paradasDe(plan))
      filas.push([p.orden, p.viaje, p.id, p.barrio, p.ubicacion, p.llegada, Math.round(p.kg), Math.round(p.nivel_pct), p.motivo, "recoger"]);
    for (const c of plan.contenedores.filter((c) => c.accion === "aplazado"))
      filas.push(["", "", c.id, c.barrio, c.ubicacion, "", Math.round(c.kg), Math.round(c.nivel_pct), c.motivo, "aplazado"]);
    return csv(filas);
  }

  // ---------------------------------------------------------------- Burbuja de los gráficos

  const burbuja = $("#burbuja");
  function mostrarBurbuja(html, ev) {
    burbuja.innerHTML = html;
    burbuja.hidden = false;
    const { width, height } = burbuja.getBoundingClientRect();
    const x = ev.clientX + 14 + width > innerWidth ? ev.clientX - width - 14 : ev.clientX + 14;
    const y = ev.clientY + 14 + height > innerHeight ? ev.clientY - height - 14 : ev.clientY + 14;
    burbuja.style.left = `${Math.max(4, x)}px`;
    burbuja.style.top = `${Math.max(4, y)}px`;
  }
  const ocultarBurbuja = () => (burbuja.hidden = true);

  // ---------------------------------------------------------------- Gráficos (SVG a mano)

  function marcasDelEje(min, max, objetivo = 5) {
    const rango = max - min || 1;
    const potencia = 10 ** Math.floor(Math.log10(rango / objetivo));
    const paso = [1, 2, 2.5, 5, 10].map((k) => k * potencia).find((p) => rango / p <= objetivo);
    const marcas = [];
    for (let v = Math.floor(min / paso) * paso; v <= max + paso * 1e-9; v += paso) marcas.push(Number(v.toFixed(10)));
    if (marcas[marcas.length - 1] < max) marcas.push(Number((marcas[marcas.length - 1] + paso).toFixed(10)));
    return marcas;
  }

  /** Líneas sobre un eje X de categorías o de números consecutivos.
      series: [{ nombre, clase, valores }]. `burbuja(i)` devuelve el HTML del punto i. */
  function graficoLineas(el, { etiquetas, series, formatoY, tituloX = "", cadaX = 1, linea0 = null, resaltar = null, burbuja }) {
    const ancho = Math.max(el.clientWidth, 300);
    const alto = 280;
    const m = { izq: 54, der: 14, arr: 10, aba: tituloX ? 46 : 28 };
    const valores = series.flatMap((s) => s.valores).concat(linea0 === null ? [] : [linea0]);
    const marcas = marcasDelEje(Math.min(...valores), Math.max(...valores));
    const [min, max] = [marcas[0], marcas[marcas.length - 1]];
    const n = etiquetas.length;
    const x = (i) => m.izq + (i * (ancho - m.izq - m.der)) / Math.max(n - 1, 1);
    const y = (v) => m.arr + ((max - v) * (alto - m.arr - m.aba)) / (max - min);
    const puntos = n <= 24;

    el.innerHTML = `<svg viewBox="0 0 ${ancho} ${alto}" role="img">
      ${marcas.map((v) => `<line class="rejilla" x1="${m.izq}" x2="${ancho - m.der}" y1="${y(v)}" y2="${y(v)}"/><text x="${m.izq - 8}" y="${y(v) + 4}" text-anchor="end">${formatoY(v)}</text>`).join("")}
      ${linea0 === null ? "" : `<line class="eje" x1="${m.izq}" x2="${ancho - m.der}" y1="${y(linea0)}" y2="${y(linea0)}"/>`}
      ${etiquetas.map((t, i) => (i % cadaX ? "" : `<text x="${x(i)}" y="${alto - m.aba + 18}" text-anchor="middle">${esc(t)}</text>`)).join("")}
      ${tituloX ? `<text x="${(m.izq + ancho - m.der) / 2}" y="${alto - 6}" text-anchor="middle">${esc(tituloX)}</text>` : ""}
      <line class="guia" y1="${m.arr}" y2="${alto - m.aba}" visibility="hidden"/>
      ${series.map((s) => `<polyline class="linea ${s.clase}" points="${s.valores.map((v, i) => `${x(i)},${y(v)}`).join(" ")}"/>`).join("")}
      ${puntos ? series.map((s) => s.valores.map((v, i) => `<circle class="marca ${s.clase}" cx="${x(i)}" cy="${y(v)}" r="4.5"/>`).join("")).join("") : ""}
      ${resaltar === null ? "" : `<circle class="marca serie-2" cx="${x(resaltar)}" cy="${y(series[0].valores[resaltar])}" r="6.5"/>`}
      <rect class="zona" x="${m.izq}" y="${m.arr}" width="${ancho - m.izq - m.der}" height="${alto - m.arr - m.aba}" fill="transparent"/>
    </svg>`;
    const guia = $(".guia", el);
    const zona = $(".zona", el);
    zona.addEventListener("pointermove", (ev) => {
      const caja = zona.getBoundingClientRect();
      const i = Math.round(((ev.clientX - caja.left) / caja.width) * (n - 1));
      const k = Math.min(Math.max(i, 0), n - 1);
      guia.setAttribute("x1", x(k));
      guia.setAttribute("x2", x(k));
      guia.setAttribute("visibility", "visible");
      mostrarBurbuja(burbuja(k), ev);
    });
    zona.addEventListener("pointerleave", () => {
      guia.setAttribute("visibility", "hidden");
      ocultarBurbuja();
    });
  }

  /** Barras finas, una por elemento, de mayor a menor. */
  function graficoBarras(el, { items, valor, formatoY, tituloX, burbuja }) {
    const ancho = Math.max(el.clientWidth, 300);
    const alto = 280;
    const m = { izq: 54, der: 14, arr: 10, aba: 34 };
    const marcas = marcasDelEje(0, Math.max(...items.map(valor), 1));
    const max = marcas[marcas.length - 1];
    const hueco = (ancho - m.izq - m.der) / items.length;
    const grosor = Math.min(24, Math.max(2, hueco - 2));
    const y = (v) => m.arr + ((max - v) * (alto - m.arr - m.aba)) / max;
    const base = y(0);
    el.innerHTML = `<svg viewBox="0 0 ${ancho} ${alto}" role="img">
      ${marcas.map((v) => `<line class="rejilla" x1="${m.izq}" x2="${ancho - m.der}" y1="${y(v)}" y2="${y(v)}"/><text x="${m.izq - 8}" y="${y(v) + 4}" text-anchor="end">${formatoY(v)}</text>`).join("")}
      ${items
        .map((it, i) => {
          const cx = m.izq + hueco * (i + 0.5);
          const h = base - y(valor(it));
          const redondeo = Math.min(3, h);
          // Extremo del dato redondeado, base recta.
          const barra = h <= 0 ? "" : `<path class="barra" d="M${cx - grosor / 2},${base} v${-(h - redondeo)} q0,${-redondeo} ${redondeo},${-redondeo} h${grosor - 2 * redondeo} q${redondeo},0 ${redondeo},${redondeo} v${h - redondeo} z"/>`;
          return `${barra}<rect class="zona" data-i="${i}" x="${cx - hueco / 2}" y="${m.arr}" width="${hueco}" height="${alto - m.arr - m.aba}" fill="transparent"/>`;
        })
        .join("")}
      <line class="eje" x1="${m.izq}" x2="${ancho - m.der}" y1="${base}" y2="${base}"/>
      <text x="${(m.izq + ancho - m.der) / 2}" y="${alto - 8}" text-anchor="middle">${esc(tituloX)}</text>
    </svg>`;
    el.addEventListener("pointermove", (ev) => {
      const i = ev.target.dataset?.i;
      if (i === undefined) return ocultarBurbuja();
      mostrarBurbuja(burbuja(items[i]), ev);
    });
    el.addEventListener("pointerleave", ocultarBurbuja);
  }

  // Los gráficos del apartado abierto se repintan si cambia el ancho.
  let repintar = [];
  let espera;
  addEventListener("resize", () => {
    clearTimeout(espera);
    espera = setTimeout(() => repintar.forEach((f) => f()), 150);
  });
  function grafico(el, pintarlo) {
    pintarlo(el);
    repintar.push(() => {
      const nuevo = el.cloneNode(false);  // quita los manejadores anteriores
      el.replaceWith(nuevo);
      el = nuevo;
      pintarlo(el);
    });
  }

  // ---------------------------------------------------------------- Mapa

  let mapa = null;
  let marcadores = {};

  function descripcion(c) {
    const b = banda(c.nivel_pct);
    let hoy = "esperar a la siguiente ruta";
    if (c.orden) hoy = `parada ${c.orden} del viaje ${c.viaje}, llegada ${c.llegada} (${c.motivo})`;
    else if (c.accion === "aplazado") hoy = "aplazado, no cabe en la jornada";
    return `<strong>${esc(c.id)}, ${esc(c.barrio)} (${esc(c.ubicacion)})</strong>
      Nivel ${num(c.nivel_pct)} %, ${num(c.kg)} kg, ${b.nombre.toLowerCase()}<br>
      Riesgo de desborde: ${num(100 * c.p_desborde)} %<br>Hoy: ${hoy}`;
  }

  // OpenStreetMap solo entrega el callejero a las páginas que indican de dónde vienen,
  // y una abierta como fichero no lo indica: en ese caso el mapa se pinta sin fondo.
  const SIN_CALLEJERO = location.protocol === "file:";

  function pintarMapa(el, plan) {
    if (mapa) mapa.remove();
    mapa = null;
    marcadores = {};
    if (typeof L === "undefined") {
      el.innerHTML = '<p class="nota">No se ha podido cargar el mapa: hace falta conexión a internet.</p>';
      return;
    }
    mapa = L.map(el, { scrollWheelZoom: false, zoomSnap: 0.25 });
    if (!SIN_CALLEJERO) {
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        maxZoom: 19,
      }).addTo(mapa);
    }

    const base = [D.base.lat, D.base.lon];
    const paradas = paradasDe(plan);
    const enRuta = new Set(paradas.map((p) => p.id));
    const sitio = Object.fromEntries(plan.contenedores.map((c) => [c.id, [c.lat, c.lon]]));

    for (const v of plan.viajes) {
      L.polyline([base, ...v.paradas.map((p) => sitio[p.id]), base], { className: `ruta viaje-${Math.min(v.numero, 8)}` })
        .bindTooltip(
          `<strong>Viaje ${v.numero}</strong>${cuantos(v.paradas.length, "parada", "paradas")}, ${num(v.kg)} kg, ${num(v.km, 1)} km<br>Sale a las ${v.salida} y queda descargado a las ${v.fin}`,
          { sticky: true },
        )
        .addTo(mapa);
    }
    for (const c of plan.contenedores) {
      if (enRuta.has(c.id)) continue;
      L.circleMarker([c.lat, c.lon], { radius: 5.5, className: `punto nivel-${banda(c.nivel_pct).clave}` })
        .bindTooltip(descripcion(c))
        .addTo(mapa);
    }
    const icono = (clase, texto, nivel = "") =>
      L.divIcon({ className: clase, html: `<span class="nodo ${nivel}">${texto}</span>`, iconSize: [26, 26], iconAnchor: [13, 13] });
    for (const p of paradas) {
      marcadores[p.id] = L.marker([p.lat, p.lon], {
        icon: icono("icono-parada", p.orden, `nivel-${banda(p.nivel_pct).clave}`),
        zIndexOffset: 500,
        keyboard: false,
      })
        .bindTooltip(descripcion(p))
        .addTo(mapa);
    }
    L.marker(base, { icon: icono("icono-base", "B"), zIndexOffset: 400, keyboard: false })
      .bindTooltip("<strong>Base de Guadalcacín</strong>Salida y descarga de todos los viajes")
      .addTo(mapa);
    mapa.fitBounds(L.latLngBounds([base, ...Object.values(sitio)]), { padding: [22, 22] });
  }

  function leyenda(plan) {
    return `<ul class="leyenda">
      ${[...BANDAS].reverse().map((b) => `<li><span class="marca-nivel nivel-${b.clave}"></span>${b.nombre} (${b.rango})</li>`).join("")}
      ${plan.viajes.map((v) => `<li class="viaje-${Math.min(v.numero, 8)}"><span class="trazo"></span>Viaje ${v.numero}</li>`).join("")}
    </ul>
    <p class="nota">Los puntos numerados son las paradas de hoy, en orden de visita. La B es la base.${
      SIN_CALLEJERO ? " El callejero de fondo no se ve al abrir la página como fichero: aparece con <code>python run.py</code> o en la versión publicada." : ""
    }</p>`;
  }

  // ---------------------------------------------------------------- Delegada: el día

  /** La ruta como una línea de autobús: un trazo por viaje, con sus paradas en orden. */
  function tira(plan, codigo) {
    const paradas = paradasDe(plan);
    return plan.viajes
      .map((v) => `<ol class="tira viaje-${Math.min(v.numero, 8)}" aria-label="Viaje ${v.numero}">
        <li class="base"><span class="nodo">B</span><time>${v.salida}</time><span>Base</span></li>
        ${paradas
          .filter((p) => p.viaje === v.numero)
          .map((p) => `<li><button type="button" class="nodo nivel-${banda(p.nivel_pct).clave}" data-parada="${p.id}" data-residuo="${codigo}"
            aria-label="Parada ${p.orden}, ${esc(p.id)}, ver en el mapa">${p.orden}</button><time>${p.llegada}</time><span>${esc(p.barrio)}</span></li>`)
          .join("")}
        <li class="base"><span class="nodo">B</span><time>${v.regreso}</time><span>Base</span></li>
      </ol>`)
      .join("");
  }

  function avisosDelDia(plan) {
    const avisos = [];
    const de = (filtro) => plan.contenedores.filter(filtro).map((c) => c.id);
    const aplazados = de((c) => c.accion === "aplazado");
    if (aplazados.length) avisos.push(`No caben hoy y quedan para la siguiente ruta: ${lista(aplazados)}.`);
    const llenos = de((c) => c.accion === "recoger" && c.nivel_pct >= 95);
    if (llenos.length) avisos.push(`Ya ${llenos.length === 1 ? "está lleno" : "están llenos"}: ${lista(llenos)}.`);
    const estimados = de((c) => c.fuente === "sensor (lectura estimada)");
    if (estimados.length) avisos.push(`Hoy no ha llegado la lectura del sensor y el nivel es estimado: ${lista(estimados)}.`);
    if (plan.indicadores.desbordes_esperados >= 0.5)
      avisos.push(`Entre lo que no se recoge se esperan ${num(plan.indicadores.desbordes_esperados, 1)} desbordes antes de la siguiente ruta.`);
    return avisos;
  }

  function pintarDia() {
    $("#dia").innerHTML = Object.keys(residuos)
      .map((codigo) => {
        const plan = planDe(estado.escenario, codigo);
        const i = plan.indicadores;
        const cifras = plan.viajes.length
          ? [
              ["Contenedores", num(i.contenedores)],
              ["Viajes", num(i.viajes)],
              ["Kg a recoger", num(i.kg)],
              ["Km", num(i.km, 1)],
              ["Hora de fin", i.fin],
              ["Coste de la ruta", euros(i.coste_ruta, 2)],
              ["Desbordes esperados", num(i.desbordes_esperados, 1)],
            ]
          : [];
        const avisos = avisosDelDia(plan);
        return `<article class="vehiculo ${codigo === estado.residuo ? "elegido" : ""}">
          <div class="vehiculo-cabecera">
            <button type="button" data-elegir="${codigo}" aria-pressed="${codigo === estado.residuo}"><h2>${vehiculo(codigo)}</h2></button>
            <dl class="cifras">${cifras.map(([t, v]) => `<div><dt>${t}</dt><dd>${v}</dd></div>`).join("")}</dl>
          </div>
          ${plan.viajes.length ? `<div class="tiras">${tira(plan, codigo)}</div>` : "<p>Hoy no sale: ningún contenedor lo necesita.</p>"}
          ${avisos.length ? `<ul class="avisos">${avisos.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
          <p class="enlace-hoja"><a href="${direccion({ vista: "conductor", residuo: codigo })}">Abrir la hoja del conductor</a></p>
        </article>`;
      })
      .join("");
  }

  // ---------------------------------------------------------------- Delegada: plan del día

  function notasDelPlan(plan) {
    const i = plan.indicadores;
    const notas = [];
    if (plan.viajes.length) {
      if (i.gap_pct === 0) notas.push("Ruta óptima demostrada.");
      else if (i.gap_pct > 0) notas.push(`Mejor ruta encontrada: a menos de un ${num(i.gap_pct, 1)} % de la óptima.`);
      else notas.push("Ruta heurística: no se ha comprobado si es la óptima.");
    }
    if (i.de_paso)
      notas.push(`${i.de_paso === 1 ? "Un contenedor se recoge" : `${i.de_paso} contenedores se recogen`} de paso: desviarse cuesta menos que su desborde esperado.`);
    if (estado.escenario === "historico")
      notas.push("Los niveles son los que estima el modelo de llenado, solo con el histórico de recogidas.");
    return notas.join(" ");
  }

  function panelPlan() {
    const codigo = estado.residuo;
    const plan = planDe(estado.escenario, codigo);
    const paradas = paradasDe(plan);
    const aplazados = plan.contenedores.filter((c) => c.accion === "aplazado");
    const hoja = paradas.length
      ? tabla(
          [
            { titulo: "Nº", valor: "orden", n: true },
            { titulo: "Viaje", valor: "viaje", n: true },
            { titulo: "Llegada", valor: "llegada", n: true },
            { titulo: "Contenedor", valor: (p) => `${marcaNivel(p.nivel_pct)}${esc(p.id)}`, junto: true },
            { titulo: "Barrio", valor: (p) => esc(p.barrio) },
            { titulo: "Kg", valor: (p) => num(p.kg), n: true },
            { titulo: "Motivo", valor: (p) => esc(p.motivo), junto: true },
          ],
          paradas,
        )
      : "<p>Hoy no hace falta recoger ningún contenedor.</p>";
    $("#panel").innerHTML = `<div class="dos">
        <div><div id="mapa" class="mapa"></div>${leyenda(plan)}</div>
        <div>
          <h2>Hoja de ruta del ${vehiculo(codigo).toLowerCase()}</h2>
          <p class="nota">${esc(notasDelPlan(plan))}</p>
          ${hoja}
          ${aplazados.length ? `<ul class="avisos"><li>Aplazados a la siguiente ruta, los menos urgentes: ${esc(lista(aplazados.map((c) => `${c.id} (${c.barrio})`)))}.</li></ul>` : ""}
          <div class="botones"><button type="button" class="boton" id="bajar-hoja">Descargar hoja de ruta (CSV)</button></div>
        </div>
      </div>
      <details>
        <summary>Todos los contenedores de ${residuos[codigo].nombre.toLowerCase()} (${plan.contenedores.length})</summary>
        ${tabla(
          [
            { titulo: "Contenedor", valor: (c) => `${marcaNivel(c.nivel_pct)}${esc(c.id)}` },
            { titulo: "Barrio", valor: (c) => esc(c.barrio) },
            { titulo: "Ubicación", valor: (c) => esc(c.ubicacion) },
            { titulo: "Nivel", valor: (c) => `${num(c.nivel_pct)} %`, n: true },
            { titulo: "Kg hoy", valor: (c) => num(c.kg), n: true },
            { titulo: "Kg/día", valor: (c) => num(c.ritmo, 1), n: true },
            { titulo: "Riesgo de desborde", valor: (c) => `${num(100 * c.p_desborde)} %`, n: true },
            { titulo: "Hoy", valor: (c) => esc(c.accion) + (c.motivo && c.accion === "recoger" ? `, ${esc(c.motivo)}` : "") },
            { titulo: "Fuente", valor: (c) => esc(c.fuente) },
          ],
          plan.contenedores,
        )}
      </details>`;
    pintarMapa($("#mapa"), plan);
    $("#bajar-hoja").disabled = !paradas.length && !aplazados.length;
    $("#bajar-hoja").addEventListener("click", () =>
      descargar(`hoja_ruta_${codigo}_${D.fecha.replaceAll("-", "")}_${estado.escenario}.csv`, hojaDeRutaCsv(plan)),
    );
  }

  // ---------------------------------------------------------------- Delegada: modelo de llenado

  function panelModelo() {
    const codigo = estado.residuo;
    const r = residuos[codigo];
    const m = D.modelo.por_tipo[codigo];
    const v = m.validacion;
    const riesgo = D.parametros.riesgo_max;
    const meses = D.modelo.meses;
    const ordenados = meses.map((mes, i) => [mes, m.estacionalidad[i]]).sort((a, b) => b[1] - a[1]);
    const c = m.contraste;

    const filas = [
      { clave: "visitas", titulo: "Recogidas posteriores al corte", formato: (x) => num(x) },
      { clave: "error_medio_kg", titulo: "Error medio", formato: (x) => `${num(x, 1)} kg` },
      { clave: "sesgo_kg", titulo: "Sesgo (positivo: estima de más)", formato: (x) => `${num(x, 1)} kg` },
      { clave: "desbordes_reales", titulo: "Desbordes reales", formato: (x) => num(x) },
      { clave: "anticipados", titulo: "Desbordes anticipados", formato: (x) => num(x) },
      { clave: "no_anticipados", titulo: "Desbordes no anticipados", formato: (x) => num(x) },
      { clave: "falsas_alarmas", titulo: "Falsas alarmas", formato: (x) => num(x) },
      { clave: "desbordes_esperados", titulo: "Desbordes que esperaba (suma de probabilidades)", formato: (x) => num(x, 1) },
    ];
    const ubicaciones = Object.entries(m.estacionalidad_ubicacion);

    $("#panel").innerHTML = `
      <h2>${r.nombre}: el modelo anticipa ${num(v.modelo.anticipados)} de los ${num(v.modelo.desbordes_reales)} desbordes; el ritmo medio, ${num(v.referencia.anticipados)}</h2>
      <p class="nota">Validación temporal: ajustado con las recogidas hasta el ${D.modelo.corte} y probado con las posteriores, sin volver a ajustar.
        Salta la alarma con una probabilidad de desborde del ${num(100 * riesgo)} % o más.</p>
      <div class="dos">
        <div>${tablaComparada(filas, [
          { titulo: "Modelo de llenado", datos: v.modelo },
          { titulo: "Ritmo medio por días", datos: v.referencia },
        ])}</div>
        <div>
          <h3>Si se acepta más o menos riesgo</h3>
          ${tabla(
            [
              { titulo: "Riesgo máximo", valor: (f) => `${num(100 * f.riesgo_max)} %`, n: true },
              { titulo: "Anticipados", valor: (f) => num(f.anticipados), n: true },
              { titulo: "No anticipados", valor: (f) => num(f.no_anticipados), n: true },
              { titulo: "Falsas alarmas", valor: (f) => num(f.falsas_alarmas), n: true },
              { titulo: "Coste", valor: (f) => euros(f.coste), n: true },
            ],
            m.curva_riesgo,
            { claseFila: (f) => (Math.abs(f.riesgo_max - riesgo) < 1e-9 ? "elegida destacada" : "") },
          )}
          <p class="nota">Coste: cada desborde no anticipado, ${euros(r.coste_desborde)}; cada falsa alarma, ${euros(m.coste_parada, 2)}, que es lo que
            cuesta de media una parada más en las rutas del día. El punto de equilibrio es ${num(m.coste_parada, 2)} entre ${num(r.coste_desborde)},
            un ${num((100 * m.coste_parada) / r.coste_desborde)} %. La fila marcada es el riesgo máximo que se usa.</p>
        </div>
      </div>

      <h2>${r.nombre}: lo que más llena es ${MESES[ordenados[0][0]]} y ${MESES[ordenados[1][0]]}; lo que menos, ${MESES[ordenados[11][0]]}</h2>
      <ul class="leyenda">${Object.keys(residuos).map((t, k) => `<li class="viaje-${k + 1}"><span class="trazo"></span>${residuos[t].nombre}</li>`).join("")}</ul>
      <div class="grafico" id="g-estacional"></div>
      <p class="nota">Lo que se deposita cada día respecto a la media del año (1 = un día medio), según el modelo.</p>
      <dl class="destacados">
        <div><dt>Crecimiento anual</dt><dd>${num(m.crecimiento_anual_pct, 1)} %</dd></div>
        <div><dt>Fin de semana frente a laborable</dt><dd>× ${num(m.finde, 2)}</dd></div>
        ${m.colegio_agosto === null ? "" : `<div><dt>Colegios en agosto, frente al resto</dt><dd>× ${num(m.colegio_agosto, 2)}</dd></div>`}
      </dl>
      <p class="nota">El efecto del fin de semana es una estimación débil: casi todos los intervalos del histórico son múltiplos de 7 días.</p>
      <details>
        <summary>Ver la estacionalidad por ubicación</summary>
        ${tabla(
          [{ titulo: "Ubicación", valor: (f) => esc(f[0]) }, ...meses.map((mes, i) => ({ titulo: mes, valor: (f) => num(f[1][i], 2), n: true }))],
          ubicaciones,
        )}
      </details>

      <h2>${r.nombre}, ${D.fecha_larga.split(" de ")[0].replace(/^\S+ /, "")} de ${D.fecha_larga.split(" de ")[1]}: el modelo se equivoca de media ${num(c.error_medio_kg, 1)} kg por contenedor frente al sensor</h2>
      <p class="nota">Eso es un ${num((100 * c.error_medio_kg) / c.capacidad_kg)} % de la capacidad. Las lecturas del sensor no se usan para estimar, solo para esta comprobación;
        el propio sensor tiene un error típico de ${num(D.parametros.sigma_sensor_pct)} puntos. Contenedores con lectura ese día: ${c.contenedores}.</p>
      ${tabla(
        [
          { titulo: "Contenedor", valor: (f) => esc(f.id) },
          { titulo: "Barrio", valor: (f) => esc(f.barrio) },
          { titulo: "Ubicación", valor: (f) => esc(f.ubicacion) },
          { titulo: "Nivel según sensor", valor: (f) => `${num(f.nivel_sensor_pct)} %`, n: true },
          { titulo: "Nivel según modelo", valor: (f) => `${num(f.nivel_modelo_pct)} %`, n: true },
          { titulo: "Error del modelo", valor: (f) => `${f.error_kg > 0 ? "+" : ""}${num(f.error_kg)} kg`, n: true },
        ],
        c.peores,
      )}`;

    grafico($("#g-estacional"), (el) =>
      graficoLineas(el, {
        etiquetas: meses,
        series: Object.keys(residuos).map((t, k) => ({ nombre: residuos[t].nombre, clase: `serie-${k + 1}`, valores: D.modelo.por_tipo[t].estacionalidad })),
        formatoY: (x) => num(x, 1),
        linea0: 1,
        burbuja: (i) =>
          `<strong>${MESES[meses[i]]}</strong>${Object.keys(residuos).map((t) => `${residuos[t].nombre}: × ${num(D.modelo.por_tipo[t].estacionalidad[i], 2)}`).join("<br>")}`,
      }),
    );
  }

  // ---------------------------------------------------------------- Delegada: sensores sí o no

  const KG_POR_LITRO_ACEITE = 0.92; // densidad aproximada del aceite de cocina usado
  const LITROS_AGUA_POR_LITRO_ACEITE = 1000; // enunciado: un litro vertido contamina unos 1.000 de agua

  function panelSensores() {
    const s = D.sensores;
    if (!s) {
      $("#panel").innerHTML = "<p>La simulación anual no está calculada para estos parámetros. Lanza <code>make simular</code> y después <code>make run</code>.</p>";
      return;
    }
    const p = s.politicas;
    const operacion = (x) => x.coste_ruta + x.coste_desbordes;
    const ahorro = operacion(p.sin) - operacion(p.con);
    const sensor = D.parametros.sensor;
    const agua = (s.kg_extra.ACE / KG_POR_LITRO_ACEITE) * LITROS_AGUA_POR_LITRO_ACEITE;
    const valores = s.contenedores.map((c) => c.valor_sensor); // ya ordenados de mayor a menor
    const anualizar = 365 / s.dias;
    const medias = Object.fromEntries(
      Object.keys(residuos).map((t) => {
        const suyos = s.contenedores.filter((c) => c.tipo === t);
        return [t, suyos.reduce((a, c) => a + c.valor_sensor, 0) / suyos.length];
      }),
    );
    const filas = [
      { clave: "visitas", titulo: "Visitas a contenedores", formato: (x) => num(x) },
      { clave: "km", titulo: "Km recorridos", formato: (x) => num(x) },
      { clave: "desbordes", titulo: "Desbordes", formato: (x) => num(x) },
      { clave: "kg_recogidos", titulo: "Kg recogidos", formato: (x) => num(x) },
      { clave: "kg_perdidos", titulo: "Kg perdidos por desborde", formato: (x) => num(x) },
      { clave: "coste_ruta", titulo: "Coste de las rutas", formato: (x) => euros(x) },
      { clave: "coste_desbordes", titulo: "Coste de los desbordes", formato: (x) => euros(x) },
      { clave: "sensores", titulo: "Sensores instalados", formato: (x) => num(x) },
      { clave: "coste_sensores", titulo: "Coste de los sensores", formato: (x) => euros(x) },
      { clave: "coste_total", titulo: "Coste total", formato: (x) => euros(x) },
    ];

    $("#panel").innerHTML = `
      <h2>Sensorizar los 90 contenedores ${p.con.coste_sensores > ahorro ? "no compensa" : "compensa"}: ahorra ${euros(ahorro)} al año y cuesta ${euros(p.con.coste_sensores)}</h2>
      <p class="nota">Un año simulado (${s.dias} días desde el plan), media de ${s.repeticiones} repeticiones. Todas las políticas se enfrentan a los mismos
        depósitos, generados por un gemelo de la red, y usan la misma regla y las mismas rutas heurísticas; solo cambia la información con la que deciden.</p>
      ${tablaComparada(
        filas,
        [
          { titulo: "Rutas fijas", datos: p.fijas },
          { titulo: "Dinámico sin sensores", datos: p.sin },
          { titulo: "Dinámico con 90 sensores", datos: p.con },
          { titulo: `Híbrido (${num(p.hibrido.sensores)} sensores)`, datos: p.hibrido },
        ],
        "coste_total",
      )}

      <h3>Lo que gana la misión al pasar de rutas fijas al calendario dinámico, sin sensores</h3>
      <dl class="destacados">
        <div><dt>Ahorro al año</dt><dd>${euros(p.fijas.coste_total - p.sin.coste_total)}</dd></div>
        <div><dt>Desbordes evitados</dt><dd>${num(p.fijas.desbordes - p.sin.desbordes)}</dd></div>
        <div><dt>Ropa recuperada de más</dt><dd>${num(s.kg_extra.TEX)} kg</dd></div>
        <div><dt>Agua que no se contamina</dt><dd>${num(agua / 1e6, 1)} millones de litros</dd></div>
      </dl>
      <p class="nota">El agua sale de los ${num(s.kg_extra.ACE)} kg de aceite recuperados de más: un litro vertido contamina unos 1.000 de agua.</p>

      <h2 id="titulo-precio"></h2>
      <div class="deslizadores">
        <label>Instalación por sensor <output id="o-instalacion"></output>
          <input type="range" id="instalacion" min="0" max="300" step="5" value="${sensor.instalacion}"></label>
        <label>Cuota mensual por sensor <output id="o-cuota"></output>
          <input type="range" id="cuota" min="0" max="3" step="0.1" value="${sensor.cuota_mensual}"></label>
      </div>
      <dl class="destacados" id="cifras-precio"></dl>
      <div class="grafico" id="g-sensores"></div>
      <p class="nota">El punto marca el máximo. Sensorizar los 90 compensaría con un coste por sensor de ${num((valores.reduce((a, b) => a + b, 0) / valores.length) * anualizar, 2)} € al año o menos,
        que es lo que ahorra de media; donde más vale, el sensor ahorra ${num(valores[0] * anualizar, 2)} € al año. Hoy cuesta ${num(sensor.coste_anual, 2)} €.
        La curva suma ahorros individuales: es una aproximación.</p>

      <h3>Dónde vale más un sensor</h3>
      ${tabla(
        [
          { titulo: "Contenedor", valor: (c) => esc(c.id) },
          { titulo: "Barrio", valor: (c) => esc(c.barrio) },
          { titulo: "Ubicación", valor: (c) => esc(c.ubicacion) },
          { titulo: "Visitas sin sensor", valor: (c) => num(c.visitas_sin), n: true },
          { titulo: "Visitas con sensor", valor: (c) => num(c.visitas_con), n: true },
          { titulo: "Desbordes sin sensor", valor: (c) => num(c.desbordes_sin, 1), n: true },
          { titulo: "Desbordes con sensor", valor: (c) => num(c.desbordes_con, 1), n: true },
          { titulo: "Ahorro del sensor al año", valor: (c) => euros(c.valor_sensor * anualizar), n: true },
        ],
        s.contenedores.slice(0, 10),
      )}
      <p class="nota">De media, un sensor ahorra ${euros(medias.TEX * anualizar)} al año en un contenedor de textil y ${euros(medias.ACE * anualizar)} en uno de aceite.
        Casi todo el ahorro son visitas que se evitan, a ${euros(s.coste_visita.TEX, 2)} la visita de textil.</p>

      <details>
        <summary>¿Se parece el gemelo a la realidad?</summary>
        <p class="nota">Se repiten en el gemelo las visitas reales del histórico, en las mismas fechas y a los mismos contenedores, y se compara lo que se encuentra.</p>
        ${tabla(
          [
            { titulo: "Año", valor: "anio", n: true },
            { titulo: "Residuo", valor: (f) => residuos[f.tipo].nombre },
            { titulo: "Visitas", valor: (f) => num(f.visitas), n: true },
            { titulo: "Desbordadas, real", valor: (f) => `${num(f.pct_desbordado_real, 1)} %`, n: true },
            { titulo: "Desbordadas, gemelo", valor: (f) => `${num(f.pct_desbordado_gemelo, 1)} %`, n: true },
            { titulo: "Casi vacías, real", valor: (f) => `${num(f.pct_casi_vacio_real, 1)} %`, n: true },
            { titulo: "Casi vacías, gemelo", valor: (f) => `${num(f.pct_casi_vacio_gemelo, 1)} %`, n: true },
            { titulo: "Kg por visita, real", valor: (f) => num(f.kg_por_visita_real), n: true },
            { titulo: "Kg por visita, gemelo", valor: (f) => num(f.kg_por_visita_gemelo), n: true },
          ],
          s.gemelo,
        )}
      </details>`;

    // Sensibilidad en vivo: al mover el precio se recalcula qué contenedores compensan.
    const caja = $("#g-sensores");
    function recalcular() {
      const instalacion = Number($("#instalacion").value);
      const cuota = Number($("#cuota").value);
      const anual = instalacion / sensor.vida_anios + 12 * cuota;
      const coste = (anual * s.dias) / 365;
      const neto = [0];
      valores.forEach((v, k) => neto.push(neto[k] + v - coste));
      const mejor = neto.indexOf(Math.max(...neto));
      $("#o-instalacion").textContent = euros(instalacion);
      $("#o-cuota").textContent = euros(cuota, 2);
      $("#titulo-precio").textContent =
        mejor === 0
          ? `Con el sensor a ${num(anual, 2)} € al año no compensa en ningún contenedor`
          : `Con el sensor a ${num(anual, 2)} € al año compensa en ${cuantos(mejor, "contenedor", "contenedores")}`;
      $("#cifras-precio").innerHTML = [
        ["Coste anual por sensor", euros(anual, 2)],
        ["Contenedores donde compensa", num(mejor)],
        ["Beneficio neto de sensorizarlos", euros(neto[mejor])],
        ["Beneficio neto con los 90", euros(neto[neto.length - 1])],
      ]
        .map(([t, v]) => `<div><dt>${t}</dt><dd>${v}</dd></div>`)
        .join("");
      graficoLineas(caja, {
        etiquetas: neto.map((_, k) => String(k)),
        series: [{ nombre: "Beneficio neto", clase: "serie-1", valores: neto }],
        formatoY: (x) => num(x),
        tituloX: "Sensores instalados, empezando por donde más ahorran",
        cadaX: 10,
        linea0: 0,
        resaltar: mejor,
        burbuja: (k) =>
          `<strong>${cuantos(k, "sensor", "sensores")}</strong>${k ? `Último añadido: ${esc(s.contenedores[k - 1].id)}<br>` : ""}Beneficio neto: ${euros(neto[k])} al año`,
      });
    }
    $("#instalacion").addEventListener("input", recalcular);
    $("#cuota").addEventListener("input", recalcular);
    recalcular();
    repintar.push(recalcular);
  }

  // ---------------------------------------------------------------- Delegada: rutas fijas

  function panelDiagnostico() {
    const d = D.diagnostico;
    const codigo = estado.residuo;
    const cadencia = codigo === "TEX" ? 14 : 28;
    const items = d.contenedores[codigo];
    const mitad = items.filter((c) => c.pct_desbordado > 50).length;
    const nunca = items.filter((c) => c.pct_desbordado === 0).length;
    const filas = [
      { clave: "visitas", titulo: "Visitas", formato: (x) => num(x) },
      { clave: "dias_de_ruta", titulo: "Días de ruta", formato: (x) => num(x) },
      { clave: "kg_registrados", titulo: "Kg recogidos, con peso anotado", formato: (x) => num(x) },
      { clave: "visitas_sin_peso", titulo: "Visitas sin peso", formato: (x) => num(x) },
      { clave: "kg_estimados", titulo: "Kg recogidos, estimando las visitas sin peso", formato: (x) => num(x) },
      { clave: "pct_casi_vacio", titulo: "Visitas a contenedores casi vacíos", formato: (x) => `${num(x, 1)} %` },
      { clave: "pct_desbordado", titulo: "Visitas con desbordamiento", formato: (x) => `${num(x, 1)} %` },
      { clave: "km", titulo: "Km aproximados", formato: (x) => num(x) },
      { clave: "horas", titulo: "Horas de ruta", formato: (x) => num(x) },
      { clave: "coste_ruta", titulo: "Coste de las rutas", formato: (x) => euros(x) },
      { clave: "coste_desbordes", titulo: "Coste de los desbordes", formato: (x) => euros(x) },
      { clave: "coste_ruta_por_kg", titulo: "Coste de ruta por kg", formato: (x) => `${num(x, 3)} €` },
      { clave: "coste_total_por_kg", titulo: "Coste por kg con desbordes", formato: (x) => `${num(x, 3)} €` },
    ];
    $("#panel").innerHTML = `
      <h2>Las rutas fijas en ${d.anio}</h2>
      ${tablaComparada(filas, Object.keys(residuos).map((t) => ({ titulo: residuos[t].nombre, datos: d.indicadores[t] })))}
      <p class="nota">Los km son aproximados: cada día de ruta se reconstruye con el vecino más cercano sobre los contenedores visitados.
        El coste de ruta suma kilómetros y horas de conductor.</p>
      <h2>${residuos[codigo].nombre}: ${cuantos(mitad, "contenedor se desborda", "contenedores se desbordan")} en más de la mitad de sus visitas y ${nunca === 1 ? "uno no se desborda" : `${num(nunca)} no se desbordan`} nunca</h2>
      <div class="grafico" id="g-diagnostico"></div>
      <p class="nota">Todos se visitan cada ${cadencia} días aunque se llenan a ritmos muy distintos: por eso la misma política produce a la vez
        desbordes y visitas a contenedores medio vacíos.</p>
      <details>
        <summary>Ver los datos del gráfico</summary>
        ${tabla(
          [
            { titulo: "Contenedor", valor: (c) => esc(c.id) },
            { titulo: "Barrio", valor: (c) => esc(c.barrio) },
            { titulo: "Ubicación", valor: (c) => esc(c.ubicacion) },
            { titulo: "Visitas", valor: (c) => num(c.visitas), n: true },
            { titulo: "Desbordado", valor: (c) => `${num(c.pct_desbordado)} %`, n: true },
            { titulo: "Casi vacío", valor: (c) => `${num(c.pct_casi_vacio)} %`, n: true },
          ],
          items,
        )}
      </details>`;
    grafico($("#g-diagnostico"), (el) =>
      graficoBarras(el, {
        items,
        valor: (c) => c.pct_desbordado,
        formatoY: (x) => `${num(x)} %`,
        tituloX: "Contenedores, del que más se desborda al que menos. Visitas en las que estaba desbordado.",
        burbuja: (c) =>
          `<strong>${esc(c.id)}, ${esc(c.barrio)} (${esc(c.ubicacion)})</strong>${num(c.visitas)} visitas en ${d.anio}<br>Desbordado: ${num(c.pct_desbordado)} %<br>Casi vacío: ${num(c.pct_casi_vacio)} %`,
      }),
    );
  }

  const PANELES = { plan: panelPlan, modelo: panelModelo, sensores: panelSensores, diagnostico: panelDiagnostico };

  function pintarDelegada() {
    pintarDia();
    $("#pestanas").innerHTML = Object.entries(PESTANAS)
      .map(([clave, titulo]) => `<button type="button" role="tab" data-pestana="${clave}" aria-selected="${clave === estado.pestana}">${titulo}</button>`)
      .join("");
    repintar = [];
    PANELES[estado.pestana]();
  }

  // ---------------------------------------------------------------- Conductor

  /** Lo que el conductor va apuntando. Se guarda en el móvil para no perderlo si recarga. */
  const claveParte = () => `parte|${D.fecha}|${estado.residuo}|${estado.escenario}`;
  function leerParte() {
    try {
      return JSON.parse(localStorage.getItem(claveParte())) || {};
    } catch {
      return {};
    }
  }
  function guardarParte(parte) {
    try {
      localStorage.setItem(claveParte(), JSON.stringify(parte));
    } catch {
      /* sin almacenamiento: los apuntes duran lo que dure la página abierta */
    }
  }

  /** Las paradas hechas, con el formato del histórico de recogidas: es lo que mañana aprende el modelo. */
  function parteCsv(paradas, parte) {
    const filas = [["fecha", "id", "tipo", "kg_recogidos", "estado_observado", "dias_desde_ultima"]];
    for (const p of paradas) {
      const a = parte[p.id];
      if (!a || !a.hecho) continue;
      const kg = a.kg === "" || a.kg === undefined ? null : Number(a.kg);
      let comoEstaba = a.estado || null;
      if (!comoEstaba && kg !== null) {
        // Sin estado, se deduce del peso. «Desbordado» solo lo sabe quien lo ve.
        const lleno = kg / p.capacidad_kg;
        comoEstaba = lleno < 0.25 ? "casi vacío" : lleno < 0.75 ? "medio" : "lleno";
      }
      if (!comoEstaba) continue; // sin peso ni estado no aporta nada
      filas.push([D.fecha, p.id, estado.residuo, kg === null ? "" : kg.toFixed(1), comoEstaba, p.dias_desde_ultima]);
    }
    return filas.length > 1 ? csv(filas) : null;
  }

  function pintarConductor() {
    const codigo = estado.residuo;
    const r = residuos[codigo];
    const plan = planDe(estado.escenario, codigo);
    const paradas = paradasDe(plan);
    const otro = Object.keys(residuos).find((t) => t !== codigo);
    const cabecera = `<h2>${vehiculo(codigo)}</h2>`;
    const pie = `<p class="nota"><a href="${direccion({ residuo: otro })}">Ver la hoja del ${vehiculo(otro).toLowerCase()}</a></p>`;
    const el = $("#conductor");
    if (!paradas.length) {
      el.innerHTML = `${cabecera}<p class="resumen">Hoy no hay ruta: ningún contenedor lo necesita.</p>${pie}`;
      return;
    }
    const i = plan.indicadores;
    const centro = paradas.filter((p) => p.restringida);
    const aplazados = plan.contenedores.filter((c) => c.accion === "aplazado");
    const avisos = [];
    if (centro.length)
      avisos.push(`Zona centro, solo se puede cargar hasta las ${D.parametros.fin_ventana}: ${lista(centro.map((p) => `parada ${p.orden} (${p.llegada})`))}.`);
    if (aplazados.length) avisos.push(`No caben hoy y quedan para la siguiente ruta: ${lista(aplazados.map((c) => `${c.id} (${c.barrio})`))}.`);
    const parte = leerParte();

    const opciones = (elegido) => `<option value="">Sin indicar</option>${ESTADOS.map((e) => `<option${e === elegido ? " selected" : ""}>${e}</option>`).join("")}`;
    const ruta = plan.viajes
      .map((v) => {
        const clase = `viaje-${Math.min(v.numero, 8)}`;
        return `<li class="hito salida ${clase}"><span class="nodo">B</span>Viaje ${v.numero}. Sale de la base a las ${v.salida}.</li>
        ${paradas
          .filter((p) => p.viaje === v.numero)
          .map((p) => {
            const a = parte[p.id] || {};
            return `<li class="parada-c ${clase} ${a.hecho ? "hecha" : ""}" data-id="${p.id}">
              <label class="marca-hecho" title="Marcar como hecha">
                <input type="checkbox" data-campo="hecho" ${a.hecho ? "checked" : ""}><span class="nodo nivel-${banda(p.nivel_pct).clave}">${p.orden}</span>
              </label>
              <div class="contenido">
                <div class="linea-1"><time>${p.llegada}</time><strong>${esc(p.id)}</strong>
                  <span class="donde">${esc(p.barrio)}, ${esc(p.ubicacion)}. ${num(p.kg)} kg previstos.</span>
                  ${p.restringida ? `<span class="etiqueta-centro">Centro, hasta las ${D.parametros.fin_ventana}</span>` : ""}</div>
                <div class="apunte">
                  <label class="hecho-texto"><input type="checkbox" data-campo="hecho" ${a.hecho ? "checked" : ""}>Hecha</label>
                  <label>Kg pesados<input type="number" inputmode="decimal" min="0" step="0.1" data-campo="kg" value="${a.kg ?? ""}"></label>
                  <label>Cómo estaba<select data-campo="estado">${opciones(a.estado)}</select></label>
                  <a href="https://www.google.com/maps/search/?api=1&query=${p.lat},${p.lon}" target="_blank" rel="noopener">Cómo llegar</a>
                </div>
              </div>
            </li>`;
          })
          .join("")}
        <li class="hito vuelta ${clase}"><span class="nodo">B</span>Vuelta a la base a las ${v.regreso} con ${num(v.kg)} kg de ${num(r.capacidad_vehiculo_kg)}. Descargado a las ${v.fin}.</li>`;
      })
      .join("");

    el.innerHTML = `${cabecera}
      <p class="resumen">${cuantos(paradas.length, "parada", "paradas")} en ${cuantos(i.viajes, "viaje", "viajes")}, ${num(i.kg)} kg previstos. Vuelta a las ${i.fin}.</p>
      ${avisos.length ? `<ul class="avisos">${avisos.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
      <div class="progreso"><span id="progreso-texto"></span><progress id="progreso" max="${paradas.length}" value="0"></progress></div>
      <ol class="ruta-conductor">${ruta}</ol>
      <p class="nota">Marca cada parada al terminarla y apunta lo que marca la báscula y cómo estaba el contenedor. Si no indicas el estado se deduce del peso;
        «desbordado» hay que marcarlo siempre. El parte es lo que mañana aprende el modelo de llenado.</p>
      <div class="botones">
        <button type="button" class="boton" id="bajar-hoja">Descargar hoja de ruta (CSV)</button>
        <button type="button" class="boton" id="bajar-parte">Descargar parte de recogida (CSV)</button>
      </div>
      <div id="mapa" class="mapa"></div>
      ${leyenda(plan)}
      ${pie}`;

    function alDia() {
      const hechas = paradas.filter((p) => parte[p.id]?.hecho).length;
      $("#progreso").value = hechas;
      $("#progreso-texto").textContent = `${hechas} de ${paradas.length} paradas hechas`;
      $("#bajar-parte").disabled = parteCsv(paradas, parte) === null;
    }
    $(".ruta-conductor", el).addEventListener("change", (ev) => {
      const fila = ev.target.closest(".parada-c");
      if (!fila) return;
      const a = (parte[fila.dataset.id] ??= {});
      const campo = ev.target.dataset.campo;
      a[campo] = campo === "hecho" ? ev.target.checked : ev.target.value;
      if (campo === "hecho") {
        fila.classList.toggle("hecha", a.hecho);
        fila.querySelectorAll('[data-campo="hecho"]').forEach((c) => (c.checked = a.hecho));
      } else if (!a.hecho && ev.target.value !== "") {
        // Quien apunta un peso o un estado ya ha hecho la parada.
        a.hecho = true;
        fila.classList.add("hecha");
        fila.querySelectorAll('[data-campo="hecho"]').forEach((c) => (c.checked = true));
      }
      guardarParte(parte);
      alDia();
    });
    $("#bajar-hoja").addEventListener("click", () =>
      descargar(`hoja_ruta_${codigo}_${D.fecha.replaceAll("-", "")}_${estado.escenario}.csv`, hojaDeRutaCsv(plan)),
    );
    $("#bajar-parte").addEventListener("click", () =>
      descargar(`parte_recogida_${codigo}_${D.fecha.replaceAll("-", "")}.csv`, parteCsv(paradas, parte)),
    );
    alDia();
    pintarMapa($("#mapa", el), plan);
  }

  // ---------------------------------------------------------------- Página

  function pintarControles() {
    const grupos = [
      ["vista", "Vista", { delegada: "Delegada", conductor: "Conductor" }, ""],
      ["escenario", "Escenario", ESCENARIOS, estado.vista === "conductor" ? "solo-escritorio" : ""],
      ["residuo", estado.vista === "conductor" ? "Vehículo" : "Residuo", Object.fromEntries(Object.entries(residuos).map(([t, r]) => [t, estado.vista === "conductor" ? r.vehiculo : r.nombre])), ""],
    ];
    $("#controles").innerHTML = grupos
      .map(
        ([clave, titulo, opciones, clase]) => `<fieldset class="segmentos ${clase}"><legend>${titulo}</legend><div class="opciones">${Object.entries(opciones)
          .map(([valor, texto]) => `<label><input type="radio" name="${clave}" value="${valor}"${estado[clave] === valor ? " checked" : ""}><span>${esc(texto)}</span></label>`)
          .join("")}</div></fieldset>`,
      )
      .join("");
  }

  function pintar() {
    history.replaceState(null, "", direccion());
    ocultarBurbuja();
    pintarControles();
    const conductor = estado.vista === "conductor";
    $("#delegada").hidden = conductor;
    $("#conductor").hidden = !conductor;
    $("#fecha").textContent = conductor
      ? D.fecha_larga[0].toUpperCase() + D.fecha_larga.slice(1)
      : `Plan del ${D.fecha_larga}, con los datos disponibles a las 06:00.`;
    // Solo hay un mapa a la vez: el de la vista que se ve.
    $("#panel").innerHTML = "";
    $("#conductor").innerHTML = "";
    if (conductor) pintarConductor();
    else pintarDelegada();
  }

  $("#controles").addEventListener("change", (ev) => {
    estado[ev.target.name] = ev.target.value;
    pintar();
  });
  $("#pestanas").addEventListener("click", (ev) => {
    const clave = ev.target.dataset.pestana;
    if (!clave) return;
    estado.pestana = clave;
    pintar();
  });
  $("#dia").addEventListener("click", (ev) => {
    const elegir = ev.target.closest("[data-elegir]");
    const parada = ev.target.closest("[data-parada]");
    if (elegir) {
      estado.residuo = elegir.dataset.elegir;
      pintar();
    } else if (parada) {
      // Una parada del diagrama lleva a su punto en el mapa.
      estado.residuo = parada.dataset.residuo;
      estado.pestana = "plan";
      pintar();
      const marcador = marcadores[parada.dataset.parada];
      if (mapa && marcador) {
        $("#mapa").scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
        mapa.setView(marcador.getLatLng(), 15);
        marcador.openTooltip();
      }
    }
  });

  pintar();
})();
