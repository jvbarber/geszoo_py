/* GesZoo · aplicación de tableta (PWA) para trabajar sin conexión.
 *
 * Flujo: vincular la tableta (código de la web) → descargar los datos del equipo →
 * cada persona entra con su PIN → anota (todo va a una cola local) → al haber conexión
 * se envía la cola y se vuelven a descargar los datos.
 *
 * Lo que se ve en pantalla = datos descargados + lo pendiente de la cola (vista()).
 * Sin JavaScript en línea ni estilos en línea (CSP estricta): eventos delegados por
 * atributos data-accion / data-form y clases CSS.
 */
(() => {
  "use strict";

  const CONFIG = JSON.parse(document.getElementById("gz-config").textContent);
  const A = window.GZAlmacen;
  const S = window.GZSync;
  S.configurar(CONFIG.api);
  const raiz = document.getElementById("app");

  const E = {
    token: null, datos: null, cola: [], estado: {}, usuario: null, idioma: "es", revocada: false,
    sincronizando: false, ultimaActividad: Date.now(), fotosForm: [], idiomaInicio: null,
  };

  // --- textos e utilidades ---------------------------------------------------------------------
  function t(clave, params) {
    let s = (CONFIG.textos[E.idioma] || {})[clave] ?? CONFIG.textos.es[clave] ?? clave;
    if (params) s = s.replace(/%\((\w+)\)s/g, (_m, k) => (params[k] ?? ""));
    return s;
  }
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pad = (n) => String(n).padStart(2, "0");
  const ahora = () => new Date(Date.now() + (E.estado.desfase || 0));
  const isoFecha = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const hoy = () => isoFecha(ahora());
  const fmtFecha = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "");
  const fmtFechaHora = (iso) => {
    if (!iso) return "";
    const d = new Date(iso);
    return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };
  const horaActual = () => { const d = ahora(); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const localMinutos = (d) => `${isoFecha(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const numero = (v) => { const n = parseFloat(String(v ?? "").replace(",", ".")); return Number.isFinite(n) ? n : null; };
  const fmtNum = (v, dec = 3) => {
    const n = numero(v);
    return n === null ? "" : n.toLocaleString(E.idioma === "en" ? "en-GB" : "es-ES", { maximumFractionDigits: dec });
  };
  const sumarDias = (iso, n) => { const d = new Date(`${iso}T12:00:00`); d.setDate(d.getDate() + n); return isoFecha(d); };
  const puede = (codigo) => !!(E.usuario && E.usuario.permisos.includes(codigo));
  const individuo = (id) => (E.datos?.individuos || []).find((i) => i.id === Number(id));
  const nombreIndividuo = (id) => individuo(id)?.nombre || "?";
  const nombreUsuario = (id) => (E.datos?.usuarios || []).find((u) => u.id === id)?.nombre || "";
  const enVentana = (fecha) => fecha >= E.datos.servidor.corregir_desde;
  const fechaLocal = (iso) => (iso ? isoFecha(new Date(iso)) : "");
  const categoriaSesion = (s) => s.categoria
    || (E.datos.tipos_actividad.find((x) => x.id === Number(s.tipo)) || {}).categoria || "actividad";
  const icono = (n) => `<i class="ti ti-${n}"></i>`;

  function aviso(texto, tipo = "info") {
    const el = document.getElementById("aviso");
    el.textContent = texto;
    el.className = `gz-aviso visible gz-aviso-${tipo}`;
    clearTimeout(aviso.reloj);
    aviso.reloj = setTimeout(() => { el.className = "gz-aviso"; }, tipo === "error" ? 6000 : 3000);
  }

  // --- ruta ---------------------------------------------------------------------------------------
  function ruta() {
    const [camino, consulta] = (location.hash.slice(1) || "/inicio").split("?");
    return { camino, p: Object.fromEntries(new URLSearchParams(consulta || "")) };
  }
  const ir = (destino) => { if (location.hash === `#${destino}`) pintar(); else location.hash = destino; };

  // --- carga -----------------------------------------------------------------------------------------
  async function recargar() {
    [E.token, E.datos, E.cola, E.estado, E.revocada, E.idiomaInicio] = await Promise.all([
      A.leer("token"), A.leer("datos"), A.cola(), A.leer("estado"), A.leer("revocada"), A.leer("idioma")]);
    E.estado = E.estado || {};
    if (E.usuario && E.datos) {
      const actualizado = E.datos.usuarios.find((u) => u.id === E.usuario.id);
      E.usuario = actualizado || null;  // sin PIN, de baja o sin acceso: fuera
    }
    if (!E.usuario) E.idioma = E.idiomaInicio || (navigator.language || "es").slice(0, 2);
    if (!CONFIG.textos[E.idioma]) E.idioma = "es";
  }

  // --- vista: datos descargados + cola pendiente ------------------------------------------------------
  const COLECCION = {
    peso: "pesos", control: "controles", sesion: "sesiones", observacion: "observaciones", lesion: "lesiones",
    alimentacion: "alimentacion", administracion: "administraciones", enriquecimiento: "enriquecimiento",
  };
  const SIN_COPIA = new Set(["id", "ref", "base", "lesion_ref"]);

  function vista() {
    const d = E.datos || {};
    const V = {};
    Object.values(COLECCION).forEach((n) => { V[n] = JSON.parse(JSON.stringify(d[n] || [])); });
    V.fotos = [];
    const coincide = (x, datos) => (datos.id != null && datos.id !== "" && x.id === Number(datos.id))
      || (datos.ref && x._ref === datos.ref);
    const copiar = (destino, datos) => Object.entries(datos).forEach(([k, v]) => { if (!SIN_COPIA.has(k)) destino[k] = v; });
    const todosSeguimientos = () => V.lesiones.flatMap((l) => (l.seguimientos = l.seguimientos || []));
    for (const op of E.cola) {
      const [clase, accion] = op.tipo.split(".");
      const marca = { _pendiente: true, _op: op.uuid, _estado: op.estado };
      if (clase === "foto") { if (accion === "subir") V.fotos.push(op); continue; }
      if (clase === "seguimiento") {
        if (accion === "crear") {
          const l = V.lesiones.find((x) => coincide(x, { id: op.datos.lesion, ref: op.datos.lesion_ref }));
          if (l) (l.seguimientos = l.seguimientos || []).push({ ...op.datos, id: null, _ref: op.uuid, lesion: l.id,
            fotos: 0, usuario: nombreUsuario(op.usuario), usuario_id: op.usuario, ...marca });
        } else {
          const s = todosSeguimientos().find((x) => coincide(x, op.datos));
          if (!s) continue;
          if (accion === "borrar") V.lesiones.forEach((l) => { l.seguimientos = l.seguimientos.filter((x) => x !== s); });
          else { copiar(s, op.datos); Object.assign(s, marca); }
        }
        continue;
      }
      const lista = V[COLECCION[clase]];
      if (!lista) continue;
      if (accion === "crear") {
        lista.unshift({ ...op.datos, id: null, _ref: op.uuid, fotos: 0, seguimientos: [], incidencias: null,
          usuario: nombreUsuario(op.usuario), usuario_id: op.usuario, ...marca });
        continue;
      }
      const i = lista.findIndex((x) => coincide(x, op.datos));
      if (i < 0) continue;
      if (accion === "borrar") lista.splice(i, 1);
      else { copiar(lista[i], op.datos); Object.assign(lista[i], marca); }
    }
    return V;
  }

  function fotosDe(V, destino, registro) {
    return V.fotos.filter((op) => op.datos.destino === destino
      && ((registro.id != null && Number(op.datos.id) === registro.id) || (registro._ref && op.datos.ref === registro._ref)));
  }

  // --- cola: anotar, guardar, borrar ------------------------------------------------------------------
  function registrarSegundoPlano() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.ready.then((reg) => reg.sync && reg.sync.register("geszoo-enviar")).catch(() => {});
    }
  }

  async function encolar(tipo, datos, foto) {
    const op = { uuid: crypto.randomUUID(), tipo, usuario: E.usuario.id, momento: ahora().toISOString(), datos,
                 estado: "pendiente", error: "", intentos: 0 };
    if (foto) await A.ponerOperacionConFoto(op, foto); else await A.ponerOperacion(op);
    return op;
  }

  async function reescribir(op, datos, cambiarUsuario) {
    op.datos = datos;
    op.estado = "pendiente";
    op.error = "";
    op.campos = {};
    op.actual = null;
    if (cambiarUsuario) op.usuario = E.usuario.id;
    await A.ponerOperacion(op);
    // Lo que dependía de esta operación se puede volver a intentar.
    for (const otra of E.cola) {
      if (otra.estado === "error" && (otra.datos.ref === op.uuid || otra.datos.lesion_ref === op.uuid)) {
        otra.estado = "pendiente";
        await A.ponerOperacion(otra);
      }
    }
    return op;
  }

  /* Guarda un registro: nuevo → «crear»; creado sin conexión y aún sin enviar → se
     reescribe esa misma operación; existente → «editar» con la versión que se vio. */
  async function guardarRegistro(clase, registro, datos) {
    if (!registro) return encolar(`${clase}.crear`, datos);
    if (registro.id == null && registro._ref) {
      const op = await A.operacion(registro._ref);
      if (op) return reescribir(op, { ...datos }, false);
    }
    const previa = E.cola.find((o) => o.tipo === `${clase}.editar` && Number(o.datos.id) === registro.id);
    if (previa) return reescribir(previa, { ...datos, id: registro.id, base: previa.datos.base }, true);
    return encolar(`${clase}.editar`, { ...datos, id: registro.id, base: registro.modificado });
  }

  async function anotar(clase, fila, datos) {
    const previa = E.cola.find((o) => o.tipo === `${clase}.anotar` && Number(o.datos.id) === fila.id);
    if (previa) return reescribir(previa, { ...datos, id: fila.id, base: previa.datos.base }, true);
    return encolar(`${clase}.anotar`, { ...datos, id: fila.id, base: fila.modificado });
  }

  async function descartarConDependientes(uuid) {
    await A.quitarOperacion(uuid);
    for (const otra of E.cola) {
      if (otra.datos.ref === uuid || otra.datos.lesion_ref === uuid) await descartarConDependientes(otra.uuid);
    }
  }

  async function borrarRegistro(clase, registro) {
    if (registro.id == null && registro._ref) return descartarConDependientes(registro._ref);
    const previa = E.cola.find((o) => o.tipo === `${clase}.editar` && Number(o.datos.id) === registro.id);
    if (previa) await A.quitarOperacion(previa.uuid);
    return encolar(`${clase}.borrar`, { id: registro.id, base: previa ? previa.datos.base : registro.modificado });
  }

  async function encolarFotos(destino, registro) {
    for (const f of E.fotosForm) {
      const datos = { destino, fecha_hora: ahora().toISOString(), nota: "" };
      if (registro.id != null) datos.id = registro.id; else datos.ref = registro._ref || registro.uuid;
      await encolar("foto.subir", datos, f.blob);
    }
    limpiarFotosForm();
  }

  function limpiarFotosForm() {
    E.fotosForm.forEach((f) => URL.revokeObjectURL(f.url));
    E.fotosForm = [];
  }

  async function reducirFoto(archivo) {
    try {
      const bmp = await createImageBitmap(archivo, { imageOrientation: "from-image" });
      const escala = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
      const lienzo = document.createElement("canvas");
      lienzo.width = Math.round(bmp.width * escala);
      lienzo.height = Math.round(bmp.height * escala);
      lienzo.getContext("2d").drawImage(bmp, 0, 0, lienzo.width, lienzo.height);
      bmp.close?.();
      const blob = await new Promise((r) => lienzo.toBlob(r, "image/jpeg", 0.85));
      return blob || archivo;
    } catch (_e) {
      return archivo;  // el servidor la reduce igualmente
    }
  }

  async function tras_guardar(mensaje, destino) {
    await recargar();
    aviso(mensaje || t("guardado"), "exito");
    registrarSegundoPlano();
    programarEnvio();
    if (destino) ir(destino); else pintar();
  }

  // --- sincronización -------------------------------------------------------------------------------------
  let relojEnvio = null;
  function programarEnvio() {
    clearTimeout(relojEnvio);
    relojEnvio = setTimeout(() => { if (navigator.onLine) sincronizar(false); }, 4000);
  }

  async function sincronizar(manual) {
    if (E.sincronizando || !E.token) return;
    E.sincronizando = true;
    pintarEstado();
    try {
      const r = await S.sincronizar();
      if (!r.ocupado) {
        const problemas = r.errores + r.conflictos;
        if (problemas) aviso(t("sync_con_problemas", { n: problemas }), "error");
        else if (manual) aviso(r.aplicadas ? t("sync_enviados", { n: r.aplicadas }) : t("sync_al_dia"), "exito");
      }
    } catch (e) {
      if (e instanceof S.NoAutorizado) E.revocada = true;
      else if (manual) aviso(t("sin_conexion"), "error");
    } finally {
      E.sincronizando = false;
      const usuarioAntes = E.usuario;
      await recargar();
      if (usuarioAntes && !E.usuario) aviso(t("usuario_ya_no"), "error");
      // No se repinta un formulario a medias: solo la barra de estado.
      if (document.querySelector("form[data-form]:not([data-form=vincular])") && E.usuario && !E.revocada) pintarEstado();
      else pintar();
    }
  }

  // --- bloqueo por inactividad -------------------------------------------------------------------------------
  ["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, () => { E.ultimaActividad = Date.now(); },
                                                                       { passive: true }));
  setInterval(() => {
    const minutos = E.datos?.servidor?.bloqueo_minutos || 5;
    if (E.usuario && Date.now() - E.ultimaActividad > minutos * 60000) bloquear();
  }, 15000);

  function bloquear() {
    E.usuario = null;
    limpiarFotosForm();
    E.idioma = E.idiomaInicio || E.idioma;
    ir("/inicio");
  }

  // --- pintar -----------------------------------------------------------------------------------------------
  function pintar() {
    document.documentElement.lang = E.idioma;
    if (!E.token || E.revocada) return pintarVincular();
    if (!E.datos) return pintarPrimeraCarga();
    if (!E.usuario) return ruta().camino === "/pin" ? pintarPin() : pintarUsuarios();
    const { camino, p } = ruta();
    const pantallas = {
      "/inicio": pantallaInicio, "/individuos": pantallaIndividuos, "/individuo": pantallaIndividuo,
      "/hoja": pantallaHoja, "/controles": pantallaControles, "/sesiones": pantallaSesiones,
      "/enriquecimiento": pantallaEnriquecimiento, "/lesiones": pantallaLesiones, "/lesion": pantallaLesion,
      "/pendientes": pantallaPendientes, "/ajustes": pantallaAjustes,
      "/form/peso": formPeso, "/form/observacion": formObservacion, "/form/lesion": formLesion,
      "/form/seguimiento": formSeguimiento, "/form/control": formControl, "/form/sesion": formSesion,
      "/form/foto": formFoto,
    };
    const V = vista();
    const contenido = (pantallas[camino] || pantallaInicio)(V, p);
    raiz.innerHTML = `${barra()}<main class="gz-contenido">${contenido}</main>`;
    pintarEstado();
    window.scrollTo(0, 0);
  }

  function barra() {
    const d = E.datos.dispositivo;
    return `<header class="gz-barra">
      <a class="gz-marca" href="#/inicio">${icono("paw")}<span>${esc(d.equipo)}</span></a>
      <div id="gz-estado" class="gz-estado"></div>
      <button class="btn gz-boton-barra" data-accion="sincronizar" aria-label="${esc(t("sincronizar"))}">${icono("refresh")}</button>
      <button class="btn gz-boton-barra gz-usuario" data-accion="bloquear">${icono("user")}<span>${esc(E.usuario.nombre)}</span>${icono("lock")}</button>
    </header>`;
  }

  function pintarEstado() {
    const el = document.getElementById("gz-estado");
    if (!el) return;
    const pendientes = E.cola.filter((o) => o.estado === "pendiente").length;
    const problemas = E.cola.length - pendientes;
    const red = navigator.onLine
      ? `<span class="gz-red en-linea">${icono("wifi")}</span>`
      : `<span class="gz-red sin-red">${icono("wifi-off")} ${esc(t("sin_conexion_corto"))}</span>`;
    let cola = `<span class="gz-pildora gz-ok">${icono("check")} ${esc(t("al_dia"))}</span>`;
    if (E.sincronizando) cola = `<span class="gz-pildora gz-info"><span class="spinner-border spinner-border-sm"></span> ${esc(t("sincronizando"))}</span>`;
    else if (problemas) cola = `<a href="#/pendientes" class="gz-pildora gz-mal">${icono("alert-triangle")} ${esc(t("n_revisar", { n: problemas }))}</a>`;
    else if (pendientes) cola = `<a href="#/pendientes" class="gz-pildora gz-espera">${icono("clock")} ${esc(t("n_pendientes", { n: pendientes }))}</a>`;
    const ultima = E.estado.ultima ? `<span class="gz-ultima">${esc(t("ultima_sync"))} ${esc(fmtFechaHora(E.estado.ultima))}</span>` : "";
    el.innerHTML = `${red}${cola}${ultima}`;
  }

  // --- vincular, primera carga, usuarios y PIN -----------------------------------------------------------
  function pantallaSuelta(contenido) {
    raiz.innerHTML = `<main class="gz-suelta"><div class="gz-logo">${icono("paw")} GesZoo</div>${contenido}</main>`;
  }

  function selectorIdioma() {
    return `<div class="gz-idiomas">${CONFIG.idiomas.map((i) =>
      `<button class="btn btn-sm ${i.codigo === E.idioma ? "btn-primary" : ""}" data-accion="idioma" data-idioma="${i.codigo}">${esc(i.nombre)}</button>`).join("")}</div>`;
  }

  function pintarVincular() {
    const pendientes = E.cola.length;
    pantallaSuelta(`<div class="card gz-tarjeta-suelta"><div class="card-body">
      <h2>${esc(E.revocada ? t("tableta_revocada") : t("vincular_titulo"))}</h2>
      <p class="text-secondary">${esc(E.revocada ? t("tableta_revocada_texto") : t("vincular_texto"))}</p>
      ${pendientes ? `<div class="alert alert-warning">${esc(t("vincular_cola", { n: pendientes }))}</div>` : ""}
      <form data-form="vincular" autocomplete="off">
        <input class="form-control form-control-lg gz-codigo" name="codigo" placeholder="XXXXX-XXXXX" required
               autocapitalize="characters" spellcheck="false" maxlength="13">
        <button class="btn btn-primary btn-lg w-100 mt-3" type="submit">${icono("link")} ${esc(t("vincular"))}</button>
      </form>
    </div></div>${selectorIdioma()}`);
  }

  function pintarPrimeraCarga() {
    pantallaSuelta(`<div class="card gz-tarjeta-suelta"><div class="card-body text-center">
      <h2>${esc(t("primera_carga"))}</h2><p class="text-secondary">${esc(t("primera_carga_texto"))}</p>
      <button class="btn btn-primary btn-lg" data-accion="sincronizar">${icono("download")} ${esc(t("descargar_datos"))}</button>
    </div></div>`);
  }

  function iniciales(nombre) {
    return esc(nombre.split(/\s+/).filter(Boolean).slice(0, 2).map((x) => x[0]).join("").toUpperCase());
  }

  function pintarUsuarios() {
    const usuarios = E.datos.usuarios;
    const lista = usuarios.length ? usuarios.map((u) => `<button class="gz-persona" data-accion="elegir-usuario" data-id="${u.id}">
        <span class="avatar avatar-lg">${iniciales(u.nombre)}</span><span>${esc(u.nombre)}</span></button>`).join("")
      : `<div class="alert alert-warning">${esc(t("nadie_con_pin"))}</div>`;
    pantallaSuelta(`<div class="gz-equipo">${esc(E.datos.dispositivo.ruta)}</div>
      <h2 class="text-center">${esc(t("quien_eres"))}</h2>
      <div class="gz-personas">${lista}</div>
      <div class="gz-pie-suelta"><span id="gz-estado" class="gz-estado"></span>
        <button class="btn" data-accion="sincronizar">${icono("refresh")} ${esc(t("sincronizar"))}</button></div>
      ${selectorIdioma()}`);
    pintarEstado();
  }

  let pinTecleado = "";
  function pintarPin() {
    const u = E.datos.usuarios.find((x) => x.id === Number(ruta().p.usuario));
    if (!u) return ir("/inicio");
    pinTecleado = "";
    const teclas = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "borrar", "0", "ok"].map((k) => {
      if (k === "borrar") return `<button class="gz-tecla" data-accion="pin-borrar" aria-label="${esc(t("borrar"))}">${icono("backspace")}</button>`;
      if (k === "ok") return `<button class="gz-tecla gz-tecla-ok" data-accion="pin-ok" aria-label="${esc(t("entrar"))}">${icono("arrow-right")}</button>`;
      return `<button class="gz-tecla" data-accion="pin-tecla" data-tecla="${k}">${k}</button>`;
    }).join("");
    pantallaSuelta(`<div class="text-center"><span class="avatar avatar-xl mb-2">${iniciales(u.nombre)}</span>
      <h2>${esc(u.nombre)}</h2><p class="text-secondary">${esc(t("teclea_pin"))}</p>
      <div class="gz-puntos" id="gz-puntos"></div><div class="gz-pin-error" id="gz-pin-error"></div>
      <div class="gz-teclado">${teclas}</div>
      <a class="btn btn-link mt-3" href="#/inicio">${esc(t("cambiar_persona"))}</a></div>`);
    pintarPuntos();
  }

  function pintarPuntos() {
    const el = document.getElementById("gz-puntos");
    if (el) el.innerHTML = Array.from({ length: Math.max(4, pinTecleado.length) }, (_x, i) =>
      `<span class="gz-punto ${i < pinTecleado.length ? "lleno" : ""}"></span>`).join("");
  }

  async function comprobarPin(usuario, pin) {
    const sal = Uint8Array.from(atob(usuario.pin.sal), (c) => c.charCodeAt(0));
    const clave = await crypto.subtle.importKey("raw", new TextEncoder().encode(pin), "PBKDF2", false, ["deriveBits"]);
    const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: sal,
                                                 iterations: usuario.pin.iteraciones }, clave, 256);
    const obtenido = btoa(String.fromCharCode(...new Uint8Array(bits)));
    return obtenido === usuario.pin.verificador;
  }

  async function entrarConPin() {
    const u = E.datos.usuarios.find((x) => x.id === Number(ruta().p.usuario));
    const error = document.getElementById("gz-pin-error");
    if (!u || pinTecleado.length < 4) return;
    const fallos = (await A.leer("fallos")) || {};
    const f = fallos[u.id] || { n: 0, hasta: 0 };
    if (f.hasta > Date.now()) {
      error.textContent = t("pin_bloqueado", { m: Math.ceil((f.hasta - Date.now()) / 60000) });
      pinTecleado = ""; pintarPuntos();
      return;
    }
    error.textContent = "";
    const correcto = await comprobarPin(u, pinTecleado);
    pinTecleado = "";
    if (!correcto) {
      f.n += 1;
      if (f.n >= 5) { f.hasta = Date.now() + 5 * 60000; f.n = 0; }
      fallos[u.id] = f;
      await A.guardar("fallos", fallos);
      error.textContent = f.hasta > Date.now() ? t("pin_bloqueado", { m: 5 }) : t("pin_incorrecto");
      pintarPuntos();
      return;
    }
    delete fallos[u.id];
    await A.guardar("fallos", fallos);
    E.usuario = u;
    E.idioma = CONFIG.textos[u.idioma] ? u.idioma : E.idioma;
    E.ultimaActividad = Date.now();
    ir("/inicio");
  }

  // --- pantallas ----------------------------------------------------------------------------------------------
  const cabecera = (titulo, volver, acciones = "") => `<div class="gz-cabecera">
      ${volver ? `<a class="btn gz-volver" href="#${volver}" aria-label="${esc(t("volver"))}">${icono("arrow-left")}</a>` : ""}
      <h1>${titulo}</h1><div class="gz-acciones">${acciones}</div></div>`;
  const etiquetaPendiente = (r) => (!r._pendiente ? "" : r._estado === "error"
    ? `<span class="badge bg-red-lt">${esc(t("con_error"))}</span>` : r._estado === "conflicto"
      ? `<span class="badge bg-orange-lt">${esc(t("conflicto"))}</span>`
      : `<span class="badge bg-yellow-lt">${esc(t("sin_enviar"))}</span>`);
  const vacio = (texto) => `<div class="gz-vacio">${esc(texto)}</div>`;
  const refParam = (r) => (r.id != null ? `id=${r.id}` : `ref=${r._ref}`);
  const buscarRegistro = (lista, p) => lista.find((x) => (p.id && x.id === Number(p.id)) || (p.ref && x._ref === p.ref));

  function pantallaInicio(V) {
    const h = hoy();
    const lineasHoy = V.alimentacion.filter((r) => r.fecha === h);
    const sinAnotar = lineasHoy.filter((r) => r.consumido_g === null || r.consumido_g === "").length;
    const adminHoy = V.administraciones.filter((a) => a.fecha === h);
    const adminPend = adminHoy.filter((a) => a.administrada === null).length;
    const enrHoy = V.enriquecimiento.filter((s) => s.fecha === h);
    const enrPend = enrHoy.filter((s) => s.realizada === null).length;
    const controlesHoy = V.controles.filter((c) => fechaLocal(c.fecha_hora) === h).length;
    const lesionesAbiertas = V.lesiones.filter((l) => !l.fecha_fin).length;
    const problemas = E.cola.filter((o) => o.estado !== "pendiente").length;
    const tile = (href, ic, titulo, detalle, clase = "") =>
      `<a class="gz-tile ${clase}" href="#${href}">${icono(ic)}<strong>${esc(titulo)}</strong><span>${detalle}</span></a>`;
    const tiles = [];
    if (puede("alimentacion.ver") || puede("medicacion.ver")) {
      tiles.push(tile("/hoja", "clipboard-list", t("hoja_diaria"),
        esc(t("hoja_resumen", { a: sinAnotar, m: adminPend })), sinAnotar + adminPend ? "gz-tile-aviso" : ""));
    }
    if (puede("individuos.ver")) tiles.push(tile("/individuos", "paw", t("individuos"), esc(t("n_individuos", { n: E.datos.individuos.length }))));
    if (puede("controles.crear") || puede("controles.ver")) tiles.push(tile("/controles", "temperature", t("controles"), esc(t("n_controles_hoy", { n: controlesHoy }))));
    if (puede("actividades.ver") || puede("entrenamientos.ver")) tiles.push(tile("/sesiones", "target", t("actividades_entrenos"), esc(t("n_sesiones", { n: V.sesiones.length }))));
    if (puede("enriquecimiento.ver")) tiles.push(tile("/enriquecimiento", "puzzle", t("enriquecimiento"), esc(t("n_por_hacer", { n: enrPend })), enrPend ? "gz-tile-aviso" : ""));
    if (puede("fichas_medicas.ver")) tiles.push(tile("/lesiones", "bandage", t("lesiones"), esc(t("n_abiertas", { n: lesionesAbiertas }))));
    tiles.push(tile("/pendientes", "cloud-upload", t("pendientes"), esc(t("n_en_cola", { n: E.cola.length })), problemas ? "gz-tile-mal" : ""));
    tiles.push(tile("/ajustes", "settings", t("ajustes"), esc(E.datos.dispositivo.nombre)));
    return `${cabecera(esc(t("hola", { n: E.usuario.nombre.split(" ")[0] })), "")}
      <div class="gz-mosaico">${tiles.join("")}</div>`;
  }

  // Individuos ------------------------------------------------------------------------------------------------
  function miniatura(ind, clase = "") {
    return ind.foto ? `<img class="gz-foto-ind ${clase}" src="${ind.foto}" alt="">`
      : `<span class="avatar ${clase === "grande" ? "avatar-xl" : "avatar-lg"}">${iniciales(ind.nombre)}</span>`;
  }

  function pantallaIndividuos(V) {
    const tarjetas = E.datos.individuos.map((i) => {
      const abiertas = V.lesiones.filter((l) => l.individuo === i.id && !l.fecha_fin).length;
      return `<a class="gz-individuo" href="#/individuo?id=${i.id}" data-buscar="${esc(`${i.nombre} ${i.especie}`.toLowerCase())}">
        ${miniatura(i)}<div><strong>${esc(i.nombre)}</strong><div class="text-secondary">${esc(i.especie)}</div>
        <div class="small">${i.ultimo_peso ? `${esc(fmtNum(i.ultimo_peso.kg))} kg · ${esc(fmtFecha(i.ultimo_peso.fecha))}` : ""}</div>
        <div>${abiertas ? `<span class="badge bg-orange-lt">${icono("bandage")} ${abiertas}</span>` : ""}
        ${i.compartido ? `<span class="badge bg-azure-lt">${esc(t("compartido"))}</span>` : ""}</div></div></a>`;
    }).join("");
    return `${cabecera(esc(t("individuos")), "/inicio")}
      <input class="form-control form-control-lg mb-3" type="search" data-filtro placeholder="${esc(t("buscar"))}">
      <div class="gz-rejilla">${tarjetas || vacio(t("sin_individuos"))}</div>`;
  }

  function pantallaIndividuo(V, p) {
    const ind = individuo(p.id);
    if (!ind) return vacio(t("no_encontrado"));
    const acciones = [];
    if (puede("peso.crear")) acciones.push(`<a class="btn btn-primary" href="#/form/peso?individuo=${ind.id}">${icono("scale")} ${esc(t("peso"))}</a>`);
    if (puede("observaciones.crear")) acciones.push(`<a class="btn btn-primary" href="#/form/observacion?individuo=${ind.id}">${icono("eye")} ${esc(t("observacion"))}</a>`);
    if (puede("fichas_medicas.crear")) acciones.push(`<a class="btn btn-outline-danger" href="#/form/lesion?individuo=${ind.id}">${icono("bandage")} ${esc(t("lesion"))}</a>`);
    const pesos = V.pesos.filter((x) => x.individuo === ind.id);
    const obs = V.observaciones.filter((x) => x.individuo === ind.id);
    const les = V.lesiones.filter((x) => x.individuo === ind.id);
    const umbral = ind.umbral ? `<div class="text-secondary">${esc(t("umbral"))}: ${esc(fmtNum(ind.umbral.minimo))}–${esc(fmtNum(ind.umbral.maximo))} kg</div>` : "";
    return `${cabecera(esc(ind.nombre), "/individuos")}
      <div class="card mb-3"><div class="card-body gz-ficha">${miniatura(ind, "grande")}<div>
        <div class="fs-3">${esc(ind.especie)} <span class="text-secondary fst-italic">${esc(ind.cientifico)}</span></div>
        <div>${esc(ind.sexo_nombre)}${ind.edad !== null ? ` · ${esc(t("anios", { n: ind.edad }))}` : ""}${ind.instalacion ? ` · ${esc(ind.instalacion)}` : ""}</div>
        ${ind.ultimo_peso ? `<div>${esc(t("ultimo_peso"))}: <strong>${esc(fmtNum(ind.ultimo_peso.kg))} kg</strong> (${esc(fmtFecha(ind.ultimo_peso.fecha))})</div>` : ""}${umbral}
      </div></div><div class="card-footer gz-botonera">${acciones.join("")}</div></div>
      ${puede("fichas_medicas.ver") ? seccion(t("lesiones"), les.map((l) => filaLesion(l)).join("") || vacio(t("sin_lesiones"))) : ""}
      ${puede("peso.ver") ? seccion(t("pesos_recientes"), pesos.map((x) => filaRegistro(
        `${fmtNum(x.peso_kg)} kg`, fmtFecha(x.fecha), x, puede("peso.editar") && enVentana(x.fecha) ? `#/form/peso?${refParam(x)}` : "", x.notas)).join("") || vacio(t("sin_registros"))) : ""}
      ${puede("observaciones.ver") ? seccion(t("observaciones_recientes"), obs.map((x) => filaRegistro(
        `${esc(t(`cat_${x.categoria}`))}${x.fotos || fotosDe(V, "observacion", x).length ? ` · ${icono("photo")} ${x.fotos + fotosDe(V, "observacion", x).length}` : ""}`,
        fmtFechaHora(x.fecha_hora), x, puede("observaciones.editar") && enVentana(fechaLocal(x.fecha_hora)) ? `#/form/observacion?${refParam(x)}` : "", x.texto, true)).join("") || vacio(t("sin_registros"))) : ""}`;
  }

  const seccion = (titulo, cuerpo) => `<h3 class="gz-seccion">${esc(titulo)}</h3><div class="list-group mb-3">${cuerpo}</div>`;

  function filaRegistro(titulo, fecha, r, enlace, detalle, tituloHtml) {
    const cuerpo = `<div class="d-flex gap-2 align-items-center"><strong>${tituloHtml ? titulo : esc(titulo)}</strong>${etiquetaPendiente(r)}
      <span class="ms-auto text-secondary">${esc(fecha)}</span></div>
      ${detalle ? `<div class="gz-detalle">${esc(detalle)}</div>` : ""}<div class="small text-secondary">${esc(r.usuario || "")}</div>`;
    return enlace ? `<a class="list-group-item list-group-item-action" href="${enlace}">${cuerpo}</a>`
      : `<div class="list-group-item">${cuerpo}</div>`;
  }

  function filaLesion(l) {
    return `<a class="list-group-item list-group-item-action" href="#/lesion?${refParam(l)}">
      <div class="d-flex gap-2 align-items-center"><strong>${esc(nombreIndividuo(l.individuo))} · ${esc(l.zona)}</strong>
      <span class="badge ${l.gravedad === "grave" ? "bg-red-lt" : l.gravedad === "moderada" ? "bg-orange-lt" : "bg-yellow-lt"}">${esc(t(`grav_${l.gravedad}`))}</span>
      ${l.fecha_fin ? `<span class="badge bg-green-lt">${esc(t("alta"))}</span>` : ""}${etiquetaPendiente(l)}
      <span class="ms-auto text-secondary">${esc(fmtFecha(l.fecha_inicio))}</span></div>
      <div class="gz-detalle">${esc(l.descripcion)}</div></a>`;
  }

  // Hoja diaria ---------------------------------------------------------------------------------------------------
  function chipsFechas(base, actual, desde, hasta) {
    const chips = [];
    for (let f = desde; f <= hasta; f = sumarDias(f, 1)) {
      chips.push(`<a class="btn ${f === actual ? "btn-primary" : ""}" href="#${base}?fecha=${f}">${f === hoy() ? esc(t("hoy")) : esc(fmtFecha(f).slice(0, 5))}</a>`);
    }
    return `<div class="gz-fechas">${chips.join("")}</div>`;
  }

  function pantallaHoja(V, p) {
    const s = E.datos.servidor;
    const fecha = p.fecha || hoy();
    const editable = fecha <= hoy() && fecha >= s.corregir_desde;
    const anotaComida = editable && puede("alimentacion.editar");
    const anotaMedicacion = editable && puede("medicacion.editar");
    const lineas = puede("alimentacion.ver") ? V.alimentacion.filter((r) => r.fecha === fecha) : [];
    const admins = puede("medicacion.ver") ? V.administraciones.filter((a) => a.fecha === fecha) : [];
    const ids = [...new Set([...lineas.map((r) => r.individuo), ...admins.map((a) => a.individuo)])];
    const tarjetas = E.datos.individuos.filter((i) => ids.includes(i.id)).map((ind) => {
      const tomas = {};
      lineas.filter((r) => r.individuo === ind.id).forEach((r) => {
        (tomas[r.toma] = tomas[r.toma] || { hora: r.hora, orden: r.orden, lineas: [] }).lineas.push(r);
      });
      const bloquesTomas = Object.entries(tomas).sort((a, b) => a[1].orden - b[1].orden).map(([nombre, tm]) => {
        const filas = tm.lineas.map((r) => `<div class="gz-linea ${r._pendiente ? "gz-sin-enviar" : ""}" data-fila="${r.id}">
            <div class="gz-linea-nombre">${esc(r.alimento)}<div class="small text-secondary">${esc(t("pautado"))}: ${esc(fmtNum(r.pautado_g, 1))} g</div></div>
            ${anotaComida ? `<div class="gz-linea-valor">
              <button class="btn btn-sm" data-accion="consumo-rapido" data-id="${r.id}" data-valor="0">0</button>
              <input class="form-control" inputmode="decimal" data-consumo="${r.id}" value="${esc(r.consumido_g ?? "")}" placeholder="g" aria-label="${esc(t("consumido"))}">
              <button class="btn btn-sm" data-accion="consumo-rapido" data-id="${r.id}" data-valor="${esc(r.pautado_g)}">=</button></div>`
              : `<div class="gz-linea-valor"><strong>${r.consumido_g !== null && r.consumido_g !== "" ? `${esc(fmtNum(r.consumido_g, 1))} g` : "—"}</strong></div>`}
            <div class="gz-linea-estado">${etiquetaPendiente(r)}</div></div>`).join("");
        const completar = anotaComida && tm.lineas.some((r) => r.consumido_g === null || r.consumido_g === "")
          ? `<button class="btn btn-sm" data-accion="completar-toma" data-ids="${tm.lineas.map((r) => r.id).join(",")}">${icono("checks")} ${esc(t("todo_pautado"))}</button>` : "";
        return `<div class="gz-toma"><div class="gz-toma-cabecera"><strong>${esc(nombre)}</strong>${tm.hora ? ` <span class="text-secondary">${esc(tm.hora)}</span>` : ""}<span class="ms-auto">${completar}</span></div>${filas}</div>`;
      }).join("");
      const bloqueAdmins = admins.filter((a) => a.individuo === ind.id).map((a) => `<div class="gz-linea ${a._pendiente ? "gz-sin-enviar" : ""}" data-fila-admin="${a.id}">
          <div class="gz-linea-nombre">${icono(a.tipo === "medicacion" ? "pill" : "leaf")} ${esc(a.producto)}
            <div class="small text-secondary">${esc(a.pauta)}${a.toma ? ` · ${esc(a.toma)}` : ""}${a.veces > 1 ? ` · ${a.numero}/${a.veces}` : ""}</div></div>
          <div class="gz-linea-valor">${anotaMedicacion ? `
            <button class="btn ${a.administrada === true ? "btn-success" : ""}" data-accion="administrar" data-id="${a.id}" data-valor="si">${esc(t("si"))}</button>
            <button class="btn ${a.administrada === false ? "btn-danger" : ""}" data-accion="administrar" data-id="${a.id}" data-valor="no">${esc(t("no"))}</button>`
            : `<strong>${a.administrada === true ? esc(t("si")) : a.administrada === false ? esc(t("no")) : "—"}</strong>`}
            ${a.hora_real ? `<span class="small text-secondary">${esc(a.hora_real)}</span>` : ""}</div>
          <div class="gz-linea-estado">${etiquetaPendiente(a)}</div></div>`).join("");
      return `<div class="card mb-3"><div class="card-header gz-cabecera-ind">${miniatura(ind)}<h3 class="card-title">${esc(ind.nombre)}</h3></div>
        <div class="card-body">${bloquesTomas}${bloqueAdmins ? `<div class="gz-toma"><div class="gz-toma-cabecera"><strong>${esc(t("medicacion_suplementos"))}</strong></div>${bloqueAdmins}</div>` : ""}</div></div>`;
    }).join("");
    const aviso_ = !editable ? `<div class="alert alert-secondary">${esc(fecha > hoy() ? t("dia_futuro") : t("dia_cerrado"))}</div>` : "";
    return `${cabecera(esc(t("hoja_diaria")), "/inicio")}${chipsFechas("/hoja", fecha, s.desde, s.hasta)}${aviso_}
      ${tarjetas || vacio(t("hoja_vacia"))}`;
  }

  // Controles de instalaciones --------------------------------------------------------------------------------------
  function pantallaControles(V) {
    const tarjetas = E.datos.instalaciones.map((inst) => {
      const recientes = V.controles.filter((c) => c.instalacion === inst.id).slice(0, 5);
      const lista = recientes.map((c) => filaRegistro(
        c.incidencias ? `${t("n_fuera_rango", { n: c.incidencias })}` : (c._pendiente ? t("control") : t("correcto")),
        fmtFechaHora(c.fecha_hora), c, puede("controles.editar") && enVentana(fechaLocal(c.fecha_hora)) ? `#/form/control?${refParam(c)}` : "")).join("");
      const boton = puede("controles.crear") && inst.parametros.length
        ? `<a class="btn btn-primary" href="#/form/control?instalacion=${inst.id}">${icono("plus")} ${esc(t("nuevo_control"))}</a>` : "";
      return `<div class="card mb-3"><div class="card-header"><div><h3 class="card-title">${esc(inst.nombre)}</h3>
        <div class="text-secondary small">${esc(inst.tipo_nombre)} · ${esc(inst.subtipo)} · ${esc(inst.parametros.map((x) => x.nombre).join(", ") || t("sin_parametros"))}</div></div>
        <div class="card-actions">${boton}</div></div>${lista ? `<div class="list-group list-group-flush">${lista}</div>` : ""}</div>`;
    }).join("");
    return `${cabecera(esc(t("controles")), "/inicio")}${tarjetas || vacio(t("sin_instalaciones"))}`;
  }

  // Sesiones -----------------------------------------------------------------------------------------------------------
  const moduloCategoria = (c) => (c === "entrenamiento" ? "entrenamientos" : "actividades");

  function pantallaSesiones(V) {
    const botones = ["actividad", "entrenamiento"].filter((c) => puede(`${moduloCategoria(c)}.crear`)).map((c) =>
      `<a class="btn btn-primary" href="#/form/sesion?categoria=${c}">${icono("plus")} ${esc(t(`nueva_${c}`))}</a>`).join("");
    const visibles = V.sesiones.filter((s) => puede(`${moduloCategoria(categoriaSesion(s))}.ver`));
    const lista = visibles.map((s) => {
      const tipo = E.datos.tipos_actividad.find((x) => x.id === Number(s.tipo));
      const nombres = (s.participantes || []).map((x) => nombreIndividuo(x.individuo)).join(", ");
      const editable = puede(`${moduloCategoria(categoriaSesion(s))}.editar`) && enVentana(s.fecha);
      return filaRegistro(`${tipo ? tipo.nombre : s.tipo_nombre || ""}`, `${fmtFecha(s.fecha)} ${s.hora || ""}`, s,
        editable ? `#/form/sesion?${refParam(s)}` : "", nombres);
    }).join("");
    return `${cabecera(esc(t("actividades_entrenos")), "/inicio", botones)}
      <div class="list-group">${lista || vacio(t("sin_sesiones"))}</div>`;
  }

  // Enriquecimiento -------------------------------------------------------------------------------------------------------
  function pantallaEnriquecimiento(V, p) {
    const s = E.datos.servidor;
    const fecha = p.fecha || hoy();
    const editable = fecha <= hoy() && fecha >= s.corregir_desde && puede("enriquecimiento.editar");
    const lista = V.enriquecimiento.filter((x) => x.fecha === fecha).map((x) => `<div class="card mb-3 ${x._pendiente ? "gz-sin-enviar" : ""}" data-fila-enr="${x.id}">
      <div class="card-body"><div class="d-flex gap-2 align-items-start"><div><h3 class="mb-1">${esc(x.actividad)}</h3>
        <span class="badge bg-purple-lt">${esc(x.tipo_nombre)}</span> <span class="text-secondary small">${esc(x.plan)}</span></div>
        <span class="ms-auto">${etiquetaPendiente(x)}</span></div>
        ${x.descripcion ? `<p class="mt-2 mb-1">${esc(x.descripcion)}</p>` : ""}
        ${x.materiales ? `<div class="small text-secondary">${icono("tools")} ${esc(x.materiales)}</div>` : ""}
        ${editable ? `<div class="gz-botonera mt-3">
          <button class="btn ${x.realizada === true ? "btn-success" : ""}" data-accion="enr-realizada" data-id="${x.id}" data-valor="si">${icono("check")} ${esc(t("realizada"))}</button>
          <button class="btn ${x.realizada === false ? "btn-danger" : ""}" data-accion="enr-realizada" data-id="${x.id}" data-valor="no">${icono("x")} ${esc(t("no_realizada"))}</button>
          <span class="gz-estrellas">${[1, 2, 3, 4, 5].map((n) => `<button class="btn btn-sm ${Number(x.valoracion) === n ? "btn-warning" : ""}" data-accion="enr-valoracion" data-id="${x.id}" data-valor="${n}">${n}</button>`).join("")}</span></div>
          <input class="form-control mt-2" data-enr-notas="${x.id}" value="${esc(x.notas || "")}" placeholder="${esc(t("notas"))}">`
          : `<div class="mt-2">${x.realizada === true ? esc(t("realizada")) : x.realizada === false ? esc(t("no_realizada")) : "—"}${x.valoracion ? ` · ${esc(t("respuesta"))} ${x.valoracion}/5` : ""}${x.notas ? ` · ${esc(x.notas)}` : ""}</div>`}
      </div></div>`).join("");
    return `${cabecera(esc(t("enriquecimiento")), "/inicio")}${chipsFechas("/enriquecimiento", fecha, s.desde, s.hasta)}${lista || vacio(t("sin_enriquecimiento"))}`;
  }

  // Lesiones ---------------------------------------------------------------------------------------------------------
  function pantallaLesiones(V) {
    const abiertas = V.lesiones.filter((l) => !l.fecha_fin);
    const cerradas = V.lesiones.filter((l) => l.fecha_fin);
    const nueva = puede("fichas_medicas.crear") ? `<a class="btn btn-outline-danger" href="#/form/lesion">${icono("plus")} ${esc(t("nueva_lesion"))}</a>` : "";
    return `${cabecera(esc(t("lesiones")), "/inicio", nueva)}
      ${seccion(t("en_seguimiento"), abiertas.map(filaLesion).join("") || vacio(t("sin_lesiones_abiertas")))}
      ${cerradas.length ? seccion(t("altas_recientes"), cerradas.map(filaLesion).join("")) : ""}`;
  }

  function pantallaLesion(V, p) {
    const l = buscarRegistro(V.lesiones, p);
    if (!l) return vacio(t("no_encontrado"));
    const fotosPend = fotosDe(V, "lesion", l).length;
    const acciones = [];
    if (puede("fichas_medicas.editar") && !l.fecha_fin) acciones.push(`<a class="btn btn-primary" href="#/form/seguimiento?${l.id != null ? `lesion=${l.id}` : `lesion_ref=${l._ref}`}">${icono("notes")} ${esc(t("seguimiento"))}</a>`);
    if (puede("fichas_medicas.editar") || puede("fichas_medicas.crear")) acciones.push(`<a class="btn" href="#/form/foto?destino=lesion&${refParam(l)}">${icono("camera")} ${esc(t("foto"))}</a>`);
    if (puede("fichas_medicas.editar") && enVentana(l.fecha_inicio)) acciones.push(`<a class="btn" href="#/form/lesion?${refParam(l)}">${icono("pencil")} ${esc(t("editar"))}</a>`);
    const seguimientos = (l.seguimientos || []).slice().sort((a, b) => (a.fecha < b.fecha ? 1 : -1)).map((s) => {
      const n = (s.fotos || 0) + fotosDe(V, "seguimiento", s).length;
      const editable = puede("fichas_medicas.editar") && enVentana(s.fecha);
      const extra = editable ? `<a class="btn btn-sm" href="#/form/seguimiento?${refParam(s)}">${icono("pencil")}</a>
        <a class="btn btn-sm" href="#/form/foto?destino=seguimiento&${refParam(s)}">${icono("camera")}</a>` : "";
      return `<div class="list-group-item"><div class="d-flex gap-2 align-items-center"><strong>${esc(fmtFecha(s.fecha))}</strong>${etiquetaPendiente(s)}
        ${n ? `<span class="badge bg-azure-lt">${icono("photo")} ${n}</span>` : ""}<span class="ms-auto">${extra}</span></div>
        <div class="gz-detalle">${esc(s.evolucion)}</div>${s.tratamiento ? `<div class="small">${esc(t("tratamiento"))}: ${esc(s.tratamiento)}</div>` : ""}
        <div class="small text-secondary">${esc(s.usuario || "")}</div></div>`;
    }).join("");
    return `${cabecera(`${esc(nombreIndividuo(l.individuo))} · ${esc(l.zona)}`, "/lesiones")}
      <div class="card mb-3"><div class="card-body">
        <div class="d-flex gap-2 flex-wrap"><span class="badge bg-orange-lt">${esc(t(`grav_${l.gravedad}`))}</span>
          <span>${esc(fmtFecha(l.fecha_inicio))}</span>${l.fecha_fin ? `<span class="badge bg-green-lt">${esc(t("alta"))} ${esc(fmtFecha(l.fecha_fin))}</span>` : ""}
          ${etiquetaPendiente(l)}${(l.fotos || 0) + fotosPend ? `<span class="badge bg-azure-lt">${icono("photo")} ${(l.fotos || 0) + fotosPend}</span>` : ""}</div>
        <p class="mt-2 mb-1">${esc(l.descripcion)}</p>${l.causa ? `<div class="small text-secondary">${esc(t("causa"))}: ${esc(l.causa)}</div>` : ""}
      </div><div class="card-footer gz-botonera">${acciones.join("")}</div></div>
      ${seccion(t("seguimiento"), seguimientos || vacio(t("sin_seguimientos")))}`;
  }

  // Pendientes -----------------------------------------------------------------------------------------------------------
  function describir(op) {
    const [clase, accion] = op.tipo.split(".");
    const d = op.datos;
    const nombre = t(`op_${clase}`);
    const acc = t(`acc_${accion}`);
    let detalle = "";
    if (d.individuo) detalle = nombreIndividuo(d.individuo);
    if (clase === "peso" && d.peso_kg) detalle += ` · ${fmtNum(d.peso_kg)} kg`;
    if (clase === "control") detalle = E.datos.instalaciones.find((i) => i.id === Number(d.instalacion))?.nombre || "";
    if (clase === "alimentacion") {
      const r = (E.datos.alimentacion || []).find((x) => x.id === Number(d.id));
      if (r) detalle = `${nombreIndividuo(r.individuo)} · ${r.toma} · ${r.alimento}`;
    }
    if (clase === "administracion") {
      const a = (E.datos.administraciones || []).find((x) => x.id === Number(d.id));
      if (a) detalle = `${nombreIndividuo(a.individuo)} · ${a.producto}`;
    }
    if (clase === "enriquecimiento") {
      const s = (E.datos.enriquecimiento || []).find((x) => x.id === Number(d.id));
      if (s) detalle = s.actividad;
    }
    if (clase === "sesion" && d.tipo) {
      const tipo = E.datos.tipos_actividad.find((x) => x.id === Number(d.tipo));
      detalle = [tipo?.nombre, ...(d.participantes || []).map((x) => nombreIndividuo(x.individuo))].filter(Boolean).join(", ");
    }
    if (clase === "foto") detalle = t(`op_${d.destino}`);
    return `${nombre} · ${acc}${detalle ? ` · ${detalle}` : ""}`;
  }

  function enlaceCorregir(op) {
    const [clase, accion] = op.tipo.split(".");
    if (accion === "borrar" || clase === "foto") return "";
    if (["alimentacion", "administracion"].includes(clase)) {
      const lista = clase === "alimentacion" ? E.datos.alimentacion : E.datos.administraciones;
      const fila = lista.find((x) => x.id === Number(op.datos.id));
      return fila ? `#/hoja?fecha=${fila.fecha}` : "";
    }
    if (clase === "enriquecimiento") {
      const fila = E.datos.enriquecimiento.find((x) => x.id === Number(op.datos.id));
      return fila ? `#/enriquecimiento?fecha=${fila.fecha}` : "";
    }
    const param = accion === "crear" ? `ref=${op.uuid}` : `id=${op.datos.id}`;
    return `#/form/${clase}?${param}`;
  }

  function pantallaPendientes() {
    const grupos = { error: [], conflicto: [], pendiente: [] };
    E.cola.forEach((op) => (grupos[op.estado] || grupos.pendiente).push(op));
    const tarjeta = (op) => {
      const corregir = enlaceCorregir(op);
      let botones = "";
      if (op.estado === "error") {
        botones = `${corregir ? `<a class="btn btn-primary" href="${corregir}">${icono("pencil")} ${esc(t("corregir"))}</a>` : ""}
          <button class="btn" data-accion="reintentar" data-uuid="${op.uuid}">${icono("refresh")} ${esc(t("reintentar"))}</button>`;
      } else if (op.estado === "conflicto") {
        botones = `<button class="btn btn-primary" data-accion="mantener" data-uuid="${op.uuid}">${esc(t("mantener_mio"))}</button>`;
      }
      if (op.estado !== "pendiente" || op.tipo !== "foto.subir") {
        botones += `<button class="btn btn-outline-danger" data-accion="descartar" data-uuid="${op.uuid}">${icono("trash")} ${esc(t("descartar"))}</button>`;
      }
      const actual = op.estado === "conflicto" && op.actual
        ? `<div class="small mt-1">${esc(t("ahora_en_servidor"))}: ${esc(resumenActual(op.actual))}</div>` : "";
      return `<div class="list-group-item"><div class="d-flex gap-2"><strong>${esc(describir(op))}</strong>
        <span class="ms-auto text-secondary small">${esc(fmtFechaHora(op.momento))}</span></div>
        <div class="small text-secondary">${esc(nombreUsuario(op.usuario))}</div>
        ${op.error ? `<div class="text-danger mt-1">${esc(op.error === "foto_perdida" ? t("foto_perdida") : op.error)}</div>` : ""}${actual}
        ${botones ? `<div class="gz-botonera mt-2">${botones}</div>` : ""}</div>`;
    };
    const bloque = (clave, lista) => (lista.length ? seccion(t(clave), lista.map(tarjeta).join("")) : "");
    return `${cabecera(esc(t("pendientes")), "/inicio",
      `<button class="btn btn-primary" data-accion="sincronizar">${icono("cloud-upload")} ${esc(t("enviar_ahora"))}</button>`)}
      ${E.cola.length ? "" : vacio(t("nada_pendiente"))}
      ${bloque("con_error_titulo", grupos.error)}${bloque("conflictos_titulo", grupos.conflicto)}${bloque("sin_enviar_titulo", grupos.pendiente)}`;
  }

  function resumenActual(a) {
    const partes = [];
    ["peso_kg", "consumido_g", "texto", "evolucion", "zona", "notas", "observaciones"].forEach((k) => {
      if (a[k]) partes.push(String(a[k]));
    });
    if (a.administrada !== undefined && a.administrada !== null) partes.push(a.administrada ? t("si") : t("no"));
    if (a.realizada !== undefined && a.realizada !== null) partes.push(a.realizada ? t("realizada") : t("no_realizada"));
    if (a.usuario) partes.push(`(${a.usuario})`);
    return partes.join(" · ") || "—";
  }

  // Ajustes -------------------------------------------------------------------------------------------------------------
  function pantallaAjustes() {
    const d = E.datos.dispositivo;
    return `${cabecera(esc(t("ajustes")), "/inicio")}
      <div class="card mb-3"><div class="card-body"><dl class="row mb-0">
        <dt class="col-5">${esc(t("tableta"))}</dt><dd class="col-7">${esc(d.nombre)}</dd>
        <dt class="col-5">${esc(t("equipo"))}</dt><dd class="col-7">${esc(d.ruta)}</dd>
        <dt class="col-5">${esc(t("empresa"))}</dt><dd class="col-7">${esc(d.empresa)}</dd>
        <dt class="col-5">${esc(t("ultima_sync"))}</dt><dd class="col-7">${esc(fmtFechaHora(E.estado.ultima) || "—")}</dd>
        <dt class="col-5">${esc(t("version"))}</dt><dd class="col-7">${esc(CONFIG.version)}</dd>
        <dt class="col-5">${esc(t("almacenamiento"))}</dt><dd class="col-7" id="gz-almacenamiento">…</dd>
      </dl></div></div>
      <div class="card mb-3"><div class="card-body"><h3>${esc(t("idioma_inicio"))}</h3>${selectorIdioma()}</div></div>
      <div class="card"><div class="card-body gz-botonera">
        <button class="btn" data-accion="actualizar-app">${icono("download")} ${esc(t("buscar_actualizacion"))}</button>
        <button class="btn btn-outline-danger" data-accion="desvincular">${icono("unlink")} ${esc(t("desvincular"))}</button>
      </div></div>`;
  }

  async function pintarAlmacenamiento() {
    const el = document.getElementById("gz-almacenamiento");
    if (!el || !navigator.storage) return;
    const persistente = navigator.storage.persisted ? await navigator.storage.persisted() : false;
    const est = navigator.storage.estimate ? await navigator.storage.estimate() : null;
    el.textContent = `${persistente ? t("persistente") : t("no_persistente")}${est ? ` · ${Math.round((est.usage || 0) / 1048576)} MB` : ""}`;
  }

  // --- formularios -----------------------------------------------------------------------------------------------------
  function campo(etiqueta, html, error) {
    return `<div class="mb-3"><label class="form-label">${esc(etiqueta)}</label>${html}${error ? `<div class="invalid-feedback d-block">${esc(error)}</div>` : ""}</div>`;
  }

  function errorDe(registro, nombre) {
    if (!registro || !registro._op) return "";
    const op = E.cola.find((o) => o.uuid === registro._op);
    return op?.campos?.[nombre] || "";
  }

  function avisoError(registro) {
    if (!registro || !registro._op) return "";
    const op = E.cola.find((o) => o.uuid === registro._op);
    if (!op || op.estado === "pendiente") return "";
    return `<div class="alert alert-danger">${esc(op.error)}</div>`;
  }

  function selectIndividuo(valor, nombre = "individuo") {
    return `<select class="form-select form-select-lg" name="${nombre}" required><option value="">—</option>${E.datos.individuos.map((i) =>
      `<option value="${i.id}" ${Number(valor) === i.id ? "selected" : ""}>${esc(i.nombre)} · ${esc(i.especie)}</option>`).join("")}</select>`;
  }

  function botonesForm(registro, clase, permisoBorrar, volver) {
    const borrar = registro && puede(permisoBorrar)
      ? `<button type="button" class="btn btn-outline-danger me-auto" data-accion="borrar-registro" data-clase="${clase}">${icono("trash")} ${esc(t("borrar"))}</button>` : "";
    return `<div class="gz-pie-form">${borrar}<a class="btn btn-lg" href="#${volver}">${esc(t("cancelar"))}</a>
      <button class="btn btn-primary btn-lg" type="submit">${icono("device-floppy")} ${esc(t("guardar"))}</button></div>`;
  }

  function bloqueFotos(V, destino, registro, permitido) {
    if (!permitido) return "";
    const previas = registro ? (registro.fotos || 0) + fotosDe(V, destino, registro).length : 0;
    return `<div class="mb-3"><label class="form-label">${esc(t("fotos"))}${previas ? ` <span class="text-secondary">(${esc(t("n_ya_guardadas", { n: previas }))})</span>` : ""}</label>
      <div class="gz-fotos" id="gz-fotos">${E.fotosForm.map((f, i) => `<div class="gz-foto"><img src="${f.url}" alt=""><button type="button" class="btn btn-sm btn-danger" data-accion="quitar-foto" data-i="${i}">${icono("x")}</button></div>`).join("")}</div>
      <label class="btn btn-lg mt-2">${icono("camera")} ${esc(t("hacer_foto"))}<input class="oculto" type="file" accept="image/*" capture="environment" data-foto></label></div>`;
  }

  // Peso
  function formPeso(V, p) {
    const r = p.id || p.ref ? buscarRegistro(V.pesos, p) : null;
    if ((p.id || p.ref) && !r) return vacio(t("no_encontrado"));
    const id = r ? r.individuo : p.individuo;
    const ind = individuo(id);
    const volver = ind ? `/individuo?id=${ind.id}` : "/individuos";
    const umbral = ind?.umbral ? `<div class="form-hint">${esc(t("umbral"))}: ${esc(fmtNum(ind.umbral.minimo))}–${esc(fmtNum(ind.umbral.maximo))} kg</div>` : "";
    return `${cabecera(esc(t(r ? "editar_peso" : "nuevo_peso")), volver)}${avisoError(r)}
      <form data-form="peso" class="card"><div class="card-body">
        ${campo(t("individuo"), r || p.individuo ? `<input type="hidden" name="individuo" value="${esc(id)}"><div class="fs-3">${esc(ind?.nombre || "?")}</div>` : selectIndividuo(id))}
        ${campo(t("fecha"), `<input class="form-control form-control-lg" type="date" name="fecha" required max="${hoy()}" value="${esc(r ? r.fecha : hoy())}">`, errorDe(r, "fecha") || errorDe(r, "__all__"))}
        ${campo(t("peso_kg"), `<input class="form-control form-control-lg" name="peso_kg" inputmode="decimal" required value="${esc(r ? r.peso_kg : "")}">${umbral}`, errorDe(r, "peso_kg"))}
        ${campo(t("notas"), `<input class="form-control" name="notas" maxlength="200" value="${esc(r ? r.notas : "")}">`)}
      </div>${botonesForm(r, "peso", "peso.borrar", volver)}</form>`;
  }

  // Observación
  function formObservacion(V, p) {
    const r = p.id || p.ref ? buscarRegistro(V.observaciones, p) : null;
    if ((p.id || p.ref) && !r) return vacio(t("no_encontrado"));
    const id = r ? r.individuo : p.individuo;
    const volver = id ? `/individuo?id=${id}` : "/individuos";
    const cats = ["comportamiento", "salud", "alimentacion", "instalacion", "otra"];
    return `${cabecera(esc(t(r ? "editar_observacion" : "nueva_observacion")), volver)}${avisoError(r)}
      <form data-form="observacion" class="card"><div class="card-body">
        ${campo(t("individuo"), r || p.individuo ? `<input type="hidden" name="individuo" value="${esc(id)}"><div class="fs-3">${esc(nombreIndividuo(id))}</div>` : selectIndividuo(id))}
        ${campo(t("fecha_hora"), `<input class="form-control form-control-lg" type="datetime-local" name="fecha_hora" required value="${esc(localMinutos(r ? new Date(r.fecha_hora) : ahora()))}">`, errorDe(r, "fecha_hora"))}
        ${campo(t("categoria"), `<select class="form-select form-select-lg" name="categoria">${cats.map((c) => `<option value="${c}" ${r?.categoria === c ? "selected" : ""}>${esc(t(`cat_${c}`))}</option>`).join("")}</select>`)}
        ${campo(t("observacion"), `<textarea class="form-control" name="texto" rows="5" required>${esc(r ? r.texto : "")}</textarea>`, errorDe(r, "texto"))}
        ${bloqueFotos(V, "observacion", r, puede("observaciones.crear"))}
      </div>${botonesForm(r, "observacion", "observaciones.borrar", volver)}</form>`;
  }

  // Lesión
  function formLesion(V, p) {
    const r = p.id || p.ref ? buscarRegistro(V.lesiones, p) : null;
    if ((p.id || p.ref) && !r) return vacio(t("no_encontrado"));
    const id = r ? r.individuo : p.individuo;
    const volver = r ? `/lesion?${refParam(r)}` : id ? `/individuo?id=${id}` : "/lesiones";
    return `${cabecera(esc(t(r ? "editar_lesion" : "nueva_lesion")), volver)}${avisoError(r)}
      <form data-form="lesion" class="card"><div class="card-body">
        ${campo(t("individuo"), r || p.individuo ? `<input type="hidden" name="individuo" value="${esc(id)}"><div class="fs-3">${esc(nombreIndividuo(id))}</div>` : selectIndividuo(id))}
        ${campo(t("fecha"), `<input class="form-control form-control-lg" type="date" name="fecha_inicio" required max="${hoy()}" value="${esc(r ? r.fecha_inicio : hoy())}">`, errorDe(r, "fecha_inicio"))}
        ${campo(t("zona"), `<input class="form-control form-control-lg" name="zona" required maxlength="100" value="${esc(r ? r.zona : "")}">`, errorDe(r, "zona"))}
        ${campo(t("gravedad"), `<div class="btn-group w-100" role="group">${["leve", "moderada", "grave"].map((g) => `
          <input type="radio" class="btn-check" name="gravedad" id="grav-${g}" value="${g}" ${(r ? r.gravedad : "leve") === g ? "checked" : ""}>
          <label class="btn btn-lg" for="grav-${g}">${esc(t(`grav_${g}`))}</label>`).join("")}</div>`)}
        ${campo(t("causa"), `<input class="form-control" name="causa" maxlength="150" value="${esc(r ? r.causa : "")}">`)}
        ${campo(t("descripcion"), `<textarea class="form-control" name="descripcion" rows="4" required>${esc(r ? r.descripcion : "")}</textarea>`, errorDe(r, "descripcion"))}
        ${r ? "" : bloqueFotos(V, "lesion", r, true)}
      </div>${botonesForm(null, "lesion", "", volver)}</form>`;
  }

  // Seguimiento de lesión
  function formSeguimiento(V, p) {
    let r = null;
    let lesion = null;
    if (p.id || p.ref) {
      V.lesiones.forEach((l) => (l.seguimientos || []).forEach((s) => {
        if ((p.id && s.id === Number(p.id)) || (p.ref && s._ref === p.ref)) { r = s; lesion = l; }
      }));
      if (!r) return vacio(t("no_encontrado"));
    } else {
      lesion = buscarRegistro(V.lesiones, { id: p.lesion, ref: p.lesion_ref });
      if (!lesion) return vacio(t("no_encontrado"));
    }
    const volver = `/lesion?${refParam(lesion)}`;
    return `${cabecera(esc(t(r ? "editar_seguimiento" : "nuevo_seguimiento")), volver)}${avisoError(r)}
      <div class="text-secondary mb-2">${esc(nombreIndividuo(lesion.individuo))} · ${esc(lesion.zona)}</div>
      <form data-form="seguimiento" class="card" data-lesion="${lesion.id ?? ""}" data-lesion-ref="${lesion.id == null ? lesion._ref : ""}"><div class="card-body">
        ${campo(t("fecha"), `<input class="form-control form-control-lg" type="date" name="fecha" required max="${hoy()}" value="${esc(r ? r.fecha : hoy())}">`, errorDe(r, "fecha"))}
        ${campo(t("evolucion"), `<textarea class="form-control" name="evolucion" rows="4" required>${esc(r ? r.evolucion : "")}</textarea>`, errorDe(r, "evolucion"))}
        ${campo(t("tratamiento"), `<input class="form-control" name="tratamiento" maxlength="200" value="${esc(r ? r.tratamiento : "")}">`)}
        ${r ? "" : `<label class="form-check mb-3"><input class="form-check-input" type="checkbox" name="alta"><span class="form-check-label">${esc(t("dar_alta"))}</span></label>`}
        ${bloqueFotos(V, "seguimiento", r, true)}
      </div>${botonesForm(r, "seguimiento", "fichas_medicas.borrar", volver)}</form>`;
  }

  // Foto suelta (a una lesión o a un seguimiento ya guardados)
  function formFoto(V, p) {
    let registro = null;
    let volver = "/lesiones";
    if (p.destino === "lesion") {
      registro = buscarRegistro(V.lesiones, p);
      if (registro) volver = `/lesion?${refParam(registro)}`;
    } else if (p.destino === "seguimiento") {
      V.lesiones.forEach((l) => (l.seguimientos || []).forEach((s) => {
        if ((p.id && s.id === Number(p.id)) || (p.ref && s._ref === p.ref)) { registro = s; volver = `/lesion?${refParam(l)}`; }
      }));
    }
    if (!registro) return vacio(t("no_encontrado"));
    return `${cabecera(esc(t("anadir_fotos")), volver)}
      <form data-form="foto" class="card" data-destino="${esc(p.destino)}" data-volver="${esc(volver)}"><div class="card-body">${bloqueFotos(V, p.destino, registro, true)}</div>
      ${botonesForm(null, "foto", "", volver)}</form>`;
  }

  // Control de instalación
  function formControl(V, p) {
    const r = p.id || p.ref ? buscarRegistro(V.controles, p) : null;
    if ((p.id || p.ref) && !r) return vacio(t("no_encontrado"));
    const inst = E.datos.instalaciones.find((i) => i.id === Number(r ? r.instalacion : p.instalacion));
    if (!inst) return vacio(t("no_encontrado"));
    const valores = r ? r.valores || {} : {};
    const filas = inst.parametros.map((par) => {
      const v = valores[String(par.id)];
      const rango = par.minimo !== null || par.maximo !== null
        ? `<div class="form-hint">${esc(t("rango"))}: ${par.minimo !== null ? esc(fmtNum(par.minimo)) : "…"} – ${par.maximo !== null ? esc(fmtNum(par.maximo)) : "…"} ${esc(par.unidad)}</div>` : "";
      const nombre = `p_${par.id}`;
      let control = "";
      if (par.tipo === "numero") {
        control = `<div class="input-group input-group-lg"><input class="form-control" name="${nombre}" inputmode="decimal" ${par.obligatorio ? "required" : ""}
          data-rango-min="${esc(par.minimo ?? "")}" data-rango-max="${esc(par.maximo ?? "")}" value="${esc(v ?? "")}">
          ${par.unidad ? `<span class="input-group-text">${esc(par.unidad)}</span>` : ""}</div>${rango}<div class="gz-fuera oculto">${icono("alert-triangle")} ${esc(t("fuera_rango"))}</div>`;
      } else if (par.tipo === "si_no") {
        control = `<div class="btn-group w-100" role="group">
          <input type="radio" class="btn-check" name="${nombre}" id="${nombre}-si" value="si" ${v === true ? "checked" : ""}><label class="btn btn-lg" for="${nombre}-si">${esc(t("si"))}</label>
          <input type="radio" class="btn-check" name="${nombre}" id="${nombre}-no" value="no" ${v === false ? "checked" : ""}><label class="btn btn-lg" for="${nombre}-no">${esc(t("no"))}</label></div>`;
      } else if (par.tipo === "opcion") {
        control = `<select class="form-select form-select-lg" name="${nombre}" ${par.obligatorio ? "required" : ""}><option value="">—</option>${par.opciones.map((o) =>
          `<option ${v === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
      } else {
        control = `<input class="form-control form-control-lg" name="${nombre}" maxlength="250" ${par.obligatorio ? "required" : ""} value="${esc(v ?? "")}">`;
      }
      return campo(`${par.nombre}${par.obligatorio ? " *" : ""}`, control, errorDe(r, String(par.id)));
    }).join("");
    return `${cabecera(esc(t(r ? "editar_control" : "nuevo_control")), "/controles")}${avisoError(r)}
      <div class="text-secondary mb-2">${esc(inst.nombre)}</div>
      <form data-form="control" class="card" data-instalacion="${inst.id}"><div class="card-body">
        ${campo(t("fecha_hora"), `<input class="form-control form-control-lg" type="datetime-local" name="fecha_hora" required value="${esc(localMinutos(r ? new Date(r.fecha_hora) : ahora()))}">`, errorDe(r, "fecha_hora"))}
        ${filas}
        ${campo(t("notas"), `<textarea class="form-control" name="notas" rows="2">${esc(r ? r.notas : "")}</textarea>`)}
      </div>${botonesForm(r, "control", "controles.borrar", "/controles")}</form>`;
  }

  // Sesión de actividad / entrenamiento
  function filaEvaluacion(indId, ev) {
    const conductas = E.datos.conductas.map((c) => `<option value="${c.id}" ${ev && Number(ev.conducta) === c.id ? "selected" : ""}>${esc(c.nombre)}</option>`).join("");
    const niveles = [1, 2, 3, 4, 5].map((n) => `<option value="${n}" ${ev && Number(ev.nivel) === n ? "selected" : ""}>${n} · ${esc(t(`nivel_${n}`))}</option>`).join("");
    return `<div class="gz-evaluacion" data-evaluacion="${indId}">
      <select class="form-select" data-conducta><option value="">${esc(t("conducta"))}…</option>${conductas}</select>
      <select class="form-select" data-nivel>${niveles}</select>
      <button type="button" class="btn btn-icon" data-accion="quitar-evaluacion" aria-label="${esc(t("borrar"))}">${icono("x")}</button></div>`;
  }

  function formSesion(V, p) {
    const r = p.id || p.ref ? buscarRegistro(V.sesiones, p) : null;
    if ((p.id || p.ref) && !r) return vacio(t("no_encontrado"));
    const categoria = r ? categoriaSesion(r) : (p.categoria === "entrenamiento" ? "entrenamiento" : "actividad");
    const tipos = E.datos.tipos_actividad.filter((x) => x.categoria === categoria);
    const participantes = Object.fromEntries((r?.participantes || []).map((x) => [Number(x.individuo), x]));
    const bloques = E.datos.individuos.map((ind) => {
      const part = participantes[ind.id];
      const evals = categoria === "entrenamiento" ? `<div class="gz-evaluaciones" data-evaluaciones="${ind.id}">
          ${(part?.evaluaciones || []).map((ev) => filaEvaluacion(ind.id, ev)).join("")}</div>
          <button type="button" class="btn btn-sm mt-1" data-accion="anadir-evaluacion" data-individuo="${ind.id}">${icono("plus")} ${esc(t("anadir_conducta"))}</button>` : "";
      return `<div class="gz-participante ${part ? "elegido" : ""}" data-participante="${ind.id}">
        <label class="gz-participante-nombre"><input type="checkbox" class="form-check-input" data-elegir="${ind.id}" ${part ? "checked" : ""}> ${miniatura(ind)} <strong>${esc(ind.nombre)}</strong></label>
        <div class="gz-participante-detalle">
          <div class="d-flex gap-2 flex-wrap align-items-center"><span>${esc(t("valoracion"))}</span>
            <select class="form-select gz-corto" data-valoracion="${ind.id}"><option value="">—</option>${[1, 2, 3, 4, 5].map((n) => `<option ${Number(part?.valoracion) === n ? "selected" : ""}>${n}</option>`).join("")}</select>
            <input class="form-control" data-notas-part="${ind.id}" placeholder="${esc(t("notas"))}" value="${esc(part?.notas || "")}"></div>
          ${evals}</div></div>`;
    }).join("");
    return `${cabecera(esc(t(r ? `editar_${categoria}` : `nueva_${categoria}`)), "/sesiones")}${avisoError(r)}
      <form data-form="sesion" class="card"><div class="card-body">
        ${campo(t("tipo"), `<select class="form-select form-select-lg" name="tipo" required><option value="">—</option>${tipos.map((x) => `<option value="${x.id}" ${Number(r?.tipo) === x.id ? "selected" : ""}>${esc(x.nombre)}</option>`).join("")}</select>`, errorDe(r, "tipo"))}
        <div class="row"><div class="col-6">${campo(t("fecha"), `<input class="form-control form-control-lg" type="date" name="fecha" required max="${hoy()}" value="${esc(r ? r.fecha : hoy())}">`)}</div>
          <div class="col-3">${campo(t("hora"), `<input class="form-control form-control-lg" type="time" name="hora" value="${esc(r ? r.hora || "" : horaActual())}">`)}</div>
          <div class="col-3">${campo(t("duracion_min"), `<input class="form-control form-control-lg" name="duracion_min" inputmode="numeric" value="${esc(r ? r.duracion_min ?? "" : "")}">`)}</div></div>
        ${campo(t("descripcion"), `<textarea class="form-control" name="descripcion" rows="2">${esc(r ? r.descripcion : "")}</textarea>`)}
        <label class="form-label">${esc(t("participantes"))}</label>${errorDe(r, "participantes") ? `<div class="text-danger">${esc(errorDe(r, "participantes"))}</div>` : ""}
        <div class="gz-participantes">${bloques}</div>
      </div>${botonesForm(r, "sesion", `${moduloCategoria(categoria)}.borrar`, "/sesiones")}</form>`;
  }

  // --- guardar formularios ---------------------------------------------------------------------------------------------
  const valoresForm = (form) => Object.fromEntries(new FormData(form).entries());

  async function guardarForm(form) {
    const tipo = form.dataset.form;
    const V = vista();
    const { p } = ruta();
    const f = valoresForm(form);
    if (tipo === "vincular") return vincular(f.codigo);
    if (!form.reportValidity()) return;
    if (tipo === "peso") {
      const r = p.id || p.ref ? buscarRegistro(V.pesos, p) : null;
      const n = numero(f.peso_kg);
      if (n === null || n <= 0) return aviso(t("peso_no_valido"), "error");
      const mismoDia = V.pesos.find((x) => x !== r && x.individuo === Number(f.individuo) && x.fecha === f.fecha);
      if (mismoDia) return aviso(t("peso_ya_existe"), "error");
      await guardarRegistro("peso", r, { individuo: Number(f.individuo), fecha: f.fecha, peso_kg: String(n), notas: f.notas || "" });
      const ind = individuo(f.individuo);
      let mensaje = t("guardado");
      if (ind?.umbral && (n < numero(ind.umbral.minimo) || n > numero(ind.umbral.maximo))) mensaje = t("peso_fuera_umbral");
      return tras_guardar(mensaje, `/individuo?id=${f.individuo}`);
    }
    if (tipo === "observacion") {
      const r = p.id || p.ref ? buscarRegistro(V.observaciones, p) : null;
      const op = await guardarRegistro("observacion", r, { individuo: Number(f.individuo), categoria: f.categoria,
        texto: f.texto, fecha_hora: new Date(f.fecha_hora).toISOString() });
      await encolarFotos("observacion", r || op);
      return tras_guardar(null, `/individuo?id=${f.individuo}`);
    }
    if (tipo === "lesion") {
      const r = p.id || p.ref ? buscarRegistro(V.lesiones, p) : null;
      const op = await guardarRegistro("lesion", r, { individuo: Number(f.individuo), fecha_inicio: f.fecha_inicio,
        zona: f.zona, gravedad: f.gravedad || "leve", causa: f.causa || "", descripcion: f.descripcion });
      if (!r) await encolarFotos("lesion", op);
      const destino = r ? `/lesion?${refParam(r)}` : `/lesion?ref=${op.uuid}`;
      return tras_guardar(null, destino);
    }
    if (tipo === "seguimiento") {
      let r = null;
      V.lesiones.forEach((l) => (l.seguimientos || []).forEach((s) => {
        if ((p.id && s.id === Number(p.id)) || (p.ref && s._ref === p.ref)) r = s;
      }));
      const datos = { fecha: f.fecha, evolucion: f.evolucion, tratamiento: f.tratamiento || "" };
      if (!r) {
        if (form.dataset.lesion) datos.lesion = Number(form.dataset.lesion); else datos.lesion_ref = form.dataset.lesionRef;
        datos.alta = !!f.alta;
      }
      const op = await guardarRegistro("seguimiento", r, datos);
      await encolarFotos("seguimiento", r || op);
      const lesion = form.dataset.lesion ? `id=${form.dataset.lesion}` : form.dataset.lesionRef ? `ref=${form.dataset.lesionRef}` : "";
      return tras_guardar(null, lesion ? `/lesion?${lesion}` : "/lesiones");
    }
    if (tipo === "foto") {
      if (!E.fotosForm.length) return aviso(t("sin_fotos"), "error");
      let registro = null;
      if (form.dataset.destino === "lesion") registro = buscarRegistro(V.lesiones, p);
      else V.lesiones.forEach((l) => (l.seguimientos || []).forEach((s) => {
        if ((p.id && s.id === Number(p.id)) || (p.ref && s._ref === p.ref)) registro = s;
      }));
      if (!registro) return;
      await encolarFotos(form.dataset.destino, registro);
      return tras_guardar(null, form.dataset.volver);
    }
    if (tipo === "control") {
      const r = p.id || p.ref ? buscarRegistro(V.controles, p) : null;
      const inst = E.datos.instalaciones.find((i) => i.id === Number(form.dataset.instalacion));
      const valores = {};
      inst.parametros.forEach((par) => {
        const v = f[`p_${par.id}`];
        if (v !== undefined && v !== "") valores[String(par.id)] = par.tipo === "si_no" ? v === "si" : v;
      });
      const faltan = inst.parametros.filter((par) => par.obligatorio && valores[String(par.id)] === undefined);
      if (faltan.length) return aviso(t("faltan", { campos: faltan.map((x) => x.nombre).join(", ") }), "error");
      await guardarRegistro("control", r, { instalacion: inst.id, fecha_hora: new Date(f.fecha_hora).toISOString(),
                                            notas: f.notas || "", valores });
      return tras_guardar(null, "/controles");
    }
    if (tipo === "sesion") {
      const r = p.id || p.ref ? buscarRegistro(V.sesiones, p) : null;
      const participantes = [...form.querySelectorAll("[data-elegir]:checked")].map((c) => {
        const id = Number(c.dataset.elegir);
        const evaluaciones = [...form.querySelectorAll(`[data-evaluacion="${id}"]`)].map((fila) => ({
          conducta: Number(fila.querySelector("[data-conducta]").value), nivel: Number(fila.querySelector("[data-nivel]").value),
        })).filter((e) => e.conducta);
        return { individuo: id, valoracion: form.querySelector(`[data-valoracion="${id}"]`).value || null,
                 notas: form.querySelector(`[data-notas-part="${id}"]`).value || "", evaluaciones };
      });
      if (!participantes.length) return aviso(t("elige_individuo"), "error");
      await guardarRegistro("sesion", r, { tipo: Number(f.tipo), fecha: f.fecha, hora: f.hora || null,
        duracion_min: f.duracion_min || null, descripcion: f.descripcion || "", participantes });
      return tras_guardar(null, "/sesiones");
    }
  }

  async function vincular(codigo) {
    const boton = raiz.querySelector("button[type=submit]");
    if (boton) boton.disabled = true;
    try {
      await S.vincular(codigo);
      if (navigator.storage?.persist) navigator.storage.persist().catch(() => {});
      await recargar();
      aviso(t("vinculada"), "exito");
      await sincronizar(true);
    } catch (e) {
      aviso(e instanceof S.SinConexion ? t("sin_conexion") : e.message, "error");
      if (boton) boton.disabled = false;
    }
  }

  // --- acciones -------------------------------------------------------------------------------------------------------------
  async function guardarConsumo(id, valor) {
    const fila = vista().alimentacion.find((r) => r.id === id);
    if (!fila) return;
    const texto = String(valor ?? "").trim().replace(",", ".");
    if (texto !== "" && (numero(texto) === null || numero(texto) < 0)) return aviso(t("cantidad_no_valida"), "error");
    if (String(fila.consumido_g ?? "") === texto) return;
    await anotar("alimentacion", fila, { consumido_g: texto === "" ? null : texto, observaciones: fila.observaciones || "" });
    await recargar();
    const el = raiz.querySelector(`[data-fila="${id}"]`);
    if (el) {
      el.classList.add("gz-sin-enviar");
      el.querySelector(".gz-linea-estado").innerHTML = etiquetaPendiente({ _pendiente: true, _estado: "pendiente" });
      const input = el.querySelector("[data-consumo]");
      if (input && document.activeElement !== input) input.value = texto;
    }
    pintarEstado();
    registrarSegundoPlano();
    programarEnvio();
  }

  const acciones = {
    sincronizar: () => sincronizar(true),
    bloquear,
    idioma: async (el) => {
      E.idioma = el.dataset.idioma;
      if (!E.usuario) { E.idiomaInicio = E.idioma; await A.guardar("idioma", E.idioma); }
      else await A.guardar("idioma", el.dataset.idioma);
      pintar();
    },
    "elegir-usuario": (el) => ir(`/pin?usuario=${el.dataset.id}`),
    "pin-tecla": (el) => { if (pinTecleado.length < 8) { pinTecleado += el.dataset.tecla; pintarPuntos(); } },
    "pin-borrar": () => { pinTecleado = pinTecleado.slice(0, -1); pintarPuntos(); },
    "pin-ok": entrarConPin,
    "consumo-rapido": (el) => {
      const input = raiz.querySelector(`[data-consumo="${el.dataset.id}"]`);
      if (input) input.value = el.dataset.valor;
      return guardarConsumo(Number(el.dataset.id), el.dataset.valor);
    },
    "completar-toma": async (el) => {
      const V = vista();
      for (const id of el.dataset.ids.split(",").map(Number)) {
        const fila = V.alimentacion.find((r) => r.id === id);
        if (fila && (fila.consumido_g === null || fila.consumido_g === "")) {
          await anotar("alimentacion", fila, { consumido_g: fila.pautado_g, observaciones: fila.observaciones || "" });
        }
      }
      await tras_guardar(t("toma_completada"));
    },
    administrar: async (el) => {
      const fila = vista().administraciones.find((a) => a.id === Number(el.dataset.id));
      if (!fila) return;
      const valor = el.dataset.valor === "si";
      const nueva = fila.administrada === valor ? null : valor;  // pulsar de nuevo lo deja sin anotar
      await anotar("administracion", fila, { administrada: nueva, hora_real: nueva ? horaActual() : null, notas: fila.notas || "" });
      await tras_guardar(t("anotado"));
    },
    "enr-realizada": async (el) => {
      const fila = vista().enriquecimiento.find((s) => s.id === Number(el.dataset.id));
      if (!fila) return;
      const valor = el.dataset.valor === "si";
      await anotar("enriquecimiento", fila, { realizada: fila.realizada === valor ? null : valor,
                                              valoracion: fila.valoracion, notas: fila.notas || "" });
      await tras_guardar(t("anotado"));
    },
    "enr-valoracion": async (el) => {
      const fila = vista().enriquecimiento.find((s) => s.id === Number(el.dataset.id));
      if (!fila) return;
      const n = Number(el.dataset.valor);
      await anotar("enriquecimiento", fila, { realizada: fila.realizada ?? true, valoracion: Number(fila.valoracion) === n ? null : n,
                                              notas: fila.notas || "" });
      await tras_guardar(t("anotado"));
    },
    "borrar-registro": async (el) => {
      if (!window.confirm(t("confirmar_borrar"))) return;
      const clase = el.dataset.clase;
      const V = vista();
      const { p } = ruta();
      let r = null;
      if (clase === "seguimiento") {
        V.lesiones.forEach((l) => (l.seguimientos || []).forEach((s) => {
          if ((p.id && s.id === Number(p.id)) || (p.ref && s._ref === p.ref)) r = s;
        }));
      } else {
        r = buscarRegistro(V[COLECCION[clase]], p);
      }
      if (!r) return;
      await borrarRegistro(clase, r);
      limpiarFotosForm();
      const volver = raiz.querySelector(".gz-pie-form a.btn")?.getAttribute("href")?.slice(1) || "/inicio";
      await tras_guardar(t("borrado"), volver);
    },
    "quitar-foto": (el) => {
      const [f] = E.fotosForm.splice(Number(el.dataset.i), 1);
      if (f) URL.revokeObjectURL(f.url);
      el.closest(".gz-foto").remove();
      raiz.querySelectorAll("[data-accion=quitar-foto]").forEach((b, i) => { b.dataset.i = i; });
    },
    "anadir-evaluacion": (el) => {
      const cont = raiz.querySelector(`[data-evaluaciones="${el.dataset.individuo}"]`);
      cont.insertAdjacentHTML("beforeend", filaEvaluacion(el.dataset.individuo, null));
    },
    "quitar-evaluacion": (el) => el.closest(".gz-evaluacion").remove(),
    reintentar: async (el) => {
      const op = E.cola.find((o) => o.uuid === el.dataset.uuid);
      if (op) await reescribir(op, op.datos, false);
      await tras_guardar(t("se_reintentara"));
    },
    mantener: async (el) => {
      const op = E.cola.find((o) => o.uuid === el.dataset.uuid);
      if (!op) return;
      if (!op.actual) { aviso(t("ya_no_existe"), "error"); return; }
      await reescribir(op, { ...op.datos, base: op.actual.modificado }, false);
      await tras_guardar(t("se_reintentara"));
    },
    descartar: async (el) => {
      if (!window.confirm(t("confirmar_descartar"))) return;
      await descartarConDependientes(el.dataset.uuid);
      await tras_guardar(t("descartado"));
    },
    "actualizar-app": async () => {
      const reg = await navigator.serviceWorker?.getRegistration();
      if (!reg) return aviso(t("sin_service_worker"), "error");
      await reg.update().catch(() => {});
      aviso(t("actualizacion_buscada"));
    },
    desvincular: async () => {
      if (E.cola.length) return aviso(t("desvincular_con_cola"), "error");
      if (!window.confirm(t("confirmar_desvincular"))) return;
      await A.vaciarTodo();
      E.usuario = null;
      await recargar();
      ir("/inicio");
    },
  };

  // --- eventos delegados ---------------------------------------------------------------------------------------------------
  raiz.addEventListener("click", (ev) => {
    const el = ev.target.closest("[data-accion]");
    if (!el || !raiz.contains(el)) return;
    const accion = acciones[el.dataset.accion];
    if (!accion) return;
    ev.preventDefault();
    Promise.resolve(accion(el)).catch((e) => aviso(String(e?.message || e), "error"));
  });

  raiz.addEventListener("submit", (ev) => {
    const form = ev.target.closest("form[data-form]");
    if (!form) return;
    ev.preventDefault();
    Promise.resolve(guardarForm(form)).catch((e) => aviso(String(e?.message || e), "error"));
  });

  raiz.addEventListener("change", async (ev) => {
    const el = ev.target;
    if (el.matches("[data-consumo]")) return guardarConsumo(Number(el.dataset.consumo), el.value);
    if (el.matches("[data-enr-notas]")) {
      const fila = vista().enriquecimiento.find((s) => s.id === Number(el.dataset.enrNotas));
      if (fila && (fila.notas || "") !== el.value) {
        await anotar("enriquecimiento", fila, { realizada: fila.realizada, valoracion: fila.valoracion, notas: el.value });
        await recargar();
        pintarEstado();
        programarEnvio();
      }
      return;
    }
    if (el.matches("[data-elegir]")) {
      el.closest("[data-participante]").classList.toggle("elegido", el.checked);
      return;
    }
    if (el.matches("[data-foto]") && el.files?.length) {
      for (const archivo of el.files) {
        const blob = await reducirFoto(archivo);
        E.fotosForm.push({ blob, url: URL.createObjectURL(blob) });
      }
      el.value = "";
      const cont = document.getElementById("gz-fotos");
      if (cont) cont.innerHTML = E.fotosForm.map((f, i) => `<div class="gz-foto"><img src="${f.url}" alt=""><button type="button" class="btn btn-sm btn-danger" data-accion="quitar-foto" data-i="${i}">${icono("x")}</button></div>`).join("");
    }
  });

  raiz.addEventListener("input", (ev) => {
    const el = ev.target;
    if (el.matches("[data-filtro]")) {
      const q = el.value.trim().toLowerCase();
      raiz.querySelectorAll("[data-buscar]").forEach((c) => c.classList.toggle("oculto", q && !c.dataset.buscar.includes(q)));
    }
    if (el.matches("[data-rango-min], [data-rango-max]")) {
      const v = numero(el.value);
      const min = numero(el.dataset.rangoMin);
      const max = numero(el.dataset.rangoMax);
      const fuera = v !== null && ((min !== null && v < min) || (max !== null && v > max));
      el.classList.toggle("is-invalid", fuera);
      el.closest(".mb-3").querySelector(".gz-fuera")?.classList.toggle("oculto", !fuera);
    }
  });

  window.addEventListener("hashchange", () => {
    if (!ruta().camino.startsWith("/form/")) limpiarFotosForm();
    pintar();
    if (ruta().camino === "/ajustes") pintarAlmacenamiento();
  });
  window.addEventListener("online", () => { pintarEstado(); sincronizar(false); });
  window.addEventListener("offline", pintarEstado);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && navigator.onLine) sincronizar(false);
  });
  // Con conexión: envía lo pendiente al momento y refresca los datos cada 10 minutos.
  setInterval(() => {
    if (!navigator.onLine || !E.token) return;
    const reciente = E.estado.ultima && Date.now() - Date.parse(E.estado.ultima) < 10 * 60000;
    if (E.cola.some((o) => o.estado === "pendiente") || !reciente) sincronizar(false);
  }, 60000);

  // --- arranque ---------------------------------------------------------------------------------------------------------------
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register(CONFIG.sw, { scope: "./" }).catch(() => {});
    navigator.serviceWorker.addEventListener("message", async (ev) => {
      if (ev.data?.tipo === "enviado") {
        await recargar();
        if (document.querySelector("form[data-form]")) pintarEstado(); else pintar();
      }
    });
  }

  recargar().then(() => {
    pintar();
    if (E.token && navigator.onLine) sincronizar(false);
  });
})();
