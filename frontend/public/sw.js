// Shows alerts as notifications, even while no Motorpool page is open.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (e) => {
  const m = e.data ? e.data.json() : { title: "Motorpool", body: "Something needs your attention", path: "/alerts" };
  e.waitUntil(self.registration.showNotification(m.title, { body: m.body, tag: m.tag, icon: "/icon-192.png", data: m.path }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data || "/alerts", self.location.origin);
  if (url.origin !== self.location.origin) return;
  e.waitUntil((async () => {
    const pages = await self.clients.matchAll({ type: "window" });
    // Not the page that shares a phone's position, because leaving it would end the sharing.
    const page = pages.find((p) => new URL(p.url).pathname !== "/track");
    if (!page) return self.clients.openWindow(url.href);
    await page.focus();
    return page.navigate(url.href);
  })());
});
