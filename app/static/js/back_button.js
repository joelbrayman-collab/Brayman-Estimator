/* Universal Back (12 Dec 2026; Design Standard V1 completion).
 * 1. History first: a per-tab trail of visited screens (sessionStorage). Moving around inside one screen (calendar
 *    arrows, filters, a different ?query on the same page) updates that entry, so Back leaves the screen.
 * 2. Logical-parent fallback: with no history (deep link, new tab) Back goes to the page's parent breadcrumb, so the
 *    control is never absent. Only same-origin targets are ever used.
 * 3. State restoration: scroll position, the selected tab and open <details> of the screen being left are saved and
 *    put back when the person returns to it.
 * 4. Unsaved-change protection: one confirmation when leaving a form that was edited and not submitted.
 */
(function () {
  "use strict";
  var KEY = "calibrayt.backTrail.v1";
  var VIEW = "calibrayt.viewState.v1";
  var MAX = 40;
  var btn = document.getElementById("header-back-btn");

  function load(k, d) { try { var v = JSON.parse(sessionStorage.getItem(k) || "null"); return v == null ? d : v; } catch (e) { return d; } }
  function save(k, v) { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* storage unavailable */ } }
  function pathOf(u) { return u.split("?")[0].split("#")[0]; }
  function sameOrigin(u) { try { return new URL(u, location.href).origin === location.origin; } catch (e) { return false; } }

  var here = location.pathname + location.search;
  var trail = load(KEY, []);
  if (!Array.isArray(trail)) trail = [];
  // Selecting a sidebar destination starts a new visit, even when it
  // matches the previous screen. Only consume the intent on the next load.
  var SIDE = "calibrayt.sidebarVisit.v1";
  var nav = performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
  var sidebarVisit = load(SIDE, null) === here && (!nav || nav.type === "navigate");
  save(SIDE, null);
  var n = trail.length;
  var arrivedByBack = false;

  if (n && trail[n - 1] === here) {
    /* reload: nothing to change */
  } else if (!sidebarVisit && n >= 2 && trail[n - 2] === here) {
    trail.pop(); arrivedByBack = true; /* arrived by going back (Back button or browser back) */
  } else if (n && pathOf(trail[n - 1]) === pathOf(here)) {
    trail[n - 1] = here; /* same screen, different view of it */
  } else {
    trail.push(here);
  }
  save(KEY, trail.slice(-MAX));

  /* ---- state restoration ---- */
  function viewKey() { return location.pathname + location.search; }
  function captureView() {
    var all = load(VIEW, {});
    var tab = document.querySelector('[role="tab"][aria-selected="true"]');
    var open = [];
    document.querySelectorAll("details[id][open]").forEach(function (d) { open.push(d.id); });
    all[viewKey()] = { y: window.scrollY, tab: tab && tab.id ? tab.id : null, open: open };
    var keys = Object.keys(all); if (keys.length > 30) delete all[keys[0]];
    save(VIEW, all);
  }
  function restoreView() {
    // A link to a specific section can look like Back when it returns to
    // the preceding page. Honour that destination on forward navigation.
    if (location.hash && nav && nav.type === "navigate" &&
        document.getElementById(location.hash.slice(1))) return;
    var s = (load(VIEW, {}) || {})[viewKey()];
    if (!s) return;
    (s.open || []).forEach(function (id) { var d = document.getElementById(id); if (d && d.tagName === "DETAILS") d.open = true; });
    if (s.tab) { var t = document.getElementById(s.tab); if (t && t.getAttribute("aria-selected") !== "true") t.click(); }
    if (s.y) { window.scrollTo(0, s.y); requestAnimationFrame(function () { window.scrollTo(0, s.y); }); }
  }
  if (arrivedByBack || (nav && nav.type === "back_forward")) {
    if (document.readyState === "complete") restoreView(); else window.addEventListener("load", restoreView);
  }
  window.addEventListener("pagehide", captureView);

  /* ---- unsaved-change protection ---- */
  var dirty = false, leaving = false;
  // Payment and pricing controls named "method" mask the form property.
  function formWatched(f) {
    return f && f.tagName === "FORM" && (f.getAttribute("method") || "get").toLowerCase() === "post" && !f.hasAttribute("data-no-dirty");
  }
  document.addEventListener("input", function (e) { if (formWatched(e.target.form)) dirty = true; }, true);
  document.addEventListener("change", function (e) { if (formWatched(e.target.form)) dirty = true; }, true);
  document.addEventListener("submit", function () { dirty = false; }, true); /* a successful submit is not "unsaved" */
  window.addEventListener("beforeunload", function (e) {
    if (dirty && !leaving) { e.preventDefault(); e.returnValue = ""; }
  });
  function confirmLeave() {
    if (!dirty) return true;
    if (window.confirm("You have changes that are not saved. Leave this page without saving them?")) { leaving = true; return true; }
    return false;
  }
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || a.target === "_blank" || a.hasAttribute("download")
        || a.closest("[data-wizard-return]")) return;
    var h = a.getAttribute("href");
    if (!h || h.charAt(0) === "#" || !sameOrigin(h)) return;
    if (!confirmLeave()) e.preventDefault();
    else {
      captureView();
      if (a.closest("#shell-sidebar") && !e.altKey && !e.button) {
        save(SIDE, a.pathname + a.search);
      }
    }
  }, true);

  /* ---- the Back control ---- */
  if (!btn) return;
  if (document.querySelector("[data-wizard-return]")) return; /* the wizard return bar is the way back */
  var fixed = btn.getAttribute("data-back-fixed");
  var previous = (fixed && sameOrigin(fixed)) ? fixed : (trail.length >= 2 ? trail[trail.length - 2] : null);
  if (!previous && document.referrer) {
    try {
      var r = new URL(document.referrer);
      if (r.origin === location.origin && pathOf(r.pathname) !== pathOf(location.pathname)) previous = r.pathname + r.search;
    } catch (e) { /* ignore */ }
  }
  if (!previous) {
    var parent = btn.getAttribute("data-back-parent"); /* logical parent from the breadcrumbs */
    if (parent && sameOrigin(parent) && pathOf(parent) !== pathOf(location.pathname)) previous = parent;
  }
  if (!previous || !sameOrigin(previous)) return; /* the Home screen with no history: nothing to go back to */
  /* Signing in lands on Home: Back would only return to the sign-in page, so there is nothing useful to go back to. */
  if (/^\/(login|logout|supplier\/login|training\/login)(\/|$)/.test(pathOf(previous))) return;
  btn.href = previous;
  if (fixed && sameOrigin(fixed)) {
    btn.addEventListener("click", function (e) {
      if (e.defaultPrevented) return;
      var t = load(KEY, []);
      if (Array.isArray(t) && t.length && pathOf(t[t.length - 1]) === pathOf(here)) {
        t.pop();
        if (t.length && pathOf(t[t.length - 1]) === pathOf(fixed)) t.pop();
        save(KEY, t.slice(-MAX));
      }
    });
  }
  var dv = document.getElementById("ds-crumb-divider"); if (dv) dv.hidden = false;
  btn.hidden = false; /* btn.hidden = false: shown whenever there is somewhere to go */
})();
