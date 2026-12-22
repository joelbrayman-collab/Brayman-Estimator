/* Design Standard V1: Estimator workspace (Figma Estimator): tabs Estimate / Pricing & Markup / Summary / Version History,
   a toolbar over the line items (search, section filter, item count) and a totals bar. Progressive enhancement over the existing
   estimate version page: every section, form, calculation and data-* hook stays in the page and nothing is computed here; the
   totals bar copies the figures the server already rendered. Without this script the page is the existing page. */
(function () {
  "use strict";
  var bar = document.querySelector("[data-est-tabs]");
  if (!bar) return;
  bar.hidden = false;
  document.body.classList.add("est-tabs-on");
  var tabs = Array.prototype.slice.call(bar.querySelectorAll("[role=tab]"));
  var blocks = Array.prototype.slice.call(document.querySelectorAll("[data-est-tab]"));
  var panels = Array.prototype.slice.call(document.querySelectorAll("[data-est-section]"));
  var first = blocks.filter(function (b) { return b.getAttribute("data-est-tab").split(" ").indexOf("estimate") !== -1; })[0];

  // Toolbar (Estimate tab only): search, section filter, count.
  var tool = document.createElement("div");
  tool.className = "est-toolbar";
  tool.setAttribute("data-est-toolbar", "");
  tool.innerHTML = '<input type="search" class="est-search" aria-label="Search estimate items" placeholder="Search items…">' +
    '<select class="est-section" aria-label="Filter by section"><option value="">All sections</option></select>' +
    '<span class="est-count" aria-live="polite"></span>';
  var search = tool.querySelector(".est-search");
  var select = tool.querySelector(".est-section");
  var count = tool.querySelector(".est-count");
  panels.forEach(function (p) {
    var o = document.createElement("option");
    o.value = p.getAttribute("data-est-section");
    o.textContent = o.value;
    select.appendChild(o);
  });
  if (first) first.parentNode.insertBefore(tool, first);
  (function scopeDeliveryBanner() {
    var link = document.querySelector("#costing-review a[href*=\"scope-delivery\"]");
    if (!link || !first) return;
    var banner = document.createElement("p");
    banner.className = "est-scope-banner muted-copy";
    banner.setAttribute("data-est-tab", "estimate");
    banner.appendChild(document.createTextNode("Scope delivery is not finished for every line. "));
    banner.appendChild(link.cloneNode(true));
    tool.parentNode.insertBefore(banner, tool.nextSibling);
  })();

  function applyFilter() {
    var q = search.value.trim().toLowerCase(), sec = select.value, shown = 0, total = 0;
    panels.forEach(function (p) {
      var rows = p.querySelectorAll("table.data-table tbody > tr");
      var visible = 0;
      Array.prototype.forEach.call(rows, function (r) {
        total++;
        var ok = !q || r.textContent.toLowerCase().indexOf(q) !== -1;
        r.hidden = !ok;
        if (ok) visible++;
      });
      var inSection = !sec || p.getAttribute("data-est-section") === sec;
      p.setAttribute("data-est-filtered", (!inSection || (q && rows.length && !visible)) ? "1" : "0");
      shown += inSection ? visible : 0;
    });
    count.textContent = shown + (shown === 1 ? " item" : " items");
    show(current, false, true);
  }
  search.addEventListener("input", applyFilter);
  select.addEventListener("change", applyFilter);

  // Totals bar: copies the server-rendered totals (never recomputed).
  var totals = document.querySelectorAll(".pricing-summary .estimate-totals .estimate-total");
  var tbar = null;
  if (totals.length) {
    tbar = document.createElement("div");
    tbar.className = "est-totalsbar";
    tbar.setAttribute("data-est-totalsbar", "");
    Array.prototype.forEach.call(totals, function (t) {
      var lab = t.querySelector(".eyebrow"), val = t.querySelector(".estimate-total-value");
      if (!lab || !val) return;
      var d = document.createElement("div");
      if (t.classList.contains("is-grand")) d.className = "is-grand";
      d.innerHTML = "<span></span><strong></strong>";
      d.firstChild.textContent = lab.textContent.trim();
      d.lastChild.textContent = val.textContent.trim();
      tbar.appendChild(d);
    });
    var anchor = document.querySelector("main, .shell-workspace") || document.body;
    var last = blocks[blocks.length - 1];
    last.parentNode.insertBefore(tbar, last.nextSibling);
  }

  var current = "estimate";
  var KEY = "est-tab:" + window.location.pathname;
  function remembered() { try { return window.sessionStorage.getItem(KEY); } catch (e) { return null; } }
  function remember(name) { try { window.sessionStorage.setItem(KEY, name); } catch (e) { /* a light per-viewer convenience only */ } }
  function show(name, focus, keep) {
    current = name;
    if (!keep) remember(name);
    document.body.classList.add("est-tabs-on");
    tabs.forEach(function (t) {
      var on = t.getAttribute("data-est-tab-btn") === name;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
    });
    blocks.forEach(function (b) {
      var mine = b.getAttribute("data-est-tab").split(" ").indexOf(name) !== -1;
      if (mine && b.hasAttribute("data-est-section") && b.getAttribute("data-est-filtered") === "1") mine = false;
      b.hidden = !mine;
    });
    tool.hidden = name !== "estimate";
    if (tbar) tbar.hidden = name !== "estimate";
  }
  function fromHash() {
    var id = (window.location.hash || "").slice(1), el = id && document.getElementById(id);
    if (!el) return false;
    var b = el.closest("[data-est-tab]");
    if (!b) return false;
    show(b.getAttribute("data-est-tab").split(" ")[0], false);
    el.scrollIntoView({ block: "start" });
    return true;
  }
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest("a[href]");
    if (!a) return;
    var b = a.closest("[data-est-tab]");
    if (!b || !b.hidden) return;
    var names = b.getAttribute("data-est-tab").split(" ");
    if (names[0]) show(names[0], false);
  }, true);
  tabs.forEach(function (t, i) {
    t.addEventListener("click", function (ev) { ev.preventDefault(); show(t.getAttribute("data-est-tab-btn"), false); });
    t.addEventListener("keydown", function (ev) {
      var n = null;
      if (ev.key === "ArrowRight") n = tabs[(i + 1) % tabs.length];
      else if (ev.key === "ArrowLeft") n = tabs[(i - 1 + tabs.length) % tabs.length];
      else if (ev.key === "Home") n = tabs[0];
      else if (ev.key === "End") n = tabs[tabs.length - 1];
      if (n) { ev.preventDefault(); show(n.getAttribute("data-est-tab-btn"), true); }
    });
  });
  bar.hidden = false;
  applyFilter();
  if (!fromHash()) {
    var r = remembered();
    var hasLines = document.querySelector(".section-panel table.data-table tbody tr");
    var costingReady = hasLines
      && document.querySelector("#costing-review form[action*=\"approve-all-costing\"] button:not([disabled])")
      && !document.querySelector("#costing-review a[href*=\"scope-delivery\"]");
    var priced = document.querySelector(".pricing-summary[data-est-priced]");
    var pick = (costingReady || priced) ? "pricing"
      : (tabs.some(function (t) { return t.getAttribute("data-est-tab-btn") === r; }) ? r : "estimate");
    show(pick, false);
  }
  window.addEventListener("hashchange", fromHash);
  window.addEventListener("beforeprint", function () { blocks.forEach(function (b) { b.hidden = false; }); });
  window.addEventListener("afterprint", function () { show(current, false); });
})();
