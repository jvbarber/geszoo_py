/* GesZoo · tableta · almacenamiento local (IndexedDB).
 *
 * Lo usan la página (app.js) y el service worker (envío en segundo plano), así que no
 * toca el DOM. Almacenes:
 *   kv     claves sueltas: token, datos descargados, estado de sincronización, idioma...
 *   cola   operaciones pendientes de enviar (clave: uuid), en el orden en que se anotaron
 *   fotos  fotos pendientes de subir (Blob), por el uuid de su operación
 */
(function (global) {
  "use strict";

  const NOMBRE = "geszoo-movil";
  const VERSION = 1;
  let abierta = null;

  function abrir() {
    if (abierta) return abierta;
    abierta = new Promise((resolver, rechazar) => {
      const peticion = indexedDB.open(NOMBRE, VERSION);
      peticion.onupgradeneeded = () => {
        const db = peticion.result;
        if (!db.objectStoreNames.contains("kv")) db.createObjectStore("kv");
        if (!db.objectStoreNames.contains("cola")) {
          const cola = db.createObjectStore("cola", { keyPath: "uuid" });
          cola.createIndex("orden", "orden");
        }
        if (!db.objectStoreNames.contains("fotos")) db.createObjectStore("fotos");
      };
      peticion.onsuccess = () => {
        const db = peticion.result;
        db.onversionchange = () => { db.close(); abierta = null; };
        resolver(db);
      };
      peticion.onerror = () => { abierta = null; rechazar(peticion.error); };
    });
    return abierta;
  }

  function transaccion(almacenes, modo, trabajo) {
    return abrir().then((db) => new Promise((resolver, rechazar) => {
      const tx = db.transaction(almacenes, modo);
      let resultado;
      Promise.resolve(trabajo(tx)).then((r) => { resultado = r; }, (e) => { rechazar(e); tx.abort(); });
      tx.oncomplete = () => resolver(resultado);
      tx.onerror = () => rechazar(tx.error);
      tx.onabort = () => rechazar(tx.error || new Error("abortada"));
    }));
  }

  const pedir = (peticion) => new Promise((resolver, rechazar) => {
    peticion.onsuccess = () => resolver(peticion.result);
    peticion.onerror = () => rechazar(peticion.error);
  });

  let contador = 0;

  const Almacen = {
    leer: (clave) => transaccion(["kv"], "readonly", (tx) => pedir(tx.objectStore("kv").get(clave))),
    guardar: (clave, valor) => transaccion(["kv"], "readwrite", (tx) => { tx.objectStore("kv").put(valor, clave); }),
    borrar: (clave) => transaccion(["kv"], "readwrite", (tx) => { tx.objectStore("kv").delete(clave); }),

    cola: () => transaccion(["cola"], "readonly", (tx) => pedir(tx.objectStore("cola").index("orden").getAll())),
    operacion: (uuid) => transaccion(["cola"], "readonly", (tx) => pedir(tx.objectStore("cola").get(uuid))),
    ponerOperacion(op) {
      if (op.orden === undefined) op.orden = Date.now() * 1000 + (contador++ % 1000);
      return transaccion(["cola"], "readwrite", (tx) => { tx.objectStore("cola").put(op); }).then(() => op);
    },
    quitarOperacion: (uuid) => transaccion(["cola", "fotos"], "readwrite", (tx) => {
      tx.objectStore("cola").delete(uuid);
      tx.objectStore("fotos").delete(uuid);
    }),
    // Guarda la operación y su foto a la vez: nunca queda una sin la otra.
    ponerOperacionConFoto(op, blob) {
      if (op.orden === undefined) op.orden = Date.now() * 1000 + (contador++ % 1000);
      return transaccion(["cola", "fotos"], "readwrite", (tx) => {
        tx.objectStore("cola").put(op);
        tx.objectStore("fotos").put(blob, op.uuid);
      }).then(() => op);
    },
    foto: (uuid) => transaccion(["fotos"], "readonly", (tx) => pedir(tx.objectStore("fotos").get(uuid))),

    vaciarTodo: () => transaccion(["kv", "cola", "fotos"], "readwrite", (tx) => {
      tx.objectStore("kv").clear();
      tx.objectStore("cola").clear();
      tx.objectStore("fotos").clear();
    }),
  };

  global.GZAlmacen = Almacen;
})(typeof self !== "undefined" ? self : window);
