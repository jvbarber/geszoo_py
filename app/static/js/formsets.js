/* Añade filas a un formset de Django a partir de <template id="linea-vacia">. */
(() => {
  "use strict";
  const boton = document.getElementById("anadir-linea");
  const plantilla = document.getElementById("linea-vacia");
  const total = document.querySelector('input[name$="-TOTAL_FORMS"]');
  if (!boton || !plantilla || !total) return;
  boton.addEventListener("click", () => {
    const n = Number(total.value);
    const html = plantilla.innerHTML.replaceAll("__prefix__", String(n));
    document.querySelector("#lineas tbody").insertAdjacentHTML("beforeend", html);
    total.value = String(n + 1);
  });
})();
