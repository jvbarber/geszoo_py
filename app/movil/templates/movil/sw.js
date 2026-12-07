/* GesZoo · tableta · service worker (generado por Django: /movil/sw.js).
 * - Guarda la aplicación para que abra sin conexión (versión {{ version }}).
 * - La API nunca se guarda en caché: los datos viven en IndexedDB.
 * - Envío en segundo plano: cuando vuelve la conexión, Chrome despierta al service
 *   worker (evento «sync») y este envía la cola aunque la aplicación esté cerrada.
 */
"use strict";
const VERSION = "geszoo-movil-{{ version }}";
const PRECARGA = {{ precarga|safe }};
const INICIO = {{ inicio|safe }};
const API = {{ urls_api|safe }};

importScripts({{ almacen|safe }}, {{ sync|safe }});
self.GZSync.configurar(API);

self.addEventListener("install", (evento) => {
  evento.waitUntil(caches.open(VERSION).then((c) => c.addAll(PRECARGA)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(caches.keys()
    .then((claves) => Promise.all(claves.filter((k) => k.startsWith("geszoo-movil-") && k !== VERSION)
      .map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (evento) => {
  const peticion = evento.request;
  const url = new URL(peticion.url);
  if (peticion.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith(INICIO + "api/")) return;
  if (url.pathname === INICIO) {
    // La aplicación: de la red si hay conexión (para recibir cambios), si no de la caché.
    evento.respondWith(fetch(peticion).then((r) => {
      if (r.ok) {
        const copia = r.clone();
        caches.open(VERSION).then((c) => c.put(INICIO, copia));
      }
      return r;
    }).catch(() => caches.match(INICIO)));
    return;
  }
  if (PRECARGA.includes(url.pathname)) {
    evento.respondWith(caches.match(url.pathname).then((r) => r || fetch(peticion)));
  }
});

async function avisar(mensaje) {
  const clientes = await self.clients.matchAll({ type: "window" });
  clientes.forEach((c) => c.postMessage(mensaje));
}

self.addEventListener("sync", (evento) => {
  if (evento.tag !== "geszoo-enviar") return;
  evento.waitUntil(self.GZSync.sincronizar("enviar").then(
    (resumen) => avisar({ tipo: "enviado", resumen }),
    (error) => { avisar({ tipo: "error-envio", error: String(error) }); throw error; },
  ));
});

self.addEventListener("message", (evento) => {
  if (evento.data === "actualizar") self.skipWaiting();
});
