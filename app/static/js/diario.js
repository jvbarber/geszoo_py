/* GesZoo · formulario de sesión del diario: filas de entrenadores (mín./máx.
 * configurados), botones +/− de los comportamientos y duraciones rápidas. */
(() => {
  "use strict";

  const entrenadores = () => {
    const lista = document.getElementById("entrenadores");
    const plantilla = document.getElementById("plantilla-entrenador");
    const anadir = document.getElementById("anadir-entrenador");
    if (!lista || !plantilla || !anadir) return;
    const max = Number(lista.dataset.max || 1);

    const renumerar = () => {
      lista.querySelectorAll("[data-fila]").forEach((fila, i) => {
        fila.querySelectorAll("select").forEach((s) => { s.name = s.name.replace(/_(\d+|__N__)$/, `_${i + 1}`); });
      });
      anadir.classList.toggle("d-none", lista.querySelectorAll("[data-fila]").length >= max);
      // Un mismo entrenador no puede elegirse dos veces.
      const elegidos = [...lista.querySelectorAll('select[name^="entrenador_"]')].map((s) => s.value).filter(Boolean);
      lista.querySelectorAll('select[name^="entrenador_"]').forEach((s) => {
        [...s.options].forEach((o) => { o.disabled = !!o.value && o.value !== s.value && elegidos.includes(o.value); });
      });
    };

    anadir.addEventListener("click", () => {
      if (lista.querySelectorAll("[data-fila]").length >= max) return;
      lista.append(plantilla.content.cloneNode(true));
      renumerar();
      lista.lastElementChild.querySelector("select")?.focus();
    });
    lista.addEventListener("click", (e) => {
      const b = e.target.closest("[data-quitar-fila]");
      if (!b) return;
      b.closest("[data-fila]").remove();
      renumerar();
    });
    lista.addEventListener("change", renumerar);
    renumerar();
  };

  const steppers = () => {
    document.querySelectorAll(".gz-stepper").forEach((caja) => {
      const input = caja.querySelector("input");
      caja.querySelectorAll("button[data-paso]").forEach((b) => b.addEventListener("click", () => {
        const paso = Number(input.step || 1), min = Number(input.min), max = Number(input.max);
        const actual = input.value === "" ? (Number(b.dataset.paso) > 0 ? min - paso : max + paso) : Number(input.value);
        let nuevo = actual + Number(b.dataset.paso) * paso;
        if (!Number.isNaN(min)) nuevo = Math.max(min, nuevo);
        if (!Number.isNaN(max)) nuevo = Math.min(max, nuevo);
        const decimales = (String(input.step).split(".")[1] || "").length;
        input.value = nuevo.toFixed(decimales);
        caja.classList.remove("is-invalid");
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }));
    });
  };

  const duraciones = () => {
    document.querySelectorAll("[data-duraciones]").forEach((grupo) => {
      const destino = document.querySelector(grupo.dataset.duraciones);
      grupo.addEventListener("click", (e) => {
        const b = e.target.closest("[data-minutos]");
        if (!b || !destino) return;
        destino.value = b.dataset.minutos;
        grupo.querySelectorAll("[data-minutos]").forEach((x) => x.classList.toggle("btn-primary", x === b));
      });
    });
  };

  document.addEventListener("DOMContentLoaded", () => { entrenadores(); steppers(); duraciones(); });
})();
