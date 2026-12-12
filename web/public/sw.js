// Servidor "virtual": las llamadas a /api/... las contesta la propia página (Python corriendo en un worker).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith("/api/")) return;
  event.respondWith(
    (async () => {
      let client = event.clientId ? await self.clients.get(event.clientId) : null;
      if (!client) client = (await self.clients.matchAll({ type: "window" }))[0];
      if (!client) return new Response(JSON.stringify({ detail: "No hay ninguna pestaña del visor abierta." }), { status: 503 });
      return new Promise((resolve) => {
        const ch = new MessageChannel();
        ch.port1.onmessage = (m) => {
          const { status, ctype, body } = m.data;
          resolve(new Response(body, { status, headers: { "content-type": ctype, "cache-control": "private, max-age=3600" } }));
        };
        client.postMessage(
          { type: "api", method: event.request.method, path: url.pathname, query: Object.fromEntries(url.searchParams) },
          [ch.port2],
        );
      });
    })(),
  );
});
