/* Design Standard V1: Proposal workspace (Figma Proposal Workspace): tabs Proposal / Approvals / Revision History over the
   existing proposal page. Progressive enhancement: every section, form, data-* hook and the CaliSIGN, send and acceptance
   flows stay in the page; this only shows one tab at a time. The Proposal tab shows the existing proposal preview in a frame.
   Without this script the page is the existing page. */
(function () {
  "use strict";
  var bar = document.querySelector("[data-prop-tabs]");
  if (!bar) return;
  bar.hidden = false;
  document.body.classList.add("prop-tabs-on");
  var tabs = Array.prototype.slice.call(bar.querySelectorAll("[role=tab]"));
  var blocks = Array.prototype.slice.call(document.querySelectorAll("[data-prop-tab]"));
  var KEY = "prop-tab:" + window.location.pathname;
  var current = "proposal";
  function names(b) { return b.getAttribute("data-prop-tab").split(" "); }
  function remember(n) { try { window.sessionStorage.setItem(KEY, n); } catch (e) { /* light per-viewer convenience only */ } }
  function remembered() { try { return window.sessionStorage.getItem(KEY); } catch (e) { return null; } }
  function show(name, focus) {
    current = name;
    remember(name);
    document.body.classList.add("prop-tabs-on");
    tabs.forEach(function (t) {
      var on = t.getAttribute("data-prop-tab-btn") === name;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
    });
    blocks.forEach(function (b) { b.hidden = names(b).indexOf(name) === -1; });
  }
  function fromHash() {
    var id = (window.location.hash || "").slice(1), el = id && document.getElementById(id);
    var b = el && el.closest("[data-prop-tab]");
    if (!b) return false;
    show(names(b)[0], false);
    var d = el.closest("details"); if (d) d.open = true;
    el.scrollIntoView({ block: "start" });
    return true;
  }
  tabs.forEach(function (t, i) {
    t.addEventListener("click", function (ev) { ev.preventDefault(); show(t.getAttribute("data-prop-tab-btn"), false); });
    t.addEventListener("keydown", function (ev) {
      var n = null;
      if (ev.key === "ArrowRight") n = tabs[(i + 1) % tabs.length];
      else if (ev.key === "ArrowLeft") n = tabs[(i - 1 + tabs.length) % tabs.length];
      else if (ev.key === "Home") n = tabs[0];
      else if (ev.key === "End") n = tabs[tabs.length - 1];
      if (n) { ev.preventDefault(); show(n.getAttribute("data-prop-tab-btn"), true); }
    });
  });
  bar.hidden = false;
  if (!fromHash()) {
    var r = remembered();
    var accepted = document.querySelector("[data-proposal-acceptance], [data-proposal-declined]");
    var pick = tabs.some(function (t) { return t.getAttribute("data-prop-tab-btn") === r; }) ? r
      : (accepted ? "approvals" : "proposal");
    show(pick, false);
  }
  window.addEventListener("hashchange", fromHash);
  window.addEventListener("beforeprint", function () { blocks.forEach(function (b) { b.hidden = false; if (b.tagName === "DETAILS") b.open = true; }); });
  window.addEventListener("afterprint", function () { show(current, false); });
})();
