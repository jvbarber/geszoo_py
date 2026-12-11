/* GesZoo · pantalla de acceso: mostrar/ocultar la contraseña y avisar de las mayúsculas. */
(() => {
  "use strict";
  document.querySelectorAll("[data-ver-clave]").forEach((b) => {
    const campo = document.querySelector(b.dataset.verClave);
    if (!campo) return;
    b.addEventListener("click", () => {
      const ver = campo.type === "password";
      campo.type = ver ? "text" : "password";
      b.setAttribute("aria-pressed", String(ver));
      b.querySelector(".ti")?.classList.replace(ver ? "ti-eye" : "ti-eye-off", ver ? "ti-eye-off" : "ti-eye");
      campo.focus();
    });
  });
  const aviso = document.querySelector("[data-aviso-mayusculas]");
  if (aviso) {
    document.querySelectorAll('input[type="password"], input[data-ver-clave]').forEach((campo) => {
      campo.addEventListener("keyup", (e) => { aviso.hidden = !e.getModifierState?.("CapsLock"); });
    });
  }
  // Evita el doble envío y muestra que se está entrando.
  document.querySelectorAll("form.gz-form-acceso").forEach((f) => f.addEventListener("submit", () => {
    const b = f.querySelector('button[type="submit"]');
    if (b) { b.disabled = true; b.classList.add("btn-loading"); }
  }));
})();
