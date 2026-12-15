var V = "pocketly-3.18.0";
var CORE = ["./", "index.html", "manifest.webmanifest", "firebase-config.js", "icon-192.png", "icon-512.png"];

self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(V).then(function (c) { return c.addAll(CORE); }));
});

self.addEventListener("message", function (e) {
  if (e.data && e.data.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("activate", function (e) {
  e.waitUntil(
    caches.keys().then(function (ks) {
      return Promise.all(ks.filter(function (k) { return k !== V; }).map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

function store(req, res) {
  if (res && (res.ok || res.type === "opaque")) {
    var cp = res.clone();
    caches.open(V).then(function (c) { c.put(req, cp); });
  }
  return res;
}

self.addEventListener("fetch", function (e) {
  var r = e.request;
  if (r.method !== "GET") return;
  var u = new URL(r.url);
  var fb = u.hostname === "www.gstatic.com" && u.pathname.indexOf("/firebasejs/") === 0;
  if (u.origin !== location.origin && !fb) return;
  /* cache first, refresh in background: opens instantly offline or on a bad connection */
  e.respondWith(
    caches.match(r, { ignoreSearch: true }).then(function (m) {
      var net = fetch(r).then(function (res) { return store(r, res); }).catch(function () { return null; });
      if (m) { e.waitUntil(net); return m; }
      return net.then(function (res) {
        if (res) return res;
        if (r.mode === "navigate") return caches.match("index.html");
        return new Response("", { status: 504, statusText: "offline" });
      });
    })
  );
});
