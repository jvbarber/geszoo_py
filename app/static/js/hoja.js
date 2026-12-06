/* GesZoo · hoja diaria: guarda al salir de cada casilla y recibe por WebSocket lo que
 * anotan los demás en la misma hoja (mismo equipo y día). */
(() => {
  "use strict";
  const hoja = document.getElementById("hoja");
  if (!hoja) return;

  const guardar = async (datos, el) => {
    el?.classList.remove("is-invalid", "is-valid");
    try {
      await window.geszoo.post(hoja.dataset.url, datos);
      el?.classList.add("is-valid");
      setTimeout(() => el?.classList.remove("is-valid"), 1200);
    } catch {
      el?.classList.add("is-invalid");
      el?.setAttribute("title", hoja.dataset.txtError);
    }
  };

  document.querySelectorAll("input[data-consumo]").forEach((input) => {
    input.dataset.anterior = input.value;
    input.addEventListener("change", () => {
      if (input.value === input.dataset.anterior) return;
      input.dataset.anterior = input.value;
      guardar({ tipo: "consumo", id: input.dataset.consumo, valor: input.value }, input);
    });
  });

  const pintarAdministracion = (grupo, valor) => {
    const [si, no] = grupo.querySelectorAll("button");
    si.className = `btn ${valor === "si" ? "btn-success" : "btn-outline-success"}`;
    no.className = `btn ${valor === "no" ? "btn-danger" : "btn-outline-danger"}`;
  };
  document.querySelectorAll("[data-administracion]").forEach((grupo) => {
    grupo.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      pintarAdministracion(grupo, b.dataset.valor);
      guardar({ tipo: "administracion", id: grupo.dataset.administracion, valor: b.dataset.valor });
    }));
  });

  // Cambios de otros usuarios en tiempo real.
  let intentos = 0;
  const conectar = () => {
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${hoja.dataset.ws}`);
    ws.addEventListener("open", () => { intentos = 0; });
    ws.addEventListener("message", (e) => {
      let m; try { m = JSON.parse(e.data); } catch { return; }
      if (m.tipo === "consumo") {
        const input = document.querySelector(`input[data-consumo="${m.id}"]`);
        if (input && document.activeElement !== input) { input.value = m.valor; input.dataset.anterior = m.valor; }
      } else if (m.tipo === "administracion") {
        const grupo = document.querySelector(`[data-administracion="${m.id}"]`);
        if (grupo) pintarAdministracion(grupo, m.valor);
      }
    });
    ws.addEventListener("close", (e) => {
      if (e.code >= 4400) return;
      intentos += 1;
      setTimeout(conectar, Math.min(15000, 1000 * 2 ** intentos));
    });
  };
  if ("WebSocket" in window) conectar();
})();
