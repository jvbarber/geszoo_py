/* GesZoo · toma de pesos por equipo: avisa al momento si un peso queda fuera del umbral. */
(() => {
  "use strict";
  document.querySelectorAll("input[data-peso]").forEach((input) => {
    const comprobar = () => {
      const v = Number(String(input.value).replace(",", "."));
      const min = Number(input.dataset.min), max = Number(input.dataset.max);
      const fuera = input.value !== "" && input.dataset.min && (v < min || v > max);
      input.classList.toggle("is-invalid", !!fuera);
      input.classList.toggle("is-valid", input.value !== "" && !fuera && !!input.dataset.min);
    };
    input.addEventListener("input", comprobar);
    comprobar();
  });
})();
