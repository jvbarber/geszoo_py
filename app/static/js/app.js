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

  document.addEventListener("DOMContentLoaded", () => {
    // Selectores que envían su formulario al cambiar (sin JS en línea: lo prohíbe la CSP).
    document.querySelectorAll("a[data-exportar]").forEach((a) => a.addEventListener("click", () => {
      a.href = urlExportacion(a);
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
