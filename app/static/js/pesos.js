/* GesZoo · avisa al momento si un valor (peso, parámetro de control) queda fuera de su rango. */
(() => {
  "use strict";
  document.querySelectorAll("input[data-peso], input[data-rango]").forEach((input) => {
    const comprobar = () => {
      const v = Number(String(input.value).replace(",", "."));
      const min = Number(input.dataset.min), max = Number(input.dataset.max);
      const conMin = input.dataset.min !== undefined, conMax = input.dataset.max !== undefined;
      const fuera = input.value !== "" && ((conMin && v < min) || (conMax && v > max));
      input.classList.toggle("is-invalid", !!fuera);
      input.classList.toggle("is-valid", input.value !== "" && !fuera && (conMin || conMax));
    };
    input.addEventListener("input", comprobar);
    comprobar();
  });
})();
