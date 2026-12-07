/* GesZoo · gráficos de la ficha del individuo (Chart.js): peso con umbral, kcal diarias
 * consumidas frente a pautadas, composición de la dieta y evolución de las dietas. */
(() => {
  "use strict";
  const caja = document.getElementById("graficos-individuo");
  if (!caja || !window.Chart) return;
  const t = caja.dataset;
  const graficos = {};
  // Colores fijos en hex: Chart.js no interpreta los oklch() de Tabler 1.7.
  const azul = "#0d8078", verde = "#2f9e44", rojo = "#d63939", naranja = "#f76707";
  const paleta = ["#0d8078", "#f59f00", "#1c7ed6", "#ae3ec9", "#f76707", "#2f9e44", "#d63939", "#1098ad", "#74b816", "#868e96"];

  const pintar = (id, config) => {
    const lienzo = document.getElementById(id);
    if (!lienzo) return;
    graficos[id]?.destroy();
    graficos[id] = new Chart(lienzo, config);
  };
  const ejeTiempo = { type: "category", ticks: { maxTicksLimit: 10, autoSkip: true } };

  const cargar = async (dias) => {
    const r = await fetch(`${t.url}?dias=${dias}`, { credentials: "same-origin" });
    if (!r.ok) return;
    const d = await r.json();
    if (d.peso) {
      const fechas = d.peso.map((p) => p[0]);
      const series = [{ label: t.txtPeso, data: d.peso.map((p) => p[1]), borderColor: azul, tension: 0.25, pointRadius: 0 }];
      if (d.umbral) {
        series.push({ label: t.txtMinimo, data: fechas.map(() => d.umbral[0]), borderColor: rojo, borderDash: [6, 4], pointRadius: 0 });
        series.push({ label: t.txtMaximo, data: fechas.map(() => d.umbral[1]), borderColor: naranja, borderDash: [6, 4], pointRadius: 0 });
      }
      pintar("grafico-peso", { type: "line", data: { labels: fechas, datasets: series },
        options: { responsive: true, interaction: { mode: "index", intersect: false }, scales: { x: ejeTiempo } } });
    }
    if (d.kcal) {
      pintar("grafico-kcal", { type: "line", data: { labels: d.kcal.map((k) => k[0]), datasets: [
        { label: t.txtConsumidas, data: d.kcal.map((k) => k[1]), borderColor: verde, backgroundColor: verde + "33", fill: true, pointRadius: 0, tension: 0.2 },
        { label: t.txtPautadas, data: d.kcal.map((k) => k[2]), borderColor: azul, borderDash: [5, 3], pointRadius: 0, tension: 0.2 },
      ] }, options: { responsive: true, interaction: { mode: "index", intersect: false }, scales: { x: ejeTiempo } } });
    }
    if (d.dieta) {
      pintar("grafico-dieta", { type: "doughnut", data: { labels: d.dieta.map((x) => `${x[0]} (${x[1]} g)`),
        datasets: [{ data: d.dieta.map((x) => x[2]), backgroundColor: paleta }] },
        options: { responsive: true, plugins: { legend: { position: "bottom" } } } });
    }
    if (d.historial_dietas) {
      pintar("grafico-historial-dietas", { type: "line", data: { labels: d.historial_dietas.map((x) => x[0]),
        datasets: [{ label: t.txtKcalDieta, data: d.historial_dietas.map((x) => x[1]), borderColor: azul, stepped: true }] },
        options: { responsive: true, scales: { x: ejeTiempo } } });
    }
  };

  document.querySelectorAll("[data-rango-graficos] button").forEach((b) => b.addEventListener("click", () => {
    b.parentElement.querySelectorAll("button").forEach((x) => x.classList.replace("btn-primary", "btn-outline-secondary"));
    b.classList.replace("btn-outline-secondary", "btn-primary");
    cargar(b.dataset.dias);
  }));
  cargar(365);
})();
