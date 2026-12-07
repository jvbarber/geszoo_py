/* GesZoo · análisis del consumo de alimento. */
(() => {
  "use strict";
  const fuente = document.getElementById("datos-consumo");
  if (!fuente || !window.Chart) return;
  const d = JSON.parse(fuente.textContent);
  const paleta = ["#f59f00", "#1c7ed6", "#ae3ec9", "#2f9e44", "#d63939", "#1098ad", "#74b816", "#868e96"];
  const lienzo = (id) => document.getElementById(id);
  new Chart(lienzo("g-pct"), {
    type: "line",
    data: { labels: d.etiquetas, datasets: [
      { label: d.txt.total, data: d.total, borderColor: "#0d8078", backgroundColor: "#0d807822", fill: true, borderWidth: 3, tension: 0.25, pointRadius: d.etiquetas.length > 60 ? 0 : 2 },
      ...d.individuos.map((s, i) => ({ label: s.nombre, data: s.valores, borderColor: paleta[i % paleta.length],
        backgroundColor: paleta[i % paleta.length], borderWidth: 1.5, tension: 0.25, pointRadius: 0, spanGaps: true })),
    ] },
    options: { responsive: true, interaction: { mode: "index", intersect: false },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
      scales: { y: { suggestedMin: 0, suggestedMax: 110, ticks: { callback: (v) => `${v} %` } }, x: { ticks: { maxTicksLimit: 14 } } } },
  });
  new Chart(lienzo("g-kcal"), {
    type: "bar",
    data: { labels: d.etiquetas, datasets: [
      { label: d.txt.kcal_p, data: d.kcal_pautadas, backgroundColor: "#c9dedb", borderRadius: 3 },
      { label: d.txt.kcal_c, data: d.kcal_consumidas, backgroundColor: "#f76707", borderRadius: 3 },
    ] },
    options: { responsive: true, plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } }, scales: { x: { ticks: { maxTicksLimit: 14 } } } },
  });
  new Chart(lienzo("g-alimentos"), {
    type: "bar",
    data: { labels: d.alimentos, datasets: [
      { label: d.txt.kg_p, data: d.alimentos_pautado, backgroundColor: "#c9dedb", borderRadius: 3 },
      { label: d.txt.kg_c, data: d.alimentos_consumido, backgroundColor: "#0d8078", borderRadius: 3 },
    ] },
    options: { indexAxis: "y", responsive: true, plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } } },
  });
})();
