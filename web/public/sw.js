// Servidor "virtual": las llamadas a /api/... las contesta la propia página (Python corriendo en un worker).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
// una pestaña abierta con recarga forzada queda sin controlar: la página lo pide
self.addEventListener("message", (e) => {
  if (e.data?.type === "claim") e.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith("/api/")) return;
  event.respondWith(
    (async () => {
      let client = event.clientId ? await self.clients.get(event.clientId) : null;
      if (!client) client = (await self.clients.matchAll({ type: "window" }))[0];
      if (!client) return new Response(JSON.stringify({ detail: "No hay ninguna pestaña del visor abierta." }), { status: 503 });
      // el cuerpo de los pedidos (la traducción guarda textos y sube CSV y letras)
      let body = null;
      let filename = "";
      if (event.request.method !== "GET") {
        if ((event.request.headers.get("content-type") || "").startsWith("multipart/")) {
          const file = (await event.request.formData()).get("file");
          filename = file.name;
          body = await file.arrayBuffer();
        } else body = await event.request.arrayBuffer();
      }
      return new Promise((resolve) => {
        const ch = new MessageChannel();
        ch.port1.onmessage = (m) => {
          const { status, ctype, body } = m.data;
          resolve(new Response(body, { status, headers: { "content-type": ctype, "cache-control": "private, max-age=3600" } }));
        };
        client.postMessage(
          { type: "api", method: event.request.method, path: url.pathname, query: Object.fromEntries(url.searchParams), body, filename },
          [ch.port2],
        );
      });
    })(),
  );
});
