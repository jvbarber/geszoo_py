/* GesZoo · bloqueo lógico de edición en tiempo real (WebSocket).
 *  - "lector": avisa si el registro está en edición (sin decir quién) y desactiva
 *    los botones marcados con data-requiere-libre.
 *  - "editor": latido cada 20 s para renovar el bloqueo. Si se cierra la pestaña o se
 *    pierde la conexión, el servidor deja caducar el bloqueo.
 */
(() => {
  "use strict";
  const el = document.getElementById("bloqueo");
  if (!el || !("WebSocket" in window)) return;

  const modo = el.dataset.modo;
  const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/bloqueo/` +
              `${el.dataset.recurso}/${el.dataset.pk}/` +
              (modo === "editor" ? `?token=${encodeURIComponent(el.dataset.token)}` : "");
  let ws = null, temporizador = null, intentos = 0, perdido = false;

  const botonesEditar = (bloqueado) => {
    document.querySelectorAll("[data-requiere-libre]").forEach((b) => {
      b.classList.toggle("disabled", bloqueado);
      if (bloqueado) b.setAttribute("aria-disabled", "true"); else b.removeAttribute("aria-disabled");
    });
  };

  const lector = (msg) => {
    const aviso = document.getElementById("bloqueo-aviso");
    if (msg.evento === "bloqueado") { aviso?.classList.remove("d-none"); botonesEditar(true); }
    else if (msg.evento === "libre") { aviso?.classList.add("d-none"); botonesEditar(false); }
  };

  const editor = (msg) => {
    const estado = document.getElementById("bloqueo-conexion");
    estado?.classList.replace("bg-red-lt", "bg-green-lt");
    if (msg.evento === "perdido" && !perdido) {
      perdido = true;
      const caja = document.getElementById("bloqueo-perdido");
      if (caja) { caja.textContent = el.dataset.txtPerdido || ""; caja.classList.remove("d-none"); }
      estado?.classList.add("d-none");
      document.querySelectorAll("[data-guardar]").forEach((b) => { b.disabled = true; });
    }
  };

  const enviar = (obj) => { if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj)); };

  const conectar = () => {
    ws = new WebSocket(url);
    ws.addEventListener("open", () => {
      intentos = 0;
      clearInterval(temporizador);
      temporizador = modo === "editor"
        ? setInterval(() => enviar({ accion: "latido" }), 20000)
        : setInterval(() => enviar({ accion: "estado" }), 15000);
    });
    ws.addEventListener("message", (e) => {
      let msg; try { msg = JSON.parse(e.data); } catch { return; }
      (modo === "editor" ? editor : lector)(msg);
    });
    ws.addEventListener("close", (e) => {
      clearInterval(temporizador);
      if (modo === "editor") document.getElementById("bloqueo-conexion")?.classList.replace("bg-green-lt", "bg-red-lt");
      if (e.code === 4401 || e.code === 4403 || perdido) return;
      intentos += 1;
      setTimeout(conectar, Math.min(15000, 1000 * 2 ** intentos));
    });
  };

  conectar();
})();
