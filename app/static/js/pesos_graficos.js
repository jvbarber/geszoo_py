/* GesZoo · evolución del peso: una gráfica por individuo (cada especie tiene su escala). */
(() => {
  "use strict";
  const fuente = document.getElementById("datos-pesos");
  if (!fuente || !window.Chart) return;
  const series = JSON.parse(fuente.textContent);
  const fecha = (iso) => new Date(iso).toLocaleDateString(document.documentElement.lang || "es", { day: "2-digit", month: "short", year: "2-digit" });
  document.querySelectorAll("canvas[data-serie]").forEach((lienzo) => {
    const s = series[Number(lienzo.dataset.serie)];
    if (!s) return;
    new Chart(lienzo, {
      type: "line",
      data: { labels: s.datos.map((d) => fecha(d[0])),
              datasets: [{ label: `${s.nombre} (kg)`, data: s.datos.map((d) => d[1]), borderColor: "#0d8078",
                           backgroundColor: "#0d807822", fill: true, tension: 0.25, pointRadius: s.datos.length > 60 ? 0 : 2 }] },
      options: { responsive: true, plugins: { legend: { display: false } },
                 scales: { x: { ticks: { maxTicksLimit: 8 } }, y: { ticks: { callback: (v) => `${v} kg` } } } },
    });
  });
})();
