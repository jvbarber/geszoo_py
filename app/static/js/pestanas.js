/* Abre la pestaña indicada en la URL (#peso) y la refleja al cambiar. */
(() => {
  "use strict";
  const abrir = (id) => {
    const enlace = document.querySelector(`[data-bs-toggle="tab"][href="#${CSS.escape(id)}"]`);
    const bs = window.bootstrap || window.tabler;   // Tabler 1.7 expone Bootstrap como window.tabler
    if (enlace && bs?.Tab) bs.Tab.getOrCreateInstance(enlace).show();
  };
  if (location.hash) abrir(location.hash.slice(1));
  document.querySelectorAll('[data-bs-toggle="tab"]').forEach((a) =>
    a.addEventListener("shown.bs.tab", () => history.replaceState(null, "", a.getAttribute("href"))));
})();
