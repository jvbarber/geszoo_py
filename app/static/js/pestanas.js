/* Abre la pestaña indicada en la URL (#peso) y la refleja al cambiar. */
(() => {
  "use strict";
  const abrir = (id) => {
    const enlace = document.querySelector(`[data-bs-toggle="tab"][href="#${CSS.escape(id)}"]`);
    if (enlace && window.bootstrap) window.bootstrap.Tab.getOrCreateInstance(enlace).show();
  };
  if (location.hash) abrir(location.hash.slice(1));
  document.querySelectorAll('[data-bs-toggle="tab"]').forEach((a) =>
    a.addEventListener("shown.bs.tab", () => history.replaceState(null, "", a.getAttribute("href"))));
})();
