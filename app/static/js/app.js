/* GesZoo · utilidades comunes de la interfaz (JavaScript sin frameworks).
 *
 * Tablas: toda <table data-tabla> se convierte en una tabla Tabulator con orden por
 * columna y filtro en la cabecera (columnas con data-sin-filtro no lo tienen). Las
 * tablas con data-url cargan los datos en JSON desde el servidor (paginación, orden y
 * filtro remotos) para listados grandes.
 */
(() => {
  "use strict";

  function idioma() {
    const l = (document.documentElement.lang || "es").slice(0, 2);
    return ["es", "ca", "en"].includes(l) ? l : "es";
  }

  const opcionesComunes = {
    layout: "fitDataStretch",
    responsiveLayout: "collapse",
    pagination: true,
    paginationSize: 25,
    paginationSizeSelector: [10, 25, 50, 100],
    placeholder: { es: "Sin resultados", ca: "Sense resultats", en: "No results" }[idioma()] || "Sin resultados",
    langs: {
      es: {
        pagination: {
          first: "«", first_title: "Primera", last: "»", last_title: "Última",
          prev: "‹", prev_title: "Anterior", next: "›", next_title: "Siguiente",
          page_size: "Filas", counter: { showing: "Mostrando", of: "de", rows: "filas", pages: "páginas" },
        },
        headerFilters: { default: "filtrar..." },
      },
      ca: {
        pagination: {
          first: "«", first_title: "Primera", last: "»", last_title: "Última",
          prev: "‹", prev_title: "Anterior", next: "›", next_title: "Següent",
          page_size: "Files", counter: { showing: "Mostrant", of: "de", rows: "files", pages: "pàgines" },
        },
        headerFilters: { default: "filtra..." },
      },
      en: {
        pagination: {
          first: "«", first_title: "First", last: "»", last_title: "Last",
          prev: "‹", prev_title: "Previous", next: "›", next_title: "Next",
          page_size: "Rows", counter: { showing: "Showing", of: "of", rows: "rows", pages: "pages" },
        },
        headerFilters: { default: "filter..." },
      },
    },
    locale: idioma(),
  };

  const tablaHtml = (tabla) => {
    const columnas = [...tabla.querySelectorAll("thead th")].map((th, i) => ({
      title: th.textContent.trim(),
      field: `c${i}`,
      formatter: "html",
      headerSort: !th.hasAttribute("data-sin-filtro"),
      headerFilter: th.hasAttribute("data-sin-filtro") ? false : "input",
      sorter: th.dataset.orden || "string",
      responsive: Number(th.dataset.prioridad || (i === 0 ? 0 : 1)),
    }));
    const filas = [...tabla.querySelectorAll("tbody tr")].filter((tr) => !tr.querySelector("td[colspan]"))
      .map((tr) => Object.fromEntries([...tr.children].map((td, i) => [`c${i}`, td.innerHTML.trim()])));
    const contenedor = document.createElement("div");
    tabla.replaceWith(contenedor);
    return new Tabulator(contenedor, { ...opcionesComunes, data: filas, columns: columnas });
  };

  const tablaRemota = (el) => {
    const columnas = JSON.parse(document.getElementById(el.dataset.columnasId)?.textContent || "[]");
    el.tabla = new Tabulator(el, {
      ...opcionesComunes,
      ajaxURL: el.dataset.url,
      ajaxConfig: "GET",
      pagination: true,
      paginationMode: "remote",
      paginationSize: Number(el.dataset.tam || 25),
      sortMode: "remote",
      filterMode: "remote",
      headerFilterLiveFilterDelay: 500,
      columns: columnas,
    });
    return el.tabla;
  };

  // Exportar (CSV/PDF): con los filtros de la página o, en tablas remotas, con los
  // filtros de cabecera y el orden que haya elegido el usuario.
  const urlExportacion = (enlace) => {
    const p = new URLSearchParams(location.search);
    p.delete("exportar"); p.delete("pagina");
    const tabla = enlace.dataset.tabla && document.getElementById(enlace.dataset.tabla)?.tabla;
    if (tabla) {
      tabla.getHeaderFilters().forEach((f, i) => { p.set(`filter[${i}][field]`, f.field); p.set(`filter[${i}][value]`, f.value); });
      tabla.getSorters().forEach((s, i) => { p.set(`sort[${i}][field]`, s.field); p.set(`sort[${i}][dir]`, s.dir); });
    }
    p.set("exportar", enlace.dataset.exportar);
    return `${location.pathname}?${p}`;
  };

  // PDF con los gráficos TAL Y COMO SE VEN: si la página tiene gráficos marcados con
  // data-grafico-pdf, el PDF se pide por POST con la imagen de cada uno (series ocultas
  // en la leyenda, rango elegido…) y el servidor la usa en lugar de redibujarlo.
  const imagenGrafico = (grafico) => {
    const lienzo = grafico.canvas;
    const visible = lienzo.offsetParent !== null && lienzo.clientWidth > 0;
    const original = grafico.options.devicePixelRatio;
    if (visible) {   // se redibuja a doble resolución para que se lea bien impreso
      grafico.options.devicePixelRatio = Math.max(2, window.devicePixelRatio || 1);
      grafico.resize();
    }
    if (!lienzo.width || !lienzo.height) return null;
    const copia = document.createElement("canvas");
    copia.width = lienzo.width;
    copia.height = lienzo.height;
    const ctx = copia.getContext("2d");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, copia.width, copia.height);
    ctx.drawImage(lienzo, 0, 0);
    if (visible) { grafico.options.devicePixelRatio = original; grafico.resize(); }
    return copia.toDataURL("image/png");
  };

  const graficosDePantalla = () => {
    if (!window.Chart) return [];
    return [...document.querySelectorAll("canvas[data-grafico-pdf]")].map((lienzo) => {
      const g = window.Chart.getChart(lienzo);
      if (!g || !lienzo.dataset.graficoPdf) return null;
      const ocultas = g.data.datasets.filter((d, i) => !g.isDatasetVisible(i)).map((d) => String(d.label ?? ""));
      return { clave: lienzo.dataset.graficoPdf, ocultas, png: imagenGrafico(g) };
    }).filter(Boolean);
  };

  // Se pide con fetch y se descarga el fichero recibido: así el PDF que se guarda es
  // exactamente el generado con los gráficos de pantalla (el visor del navegador, al
  // guardar, volvería a pedirlo por GET y sin ellos).
  const pdfConGraficos = (url, boton) => {
    const graficos = graficosDePantalla();
    if (!graficos.length) return false;
    const datos = new FormData();
    datos.append("graficos", JSON.stringify(graficos));
    boton?.classList.add("disabled");
    fetch(url, { method: "POST", body: datos, credentials: "same-origin",
                 headers: { "X-CSRFToken": window.geszoo.csrf() } })
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const nombre = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "")?.[1] || "geszoo.pdf";
        const enlace = document.createElement("a");
        enlace.href = URL.createObjectURL(await r.blob());
        enlace.download = nombre;
        document.body.append(enlace);
        enlace.click();
        enlace.remove();
        setTimeout(() => URL.revokeObjectURL(enlace.href), 60000);
      })
      .catch((e) => { window.geszooError?.(`PDF con gráficos: ${e.message}`); window.open(url, "_blank", "noopener"); })
      .finally(() => boton?.classList.remove("disabled"));
    return true;
  };

  document.addEventListener("DOMContentLoaded", () => {
    // Selectores que envían su formulario al cambiar (sin JS en línea: lo prohíbe la CSP).
    document.querySelectorAll("a[data-exportar]").forEach((a) => a.addEventListener("click", (e) => {
      a.href = urlExportacion(a);
      if (a.dataset.exportar === "pdf" && pdfConGraficos(a.href, a)) e.preventDefault();
    }));
    document.querySelectorAll("a[data-pdf-graficos]").forEach((a) => a.addEventListener("click", (e) => {
      if (pdfConGraficos(a.href, a)) e.preventDefault();
    }));
    document.querySelectorAll("[data-copiar]").forEach((b) => b.addEventListener("click", async () => {
      const origen = document.querySelector(b.dataset.copiar);
      if (!origen) return;
      try { await navigator.clipboard.writeText(origen.value || origen.textContent); } catch { origen.select?.(); }
      b.classList.add("btn-success");
    }));
    document.querySelectorAll("[data-imprimir]").forEach((b) => b.addEventListener("click", () => window.print()));
    document.querySelectorAll("[data-autoenvio]").forEach((s) =>
      s.addEventListener("change", () => s.form?.submit()));
    // Formularios destructivos: piden confirmación antes de enviarse.
    document.querySelectorAll("form[data-confirmar]").forEach((f) => f.addEventListener("submit", (e) => {
      if (!window.confirm(f.dataset.confirmar)) e.preventDefault();
    }));
    // Tarjetas enteras clicables (data-href) sin JS en línea.
    document.querySelectorAll("[data-href]").forEach((el) => el.addEventListener("click", (e) => {
      if (e.target.closest("a, button, input, select, label")) return;
      location.href = el.dataset.href;
    }));
    document.querySelectorAll("a[data-volver]").forEach((a) => a.addEventListener("click", (e) => {
      if (history.length > 1) { e.preventDefault(); history.back(); }
    }));
    if (!window.Tabulator) return;
    document.querySelectorAll("table[data-tabla]").forEach(tablaHtml);
    document.querySelectorAll("div[data-tabla-remota]").forEach(tablaRemota);
  });

  // CSRF para fetch() desde módulos.
  window.geszoo = {
    csrf: () => document.querySelector('meta[name="csrf-token"]')?.content || "",
    async post(url, datos) {
      const r = await fetch(url, {
        method: "POST", credentials: "same-origin",
        headers: { "X-CSRFToken": window.geszoo.csrf(), "Content-Type": "application/json" },
        body: JSON.stringify(datos ?? {}),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    },
  };
})();
