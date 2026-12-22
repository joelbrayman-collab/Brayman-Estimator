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

  function openSections() {
    return Array.prototype.filter.call(grid.querySelectorAll(":scope > details.ts-details"), function (d) {
      return d.open && !hiddenTabs[d.id];
    });
  }
  function show(name, focus) {
    if (known.indexOf(name) === -1) name = "overview";
    screen.classList.add("hub-tabs-on");
    var multi = openSections().length > 1;
    if (multi) screen.setAttribute("data-hub-multi", "true");
    else screen.removeAttribute("data-hub-multi");
    screen.setAttribute("data-hub-active", name);
    tabs.forEach(function (t) {
      var on = t.getAttribute("data-hub-tab") === name;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
    });
    if (multi) {
      overviewBlocks.forEach(function (el) { el.hidden = false; });
      Array.prototype.forEach.call(grid.querySelectorAll(":scope > details.ts-details"), function (d) {
        d.hidden = !d.open || !!hiddenTabs[d.id];
      });
      return;
    }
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
  // Cost Control (Figma CostControl): inside the Costs tab the existing Money section is shown as sub-tabs: Cost Overview
  // (estimated versus actual), Baseline (a link to the project baseline) and Actual Costs (record an actual direct cost).
  // Built only for a person who already sees the Costs tab; nothing is computed or removed.
  (function costControl() {
    var money = grid.querySelector(":scope > #ts-money");
    if (!money || known.indexOf("costs") === -1) return;
    var body = money.querySelector(":scope > .ts-details-body");
    if (!body) return;
    var panels = Array.prototype.filter.call(body.children, function (c) { return c.matches("section.form-panel"); });
    if (!panels.length) return;
    var bl = screen.querySelector("[data-baseline-link]");
    var sub = document.createElement("div");
    sub.className = "ds-hubtabs cc-tabs";
    sub.setAttribute("role", "tablist");
    sub.setAttribute("aria-label", "Cost control functions");
    var defs = [
      ["overview", "Cost Overview"],
      ["baseline", "Baseline"],
      ["packages", "Package Controls"],
      ["commitments", "Commitments"]
    ];
    if (panels.length > 1) defs.push(["actuals", "Actual Costs"]);
    panels.forEach(function (p, i) { p.setAttribute("data-cc-panel", i === 0 ? "overview" : "actuals"); });
    var bp = document.createElement("section");
    bp.className = "form-panel cc-baseline";
    bp.setAttribute("data-cc-panel", "baseline");
    var h = document.createElement("h3"); h.textContent = "Approved baseline"; bp.appendChild(h);
    if (bl) {
      var a = document.createElement("a"); a.className = "button"; a.href = bl.getAttribute("href"); a.textContent = bl.textContent.trim();
      bp.appendChild(a);
    } else {
      var bmsg = document.createElement("p"); bmsg.className = "muted-copy";
      bmsg.textContent = "No locked estimate baseline yet. Lock the accepted estimate version to establish the committed cost baseline.";
      bp.appendChild(bmsg);
    }
    body.appendChild(bp);
    var pk = document.createElement("section");
    pk.className = "form-panel cc-packages";
    pk.setAttribute("data-cc-panel", "packages");
    var pkh = document.createElement("h3"); pkh.textContent = "Package Controls"; pk.appendChild(pkh);
    var pkm = document.createElement("p"); pkm.className = "muted-copy";
    pkm.textContent = "Trade package budget controls are not yet configured for this project. Cost-class totals are tracked under Cost Overview and Actual Costs.";
    pk.appendChild(pkm);
    body.appendChild(pk);
    var cm = document.createElement("section");
    cm.className = "form-panel cc-commitments";
    cm.setAttribute("data-cc-panel", "commitments");
    var cmh = document.createElement("h3"); cmh.textContent = "Commitments"; cm.appendChild(cmh);
    var cmm = document.createElement("p"); cmm.className = "muted-copy";
    cmm.textContent = "No purchase-order or subcontract commitments are recorded for this project. Direct cost actuals are recorded under Actual Costs.";
    cm.appendChild(cmm);
    body.appendChild(cm);
    function showCc(name, focus) {
      Array.prototype.forEach.call(sub.querySelectorAll("[role=tab]"), function (t) {
        var on = t.getAttribute("data-cc") === name;
        t.setAttribute("aria-selected", on ? "true" : "false"); t.tabIndex = on ? 0 : -1;
        if (on && focus) t.focus();
      });
      Array.prototype.forEach.call(body.querySelectorAll("[data-cc-panel]"), function (p) { p.hidden = p.getAttribute("data-cc-panel") !== name; });
    }
    defs.forEach(function (d, i) {
      var t = document.createElement("button");
      t.type = "button"; t.setAttribute("role", "tab"); t.setAttribute("data-cc", d[0]); t.textContent = d[1];
      t.addEventListener("click", function () { showCc(d[0], false); });
      t.addEventListener("keydown", function (ev) {
        var all = Array.prototype.slice.call(sub.querySelectorAll("[role=tab]")), n = null;
        if (ev.key === "ArrowRight") n = all[(i + 1) % all.length];
        else if (ev.key === "ArrowLeft") n = all[(i - 1 + all.length) % all.length];
        if (n) { ev.preventDefault(); showCc(n.getAttribute("data-cc"), true); }
      });
      sub.appendChild(t);
    });
    body.insertBefore(sub, body.firstChild);
    showCc("overview", false);
    // A deep link to a part of the Money section (for example #hub-monitor) must find its panel visible.
    window.addEventListener("hashchange", function () {
      var el = document.getElementById((window.location.hash || "").slice(1)), p = el && el.closest("[data-cc-panel]");
      if (p) showCc(p.getAttribute("data-cc-panel"), false);
    });
    window.addEventListener("beforeprint", function () { Array.prototype.forEach.call(body.querySelectorAll("[data-cc-panel]"), function (p) { p.hidden = false; }); });
  })();
  function syncTabForSection(d) {
    if (!d || !d.open || hiddenTabs[d.id]) return;
    var tab = d.getAttribute("data-hub-tab-of");
    if (!tab || known.indexOf(tab) === -1) return;
    if (screen.getAttribute("data-hub-active") !== tab) show(tab, false);
  }
  var reconcileTimer;
  function reconcileOpenTabs() {
    var hashHit = tabFor(window.location.hash);
    if (hashHit && hashHit.tab) {
      show(hashHit.tab, false);
      if (hashHit.details) hashHit.details.open = true;
      return;
    }
    var open = openSections();
    if (!open.length) return;
    if (open.length > 1) {
      show(screen.getAttribute("data-hub-active") || "overview", false);
      return;
    }
    var plans = document.getElementById("ts-plans");
    if (plans && plans.open && !hiddenTabs["ts-plans"] &&
        plans.querySelector("#drawing-requirement .drawing-requirement-actions button")) {
      syncTabForSection(plans);
      return;
    }
    syncTabForSection(open[open.length - 1]);
  }
  function scheduleReconcile() {
    clearTimeout(reconcileTimer);
    reconcileTimer = setTimeout(reconcileOpenTabs, 0);
  }
  Array.prototype.forEach.call(grid.querySelectorAll(":scope > details.ts-details"), function (d) {
    d.addEventListener("toggle", scheduleReconcile);
    if (typeof MutationObserver !== "undefined") {
      new MutationObserver(function () { if (d.open) scheduleReconcile(); })
        .observe(d, { attributes: true, attributeFilter: ["open"] });
    }
  });
  scheduleReconcile();
  screen.addEventListener("click", function (ev) {
    var a = ev.target.closest("a[href]");
    if (!a || !screen.contains(a)) return;
    var d = a.closest("details.ts-details[data-hub-tab-of]");
    if (!d) return;
    var tab = d.getAttribute("data-hub-tab-of");
    if (!tab || known.indexOf(tab) === -1) return;
    if (screen.getAttribute("data-hub-active") !== tab) show(tab, false);
  }, true);
  bar.hidden = false;
  if (!fromHash(true)) show("overview", false);
  window.addEventListener("hashchange", function () { fromHash(true); scheduleReconcile(); });
  window.addEventListener("beforeprint", function () { Array.prototype.forEach.call(screen.querySelectorAll("details.ph-more"), function (d) { d.open = true; }); screen.classList.remove("hub-tabs-on"); overviewBlocks.forEach(function (e) { e.hidden = false; }); Array.prototype.forEach.call(grid.querySelectorAll("details.ts-details"), function (d) { d.hidden = false; }); });
  window.addEventListener("afterprint", function () { show(screen.getAttribute("data-hub-active") || "overview", false); });
})();
