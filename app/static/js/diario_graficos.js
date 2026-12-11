/* GesZoo · pestaña «Diario» de la ficha: sesiones por semana y, por bloque, la media
 * semanal de cada comportamiento valorado. Se carga al abrir la pestaña. */
(() => {
  "use strict";
  const caja = document.getElementById("diario-graficos");
  if (!caja || !window.Chart) return;
  const t = caja.dataset;
  const graficos = [];
  const tonos = (base, i) => {
    // Variaciones del color del bloque para distinguir comportamientos del mismo bloque.
    const variantes = [base, "#495057", "#868e96", "#0b7285", "#e8590c", "#5f3dc4"];
    return variantes[i % variantes.length];
  };

  const crear = (lienzo, config) => { const g = new Chart(lienzo, config); graficos.push(g); return g; };

  const cargar = async (dias) => {
    const r = await fetch(`${t.url}?dias=${dias}`, { credentials: "same-origin" });
    if (!r.ok) return;
    const d = await r.json();
    graficos.splice(0).forEach((g) => g.destroy());
    const zona = document.getElementById("graficos-bloques");
    zona.replaceChildren();

    crear(document.getElementById("grafico-diario-sesiones"), {
      type: "bar",
      data: { labels: d.sesiones.map((s) => s[0]), datasets: [{ label: t.txtSesiones, data: d.sesiones.map((s) => s[1]),
        backgroundColor: "#0d807855", borderColor: "#0d8078", borderWidth: 1, borderRadius: 4 }] },
      options: { responsive: true, plugins: { legend: { display: false } },
        scales: { x: { ticks: { maxTicksLimit: 12 } }, y: { beginAtZero: true, ticks: { precision: 0 } } } },
    });

    if (!d.comportamientos.length) {
      const p = document.createElement("p");
      p.className = "text-secondary mt-2";
      p.textContent = t.txtVacio;
      zona.append(p);
      return;
    }
    const porBloque = {};
    d.comportamientos.forEach((c) => (porBloque[c.bloque] ||= []).push(c));
    Object.entries(porBloque).forEach(([bloque, lista]) => {
      const col = document.createElement("div");
      col.className = "col-12 col-xl-6";
      col.innerHTML = `<div class="card gz-bloque bloque-${bloque}"><div class="card-header"><h4 class="card-title"></h4></div>` +
                      `<div class="card-body"><canvas height="160"></canvas></div></div>`;
      col.querySelector(".card-title").textContent = lista[0].bloque_nombre || bloque;
      zona.append(col);
      const fechas = [...new Set(lista.flatMap((c) => c.datos.map((x) => x[0])))].sort();
      crear(col.querySelector("canvas"), {
        type: "line",
        data: { labels: fechas, datasets: lista.map((c, i) => {
          const mapa = Object.fromEntries(c.datos);
          return { label: c.nombre, data: fechas.map((f) => mapa[f] ?? null), borderColor: tonos(c.color, i),
                   backgroundColor: tonos(c.color, i), spanGaps: true, tension: 0.3, pointRadius: 0 };
        }) },
        options: { responsive: true, interaction: { mode: "index", intersect: false },
          plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
          // Las valoraciones son enteras o con un decimal (según el comportamiento).
          scales: { x: { ticks: { maxTicksLimit: 8 } },
                    y: { ticks: { precision: Math.max(0, ...lista.map((c) => c.decimales || 0)) } } } },
      });
    });
  };

  let cargado = false;
  const pestaña = document.querySelector('a[href="#diario"]');
  const abrir = () => { if (!cargado) { cargado = true; cargar(365); } };
  pestaña?.addEventListener("shown.bs.tab", abrir);
  if (location.hash === "#diario") abrir();
  document.querySelectorAll("[data-rango-diario] button").forEach((b) => b.addEventListener("click", () => {
    b.parentElement.querySelectorAll("button").forEach((x) => x.classList.replace("btn-primary", "btn-outline-secondary"));
    b.classList.replace("btn-outline-secondary", "btn-primary");
    cargado = true;
    cargar(b.dataset.dias);
  }));
})();
