/* GesZoo · errores del navegador al registro central (Seguridad → Errores).
 * Recoge los errores no controlados (window.onerror) y las promesas rechazadas sin manejar,
 * sin repetir el mismo y como mucho 5 por carga de página. Nunca rompe la página.
 * Fichero estático: la CSP no permite JavaScript en línea. */
(() => {
  "use strict";
  const destino = document.body?.dataset.errorEndpoint;
  if (!destino) return;
  const MAX = 5;
  let enviados = 0;
  const vistos = new Set();
  const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || "";
  const pagina = () => location.href.split(/[?#]/)[0].slice(0, 400);

  const enviar = (datos) => {
    const firma = `${datos.mensaje}@${datos.fichero || ""}:${datos.linea || ""}`;
    if (vistos.has(firma) || enviados >= MAX) return;
    vistos.add(firma);
    enviados += 1;
    try {
      fetch(destino, {
        method: "POST", credentials: "same-origin", keepalive: true,
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
        body: JSON.stringify({ ...datos, pagina: pagina() }),
      }).catch(() => {});
    } catch { /* sin consecuencias */ }
  };

  window.addEventListener("error", (e) => {
    if (!e || !e.message) return;   // fallos de carga de imágenes o scripts: sin mensaje
    enviar({ mensaje: String(e.message).slice(0, 300), fichero: String(e.filename || "").slice(0, 300),
             linea: e.lineno || 0, columna: e.colno || 0, stack: e.error?.stack ? String(e.error.stack).slice(0, 4000) : "" });
  });
  window.addEventListener("unhandledrejection", (e) => {
    const motivo = e?.reason;
    const texto = motivo?.message || String(motivo || "promesa rechazada");
    enviar({ mensaje: `Promesa rechazada: ${texto}`.slice(0, 300), stack: motivo?.stack ? String(motivo.stack).slice(0, 4000) : "" });
  });
  // Para que otros scripts informen de fallos controlados (p. ej. una carga de datos).
  window.geszooError = (mensaje, extra = {}) => enviar({ mensaje: String(mensaje).slice(0, 300), ...extra });
})();
