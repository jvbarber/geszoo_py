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
        const num = (v) => (v === "" ? NaN : Number(v));
        const paso = Number(input.step || 1), min = num(input.min), max = num(input.max);
        const actual = input.value === "" ? (Number(b.dataset.paso) > 0 ? min - paso : max + paso) : Number(input.value);
        let nuevo = actual + Number(b.dataset.paso) * paso;
        if (!Number.isNaN(min)) nuevo = Math.max(min, nuevo);
        if (!Number.isNaN(max)) nuevo = Math.min(max, nuevo);
        const decimales = Number(input.dataset.decimales || 0);   // 0 o 1, según el comportamiento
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

  const comida = () => {
    const caja = document.getElementById("comida");
    if (!caja) return;
    // «Todo»: rellena los gramos con lo que queda pendiente de esa toma.
    caja.addEventListener("click", (e) => {
      const b = e.target.closest("[data-rellenar]");
      if (b) { const i = document.getElementById(b.dataset.rellenar); if (i) { i.value = b.dataset.valor; i.focus(); } }
      const q = e.target.closest("[data-quitar-extra]");
      if (q) { q.closest("[data-extra]").remove(); renumerar(); }
    });
    const extras = document.getElementById("extras");
    const plantilla = document.getElementById("plantilla-extra");
    const renumerar = () => extras?.querySelectorAll("[data-extra]").forEach((fila, i) =>
      fila.querySelectorAll("select, input").forEach((el) => { el.name = el.name.replace(/_(\d+|__N__)$/, `_${i + 1}`); }));
    document.getElementById("anadir-extra")?.addEventListener("click", () => {
      extras.append(plantilla.content.cloneNode(true));
      renumerar();
      extras.lastElementChild.querySelector("select")?.focus();
    });
    // Si cambia la fecha de una sesión nueva, se recarga para ver la comida de ese día.
    const fecha = document.querySelector('input[name="fecha"]');
    fecha?.addEventListener("change", () => {
      if (!fecha.value || fecha.value === caja.dataset.fecha) return;
      if (!document.querySelector('input[name="bloqueo_token"]')) {
        const url = new URL(location.href);
        url.searchParams.set("fecha", fecha.value);
        location.href = url.toString();
      } else {
        window.alert(caja.dataset.txtOtroDia);
      }
    });
  };

  document.addEventListener("DOMContentLoaded", () => { entrenadores(); steppers(); duraciones(); comida(); });
})();
