const CACHE = "page-shell";
const OFFLINE = "/offline";
const SHELL = [OFFLINE, "/static/page.css"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (event.request.mode === "navigate") {
    event.respondWith(fetch(event.request).catch(() => caches.match(OFFLINE)));
  } else if (SHELL.includes(url.pathname) && url.search === "") {
    event.respondWith(fetch(event.request).catch(() => caches.match(url.pathname)));
  }
});

self.addEventListener("push", (event) => {
  let said = {};
  try {
    said = (event.data && event.data.json().notification) || {};
  } catch {
    said = {};
  }
  const title = typeof said.title === "string" ? said.title : "agent-warehouse";
  const navigate = typeof said.navigate === "string" ? said.navigate : "/";
  const options = { data: { navigate }, lang: typeof said.lang === "string" ? said.lang : "en" };
  if (typeof said.tag === "string") options.tag = said.tag;
  event.waitUntil(self.registration.showNotification(title, options));
});

const opened = (navigate) => {
  try {
    const url = new URL(navigate, self.location.origin);
    return url.origin === self.location.origin ? url.href : `${self.location.origin}/`;
  } catch {
    return `${self.location.origin}/`;
  }
};

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = opened(event.notification.data && event.notification.data.navigate);
  event.waitUntil(
    self.clients.matchAll({ type: "window" }).then((windows) => {
      const shown = windows.find((one) => new URL(one.url).origin === self.location.origin);
      if (shown) return shown.navigate(url).then((one) => (one || shown).focus().catch(() => one || shown));
      return self.clients.openWindow(url);
    }),
  );
});
