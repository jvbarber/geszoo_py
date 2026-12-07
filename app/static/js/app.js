/* GesZoo · utilidades comunes de la interfaz (JavaScript sin frameworks).
 *
 * Tablas: toda <table data-tabla> se convierte en una tabla Tabulator con orden por
 * columna y filtro en la cabecera (columnas con data-sin-filtro no lo tienen). Las
 * tablas con data-url cargan los datos en JSON desde el servidor (paginación, orden y
 * filtro remotos) para listados grandes.
 */
(() => {
  "use strict";

  const opcionesComunes = {
    layout: "fitDataStretch",
    responsiveLayout: "collapse",
    pagination: true,
    paginationSize: 25,
    paginationSizeSelector: [10, 25, 50, 100],
    placeholder: "Sin resultados",
    langs: {
      es: {
        pagination: {
          first: "«", first_title: "Primera", last: "»", last_title: "Última",
          prev: "‹", prev_title: "Anterior", next: "›", next_title: "Siguiente",
          page_size: "Filas", counter: { showing: "Mostrando", of: "de", rows: "filas", pages: "páginas" },
        },
        headerFilters: { default: "filtrar..." },
      },
    },
    locale: "es",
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
    return new Tabulator(el, {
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
  };

  document.addEventListener("DOMContentLoaded", () => {
    // Selectores que envían su formulario al cambiar (sin JS en línea: lo prohíbe la CSP).
    document.querySelectorAll("select[data-autoenvio]").forEach((s) =>
      s.addEventListener("change", () => s.form?.submit()));
    document.querySelectorAll("a[data-volver]").forEach((a) => a.addEventListener("click", (e) => {
      if (history.length > 1) { e.preventDefault(); history.back(); }
    }));
    // Formularios que piden confirmación antes de enviarse.
    document.querySelectorAll("form[data-confirmar]").forEach((f) => f.addEventListener("submit", (e) => {
      if (!window.confirm(f.dataset.confirmar)) e.preventDefault();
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
