/* Gráfico del parámetro elegido de una instalación, con su rango. */
(() => {
  "use strict";
  const lienzo = document.getElementById("grafico-instalacion");
  const param = document.getElementById("param-grafico");
  const dias = document.getElementById("dias-grafico");
  if (!lienzo || !param || !window.Chart) return;
  let grafico = null;
  const cargar = async () => {
    const r = await fetch(`${param.value}?dias=${dias.value}`, { credentials: "same-origin" });
    if (!r.ok) return;
    const d = await r.json();
    const fechas = d.datos.map((x) => x[0]);
    const series = [{ label: param.selectedOptions[0].textContent, data: d.datos.map((x) => x[1]),
                      borderColor: "#206bc4", pointRadius: 0, tension: 0.2 }];
    if (d.minimo !== null) series.push({ label: lienzo.dataset.txtMinimo, data: fechas.map(() => d.minimo), borderColor: "#d63939", borderDash: [6, 4], pointRadius: 0 });
    if (d.maximo !== null) series.push({ label: lienzo.dataset.txtMaximo, data: fechas.map(() => d.maximo), borderColor: "#f76707", borderDash: [6, 4], pointRadius: 0 });
    lienzo.dataset.graficoPdf = param.selectedOptions[0].dataset.clave || "";
    const informe = document.getElementById("informe-instalacion");
    if (informe) informe.href = `${informe.href.split("?")[0]}?dias=${dias.value}`;
    grafico?.destroy();
    grafico = new Chart(lienzo, { type: "line", data: { labels: fechas, datasets: series },
      options: { responsive: true, interaction: { mode: "index", intersect: false }, scales: { x: { ticks: { maxTicksLimit: 10 } } } } });
  };
  param.addEventListener("change", cargar);
  dias.addEventListener("change", cargar);
  cargar();
})();
