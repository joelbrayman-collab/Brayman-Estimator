/* Field shell only. Office, estimating, pricing, suppliers, contracts, and QuickBooks are not cached. */
var CACHE = "calibrayt-field-shell-v3";
var PRECACHE = [
  "/static/js/field.js",
  "/static/js/contextual_help.js",
  "/static/css/field.css",
  "/static/manifest.webmanifest",
  "/static/branding/calibraytai-app-icon-180.png",
  "/static/branding/calibraytai-logo-v2.png",
];

function isFieldDocument(pathname) {
  if (pathname === "/field" || pathname === "/field/" || pathname === "/field/today") {
    return true;
  }
  // Week, Month and Company Today too (Joel, 19 Oct 2026): kept for offline use, always network first.
  if (pathname === "/field/week" || pathname === "/field/month" || pathname === "/field/company-today") {
    return true;
  }
  if (pathname === "/field/projects") {
    return true;
  }
  if (/^\/field\/projects\/\d+$/.test(pathname)) {
    return true;
  }
  if (/^\/field\/projects\/\d+\/capture$/.test(pathname)) {
    return true;
  }
  // Add Receipt (25 Oct 2026): kept so a receipt can be photographed and kept on the phone without a signal.
  if (pathname === "/field/receipt") {
    return true;
  }
  return false;
}

function isFieldAsset(pathname) {
  return (
    pathname === "/static/js/field.js" ||
    pathname === "/static/js/contextual_help.js" ||
    pathname === "/static/css/field.css" ||
    pathname === "/static/manifest.webmanifest" ||
    pathname === "/static/branding/calibraytai-app-icon-180.png" ||
    pathname === "/static/branding/calibraytai-logo-v2.png"
  );
}

self.addEventListener("install", function (event) {
  event.waitUntil(
    caches
      .open(CACHE)
      .then(function (cache) {
        return cache.addAll(PRECACHE);
      })
      .then(function () {
        return self.skipWaiting();
      })
  );
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches
      .keys()
      .then(function (keys) {
        return Promise.all(
          keys
            .filter(function (key) {
              return key.indexOf("calibrayt-field-shell-") === 0 && key !== CACHE;
            })
            .map(function (key) {
              return caches.delete(key);
            })
        );
      })
      .then(function () {
        return self.clients.claim();
      })
  );
});

// A Field page served from this phone's cache instead of the network is marked as an offline copy, so
// the page can say so and refresh when the connection returns (Joel, 19 Oct 2026, schedule freshness).
function markOfflineCopy(response) {
  if (!response) {
    return response;
  }
  var type = response.headers.get("Content-Type") || "";
  if (type.indexOf("text/html") === -1) {
    return response;
  }
  return response.text().then(function (html) {
    return new Response(html.replace('data-field-copy="live"', 'data-field-copy="offline"'), {
      status: 200,
      headers: { "Content-Type": type },
    });
  });
}

function offlineFieldPage() {
  return caches.match("/field/today", { cacheName: CACHE }).then(function (cached) {
    if (cached) {
      return markOfflineCopy(cached);
    }
    return new Response(`<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Offline | CalibraytAI</title>
<style>
body{margin:0;background:#f4f6fa;color:#183252;font:1rem/1.5 system-ui}
main{max-width:26rem;margin:10vh auto;background:white;border-top:5px solid #c99b29;padding:1.5rem}
h1{font-size:1.6rem;margin:1rem 0 .4rem}p{margin:0 0 1.25rem}
a{display:inline-block;background:#183252;color:white;border-radius:.4rem;padding:.8rem 1.4rem;font-weight:600}
</style>
<main><strong>CalibraytAI · Field</strong><h1>You’re offline</h1>
<p>There’s no saved copy of this page on this device. Check your connection and try again.</p>
<a href="">Try again</a></main></html>`, {
      status: 504,
      headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
    });
  });
}

function networkFirst(request) {
  return fetch(request)
    .then(function (response) {
      var finalPath = "";
      try {
        finalPath = new URL(response.url).pathname;
      } catch (err) {
        finalPath = "";
      }
      var cacheable =
        response &&
        response.ok &&
        !response.redirected &&
        (isFieldDocument(finalPath) || isFieldAsset(finalPath));
      if (cacheable) {
        var copy = response.clone();
        caches.open(CACHE).then(function (cache) {
          cache.put(request, copy);
        }).catch(function () {});
      }
      return response;
    })
    .catch(function () {
      return caches.match(request, { cacheName: CACHE, ignoreSearch: request.mode !== "navigate" }).then(function (cached) {
        if (cached) {
          return markOfflineCopy(cached);
        }
        if (request.mode === "navigate") {
          return offlineFieldPage();
        }
        return new Response("", { status: 504, statusText: "Offline" });
      });
    });
}

self.addEventListener("fetch", function (event) {
  var request = event.request;
  if (request.method !== "GET") {
    return;
  }
  var url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }
  if (url.pathname === "/" && request.mode === "navigate") {
    // The installed app opens on Home (Joel, 15 Oct 2026). Home always comes from the network and is
    // never stored; with no connection the app shows the Field page already kept for this user.
    event.respondWith(
      fetch(request).catch(function () {
        return offlineFieldPage();
      })
    );
    return;
  }
  if (!isFieldDocument(url.pathname) && !isFieldAsset(url.pathname)) {
    return;
  }
  event.respondWith(networkFirst(request));
});

self.addEventListener("message", function (event) {
  if (!event.data || event.data.type !== "clear-field-cache") {
    return;
  }
  event.waitUntil(
    caches.delete(CACHE).then(function () {
      if (event.source) {
        event.source.postMessage({ type: "field-cache-cleared" });
      }
    })
  );
});
