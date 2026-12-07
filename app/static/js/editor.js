/* GesZoo · editor de texto con formato, ligero y compatible con la CSP.
 * Convierte cada <textarea data-editor> en un área editable con barra de herramientas
 * (negrita, cursiva, subrayado, listas, título, cita, enlace, limpiar) y mantiene el
 * HTML sincronizado en el textarea. El servidor vuelve a sanear el HTML al guardar.
 */
(() => {
  "use strict";
  const idioma = (document.documentElement.lang || "es").slice(0, 2);
  const T = {
    es: { b: "Negrita", i: "Cursiva", u: "Subrayado", ul: "Lista", ol: "Lista numerada", h: "Título", q: "Cita",
          a: "Enlace", x: "Quitar formato", url: "Dirección del enlace (https://…)", ph: "Escribe aquí cómo ha ido la sesión…" },
    ca: { b: "Negreta", i: "Cursiva", u: "Subratllat", ul: "Llista", ol: "Llista numerada", h: "Títol", q: "Cita",
          a: "Enllaç", x: "Lleva el format", url: "Adreça de l'enllaç (https://…)", ph: "Escriu ací com ha anat la sessió…" },
    en: { b: "Bold", i: "Italic", u: "Underline", ul: "List", ol: "Numbered list", h: "Heading", q: "Quote",
          a: "Link", x: "Clear formatting", url: "Link address (https://…)", ph: "Write here how the session went…" },
  }[idioma] || {};

  const botones = [
    ["bold", "ti-bold", T.b], ["italic", "ti-italic", T.i], ["underline", "ti-underline", T.u], null,
    ["insertUnorderedList", "ti-list", T.ul], ["insertOrderedList", "ti-list-numbers", T.ol], null,
    ["h4", "ti-heading", T.h], ["blockquote", "ti-quote", T.q], ["link", "ti-link", T.a], null,
    ["removeFormat", "ti-clear-formatting", T.x],
  ];

  const crear = (ta) => {
    const caja = document.createElement("div");
    caja.className = "gz-editor";
    const barra = document.createElement("div");
    barra.className = "gz-editor-barra";
    barra.setAttribute("role", "toolbar");
    const area = document.createElement("div");
    area.className = "gz-editor-area gz-html";
    area.contentEditable = "true";
    area.setAttribute("role", "textbox");
    area.setAttribute("aria-multiline", "true");
    area.dataset.placeholder = ta.placeholder || T.ph || "";
    area.innerHTML = ta.value;

    botones.forEach((b) => {
      if (!b) { const s = document.createElement("span"); s.className = "vr mx-1"; barra.append(s); return; }
      const [cmd, icono, titulo] = b;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.title = titulo; btn.setAttribute("aria-label", titulo);
      btn.innerHTML = `<i class="ti ${icono}"></i>`;
      btn.addEventListener("mousedown", (e) => e.preventDefault()); // no perder la selección
      btn.addEventListener("click", () => {
        area.focus();
        if (cmd === "h4" || cmd === "blockquote") {
          const actual = document.queryCommandValue("formatBlock").toLowerCase();
          document.execCommand("formatBlock", false, actual === cmd ? "p" : cmd);
        } else if (cmd === "link") {
          const url = window.prompt(T.url, "https://");
          if (url && /^(https?:|mailto:)/i.test(url)) document.execCommand("createLink", false, url);
        } else {
          document.execCommand(cmd, false, null);
        }
        sincronizar();
      });
      barra.append(btn);
    });

    const sincronizar = () => {
      const vacio = !area.textContent.trim() && !area.querySelector("li");
      ta.value = vacio ? "" : area.innerHTML;
      barra.querySelectorAll("button").forEach((btn, i) => {
        const cmd = botones.filter(Boolean)[i]?.[0];
        if (["bold", "italic", "underline", "insertUnorderedList", "insertOrderedList"].includes(cmd)) {
          try { btn.classList.toggle("activo", document.queryCommandState(cmd)); } catch { /* sin soporte */ }
        }
      });
    };
    area.addEventListener("input", sincronizar);
    area.addEventListener("keyup", sincronizar);
    area.addEventListener("mouseup", sincronizar);
    // Pegar como texto plano: evita arrastrar estilos de Word o de la web.
    area.addEventListener("paste", (e) => {
      e.preventDefault();
      const texto = (e.clipboardData || window.clipboardData).getData("text/plain");
      document.execCommand("insertText", false, texto);
    });
    try { document.execCommand("defaultParagraphSeparator", false, "p"); } catch { /* opcional */ }

    caja.append(barra, area);
    ta.classList.add("d-none");
    ta.after(caja);
    ta.form?.addEventListener("submit", sincronizar);
  };

  document.addEventListener("DOMContentLoaded", () => document.querySelectorAll("textarea[data-editor]").forEach(crear));
})();
