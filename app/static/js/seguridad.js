/* GesZoo · gráfico del resumen de Seguridad (entradas y fallos por día). */
(() => {
  "use strict";
  const fuente = document.getElementById("datos-accesos");
  if (!fuente || !window.Chart) return;
  const d = JSON.parse(fuente.textContent);
  new Chart(document.getElementById("g-accesos"), {
    type: "bar",
    data: { labels: d.etiquetas, datasets: [
      { label: d.txt.ok, data: d.ok, backgroundColor: "#0d8078", borderRadius: 4, stack: "a" },
      { label: d.txt.ko, data: d.ko, backgroundColor: "#f76707", borderRadius: 4, stack: "a" },
    ] },
    options: { responsive: true, interaction: { mode: "index", intersect: false },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
      scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } } },
  });
})();
