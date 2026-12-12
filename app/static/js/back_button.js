/* Global Back button (12 Dec 2026).
 * Every screen gets a Back button that returns to the screen the person just came from.
 * A per-tab trail of visited screens is kept in sessionStorage. Moving around inside one screen
 * (calendar month arrows, filters, a different ?query on the same page) updates that screen's entry
 * instead of adding a new one, so Back leaves the screen rather than stepping through each month.
 */
(function () {
  "use strict";
  var KEY = "calibrayt.backTrail.v1";
  var MAX = 40;
  var btn = document.getElementById("header-back-btn");

  function load() {
    try {
      var t = JSON.parse(sessionStorage.getItem(KEY) || "[]");
      return Array.isArray(t) ? t : [];
    } catch (e) { return []; }
  }
  function save(t) {
    try { sessionStorage.setItem(KEY, JSON.stringify(t.slice(-MAX))); } catch (e) { /* storage unavailable */ }
  }
  function pathOf(u) { return u.split("?")[0].split("#")[0]; }

  var here = location.pathname + location.search;
  var trail = load();
  var n = trail.length;

  if (n && trail[n - 1] === here) {
    /* reload: nothing to change */
  } else if (n >= 2 && trail[n - 2] === here) {
    trail.pop(); /* arrived by going back (Back button or browser back) */
  } else if (n && pathOf(trail[n - 1]) === pathOf(here)) {
    trail[n - 1] = here; /* same screen, different view of it */
  } else {
    trail.push(here);
  }
  save(trail);

  if (!btn) return;
  var previous = trail.length >= 2 ? trail[trail.length - 2] : null;
  if (!previous && document.referrer) {
    try {
      var r = new URL(document.referrer);
      if (r.origin === location.origin && pathOf(r.pathname) !== pathOf(location.pathname)) {
        previous = r.pathname + r.search;
      }
    } catch (e) { /* ignore */ }
  }
  if (!previous) return; /* first screen of the visit: nothing to go back to */
  btn.href = previous;
  btn.hidden = false;
})();
