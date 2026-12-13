/* Design Standard V1: Project Home function tabs (Overview, Estimate, Proposals & Contracts, Purchasing, Schedule,
   Documents, Costs). Progressive enhancement over the existing sections: every section, action and data-* hook stays in the
   page; without this script the page is the existing accordion. Deep links (#ts-*, #hub-*) open the tab that holds them. */
(function () {
  "use strict";
  var screen = document.querySelector("[data-project-task-screen]");
  var bar = document.querySelector("[data-hub-tabs]");
  var grid = document.querySelector("[data-project-sections]");
  if (!screen || !bar || !grid) return;
  var MAP = {
    "ts-estimate": "estimate", "ts-customer": "proposals", "ts-changes": "proposals", "ts-purchasing": "purchasing",
    "ts-schedule": "schedule", "ts-work": "schedule", "ts-closeout": "schedule",
    "ts-documents": "documents", "ts-plans": "documents", "ts-money": "costs",
    "ts-more-actions": "overview", "ts-details": "overview"
  };
  var tabs = Array.prototype.slice.call(bar.querySelectorAll("[role=tab]"));
  var known = tabs.map(function (t) { return t.getAttribute("data-hub-tab"); });
  // Figma Overview is the Outstanding Actions / Upcoming Commitments pair only. The existing performance bars, the next-step
  // banner stays on Overview as one compact row (it holds the job's Next step action), the job facts and the money line are kept (same markup, same data-* hooks) in one closed section under the pair.
  (function tidyOverview() {
    var anchor = screen.querySelector(":scope > .project-glance") || screen.querySelector(":scope > .project-needs");
    var more = document.createElement("details");
    more.className = "ph-more";
    var sum = document.createElement("summary");
    sum.textContent = "More about this job";
    more.appendChild(sum);
    var body = document.createElement("div");
    body.className = "ph-more-body";
    more.appendChild(body);
    var moved = 0;
    [":scope > .project-health", ":scope > .project-overview-grid"].forEach(function (q) {
      var el = screen.querySelector(q);
      if (el) { body.appendChild(el); moved++; }
    });
    var money = screen.querySelector(".project-glance [data-glance-money]");
    if (money) { body.appendChild(money); moved++; }
    if (moved && anchor && anchor.parentNode === screen) screen.insertBefore(more, anchor.nextSibling);
    else if (moved) screen.insertBefore(more, grid);
  })();
  var overviewBlocks = [];
  var started = false;
  Array.prototype.forEach.call(screen.children, function (el) {
    if (el === bar) { started = true; return; }
    if (el === grid) { started = false; return; }
    if (started && !el.matches("script, style")) overviewBlocks.push(el);
  });
  // Everything between the identification header and the sections grid (needs attention, performance, next step, facts)
  // belongs to Overview. The header itself (before the tab bar) always shows.
  Array.prototype.forEach.call(grid.querySelectorAll(":scope > details.ts-details"), function (d) {
    var tab = MAP[d.id];
    if (tab && known.indexOf(tab) === -1) tab = "overview"; // a tab the user may not see (Costs): its content is not shown
    d.setAttribute("data-hub-tab-of", tab || "overview");
  });
  var hiddenTabs = {};
  Array.prototype.forEach.call(grid.querySelectorAll(":scope > details.ts-details"), function (d) {
    var t = MAP[d.id];
    if (t && known.indexOf(t) === -1) hiddenTabs[d.id] = true;
  });

  function show(name, focus) {
    if (known.indexOf(name) === -1) name = "overview";
    screen.classList.add("hub-tabs-on");
    screen.setAttribute("data-hub-active", name);
    tabs.forEach(function (t) {
      var on = t.getAttribute("data-hub-tab") === name;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
    });
    overviewBlocks.forEach(function (el) { el.hidden = name !== "overview"; });
    Array.prototype.forEach.call(grid.querySelectorAll(":scope > details.ts-details"), function (d) {
      var mine = d.getAttribute("data-hub-tab-of") === name && !hiddenTabs[d.id];
      d.hidden = !mine;
      if (mine && name !== "overview") d.open = true;
    });
  }
  function tabFor(hash) {
    if (!hash || hash.length < 2) return null;
    var el;
    try { el = document.getElementById(decodeURIComponent(hash.slice(1))); } catch (e) { return null; }
    if (!el) return null;
    var d = el.closest("details.ts-details[data-hub-tab-of]");
    if (d) return { tab: d.getAttribute("data-hub-tab-of"), el: el, details: d };
    return { tab: "overview", el: el, details: null };
  }
  function fromHash(scroll) {
    var hit = tabFor(window.location.hash);
    if (!hit) return false;
    show(hit.tab, false);
    if (hit.details) hit.details.open = true;
    if (scroll) hit.el.scrollIntoView({ block: "start" });
    return true;
  }
  tabs.forEach(function (t, i) {
    t.addEventListener("click", function (ev) {
      ev.preventDefault();
      show(t.getAttribute("data-hub-tab"), false);
      if (history.replaceState) history.replaceState(null, "", window.location.pathname + window.location.search);
    });
    t.addEventListener("keydown", function (ev) {
      var n = null;
      if (ev.key === "ArrowRight") n = tabs[(i + 1) % tabs.length];
      else if (ev.key === "ArrowLeft") n = tabs[(i - 1 + tabs.length) % tabs.length];
      else if (ev.key === "Home") n = tabs[0];
      else if (ev.key === "End") n = tabs[tabs.length - 1];
      if (n) { ev.preventDefault(); show(n.getAttribute("data-hub-tab"), true); }
    });
  });
  bar.hidden = false;
  if (!fromHash(true)) show("overview", false);
  window.addEventListener("hashchange", function () { fromHash(true); });
  window.addEventListener("beforeprint", function () { Array.prototype.forEach.call(screen.querySelectorAll("details.ph-more"), function (d) { d.open = true; }); screen.classList.remove("hub-tabs-on"); overviewBlocks.forEach(function (e) { e.hidden = false; }); Array.prototype.forEach.call(grid.querySelectorAll("details.ts-details"), function (d) { d.hidden = false; }); });
  window.addEventListener("afterprint", function () { show(screen.getAttribute("data-hub-active") || "overview", false); });
})();
