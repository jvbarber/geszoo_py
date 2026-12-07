/* GesZoo · tableta · sincronización (sin DOM: la usan la página y el service worker).
 *
 * 1. Envía la cola en el orden en que se anotó (primero los datos, luego las fotos).
 *    Lo aplicado sale de la cola y se incorpora a los datos locales; lo rechazado o en
 *    conflicto se queda en la cola marcado para que alguien lo revise.
 * 2. Descarga de nuevo los datos del equipo.
 *
 * Un cerrojo (Web Locks) impide que la página y el service worker sincronicen a la vez.
 */
(function (global) {
  "use strict";

  const A = global.GZAlmacen;
  let api = null;

  class NoAutorizado extends Error {}
  class SinConexion extends Error {}

  async function pedir(url, opciones = {}, segundos = 25) {
    const token = await A.leer("token");
    const control = new AbortController();
    const reloj = setTimeout(() => control.abort(), segundos * 1000);
    let r;
    try {
      r = await fetch(url, {
        ...opciones, signal: control.signal, cache: "no-store", credentials: "omit",
        headers: { ...(opciones.headers || {}), Authorization: `Dispositivo ${token || ""}` },
      });
    } catch (e) {
      throw new SinConexion(String(e));
    } finally {
      clearTimeout(reloj);
    }
    if (r.status === 401) {
      await A.guardar("revocada", true);
      throw new NoAutorizado("no_autorizado");
    }
    if (!r.ok) throw new SinConexion(`HTTP ${r.status}`);
    return r.json();
  }

  async function guardarReloj(ahoraServidor) {
    const t = Date.parse(ahoraServidor);
    if (!Number.isNaN(t)) {
      const estado = (await A.leer("estado")) || {};
      estado.desfase = t - Date.now();
      await A.guardar("estado", estado);
    }
  }

  // --- incorporar a los datos locales lo que el servidor ha aplicado ------------------------
  const COLECCION = {
    peso: "pesos", control: "controles", sesion: "sesiones", observacion: "observaciones", lesion: "lesiones",
    alimentacion: "alimentacion", administracion: "administraciones", enriquecimiento: "enriquecimiento",
  };

  function incorporar(datos, op, res) {
    if (!datos) return;
    const [clase, accion] = op.tipo.split(".");
    const obj = res.objeto;
    if (clase === "seguimiento") {
      const id = (obj && obj.lesion) || op.datos.lesion;
      const lesion = (datos.lesiones || []).find((l) => l.id === id);
      if (!lesion) return;
      lesion.seguimientos = (lesion.seguimientos || []).filter((s) => s.id !== (obj ? obj.id : op.datos.id));
      if (accion !== "borrar" && obj) lesion.seguimientos.push(obj);
      if (res.alta && obj) lesion.fecha_fin = obj.fecha;
      return;
    }
    if (clase === "foto") {
      if (accion !== "subir" || !obj) return;
      if (obj.observacion) {
        const o = (datos.observaciones || []).find((x) => x.id === obj.observacion);
        if (o) o.fotos = (o.fotos || 0) + 1;
      } else if (obj.seguimiento) {
        (datos.lesiones || []).forEach((l) => (l.seguimientos || []).forEach((s) => {
          if (s.id === obj.seguimiento) s.fotos = (s.fotos || 0) + 1;
        }));
      } else if (obj.lesion) {
        const l = (datos.lesiones || []).find((x) => x.id === obj.lesion);
        if (l) l.fotos = (l.fotos || 0) + 1;
      }
      return;
    }
    const nombre = COLECCION[clase];
    if (!nombre) return;
    const lista = datos[nombre] || (datos[nombre] = []);
    const id = obj ? obj.id : res.id || op.datos.id;
    const i = lista.findIndex((x) => x.id === id);
    if (accion === "borrar") {
      if (i >= 0) lista.splice(i, 1);
    } else if (obj) {
      if (clase === "lesion" && i >= 0) obj.seguimientos = obj.seguimientos || lista[i].seguimientos;
      if (i >= 0) lista[i] = obj; else lista.unshift(obj);
    }
  }

  // --- envío ----------------------------------------------------------------------------------
  async function marcar(op, res) {
    const actual = await A.operacion(op.uuid);
    if (!actual) return;
    actual.estado = res.estado;
    actual.error = res.error || "";
    actual.campos = res.campos || {};
    actual.actual = res.actual || null;
    actual.intentos = (actual.intentos || 0) + 1;
    await A.ponerOperacion(actual);
  }

  async function procesarResultado(op, res, datos, resumen) {
    if (res.estado === "aplicada") {
      incorporar(datos, op, res);
      await A.quitarOperacion(op.uuid);
      resumen.aplicadas += 1;
      // Lo que se rechazó por depender de este registro ya puede volver a intentarse.
      for (const otra of await A.cola()) {
        if (otra.estado === "error" && (otra.datos.ref === op.uuid || otra.datos.lesion_ref === op.uuid)) {
          otra.estado = "pendiente";
          await A.ponerOperacion(otra);
        }
      }
    } else {
      await marcar(op, res);
      if (res.estado === "conflicto") resumen.conflictos += 1; else resumen.errores += 1;
    }
  }

  async function enviar() {
    const resumen = { aplicadas: 0, errores: 0, conflictos: 0 };
    const pendientes = (await A.cola()).filter((op) => op.estado === "pendiente");
    if (!pendientes.length) return resumen;
    const datos = await A.leer("datos");
    const sinFoto = pendientes.filter((op) => op.tipo !== "foto.subir");
    try {
      for (let i = 0; i < sinFoto.length; i += 100) {
        const lote = sinFoto.slice(i, i + 100);
        const cuerpo = lote.map((op) => ({ uuid: op.uuid, tipo: op.tipo, usuario: op.usuario, momento: op.momento,
                                           datos: op.datos }));
        const r = await pedir(api.enviar, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ operaciones: cuerpo }),
        }, 60);
        await guardarReloj(r.ahora);
        const porUuid = Object.fromEntries((r.resultados || []).map((x) => [x.uuid, x]));
        for (const op of lote) {
          const res = porUuid[op.uuid];
          if (res) await procesarResultado(op, res, datos, resumen);
        }
      }
      for (const op of pendientes.filter((x) => x.tipo === "foto.subir")) {
        const blob = await A.foto(op.uuid);
        if (!blob) {
          await marcar(op, { estado: "error", error: "foto_perdida" });
          resumen.errores += 1;
          continue;
        }
        const formulario = new FormData();
        formulario.append("operacion", JSON.stringify({ uuid: op.uuid, tipo: op.tipo, usuario: op.usuario,
                                                        momento: op.momento, datos: op.datos }));
        formulario.append("foto", blob, "foto.jpg");
        const r = await pedir(api.foto, { method: "POST", body: formulario }, 120);
        await procesarResultado(op, r.resultado, datos, resumen);
      }
    } finally {
      if (datos) await A.guardar("datos", datos);
    }
    return resumen;
  }

  async function descargar() {
    const datos = await pedir(api.datos, {}, 60);
    await A.guardar("datos", datos);
    await guardarReloj(datos.servidor.ahora);
    const estado = (await A.leer("estado")) || {};
    estado.ultima = new Date().toISOString();
    await A.guardar("estado", estado);
    await A.borrar("revocada");
    return datos;
  }

  async function conCerrojo(trabajo) {
    if (global.navigator && navigator.locks) {
      return navigator.locks.request("geszoo-sincronizar", { ifAvailable: true }, (cerrojo) =>
        (cerrojo ? trabajo() : { ocupado: true }));
    }
    return trabajo();
  }

  const GZSync = {
    NoAutorizado,
    SinConexion,
    configurar(urls) { api = urls; },
    incorporar,
    // solo: "enviar" (service worker en segundo plano) o todo (envío + descarga).
    sincronizar(solo) {
      return conCerrojo(async () => {
        const resumen = await enviar();
        if (solo !== "enviar") resumen.datos = await descargar();
        return resumen;
      });
    },
    async vincular(codigo) {
      const control = new AbortController();
      const reloj = setTimeout(() => control.abort(), 20000);
      let r;
      try {
        r = await fetch(api.vincular, {
          method: "POST", signal: control.signal, credentials: "omit", cache: "no-store",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify({ codigo }),
        });
      } catch (e) {
        throw new SinConexion(String(e));
      } finally {
        clearTimeout(reloj);
      }
      const cuerpo = await r.json().catch(() => ({}));
      if (!r.ok) {
        const error = new Error(cuerpo.mensaje || `HTTP ${r.status}`);
        error.codigo = cuerpo.error;
        throw error;
      }
      await A.guardar("token", cuerpo.token);
      await A.guardar("dispositivo", cuerpo.dispositivo);
      await A.borrar("revocada");
      return cuerpo.dispositivo;
    },
  };

  global.GZSync = GZSync;
})(typeof self !== "undefined" ? self : window);
