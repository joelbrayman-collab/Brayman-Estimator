// Calendar month view (Joel, 20 Oct 2026): weeks scroll from 3 months back to 12 ahead. Each month opens
// with a heading that CSS keeps at the top while that month is in view; this opens the view on the chosen
// month and keeps the page title on the same month as that heading. No timers, nothing sent anywhere.
(function () {
  // The month box takes the height from its own top to the bottom of the screen (28 Oct 2026): what sits above it
  // (the selected day, the period, Text notices, Print) can wrap to a second row on a laptop, so its top is
  // measured rather than assumed. CSS shares that height between the open month's weeks.
  function fit(box) {
    var holder = box.closest(".cal-workspace");
    if (!holder) return;
    var top = box.getBoundingClientRect().top + window.pageYOffset;
    holder.style.setProperty("--cal-avail", Math.max(0, Math.floor(window.innerHeight - top - 5)) + "px");
  }
  function bandHeightOf(box) {
    var band = box.querySelector(".cal-month-band");
    return band ? band.offsetHeight : 0;
  }
  // The week whose top is at (or just above) the visible top, and how far into it the box is scrolled.
  function topWeek(box) {
    var weeks = box.querySelectorAll(".home-week");
    var edge = box.scrollTop + bandHeightOf(box) + 1;
    var found = null;
    for (var i = 0; i < weeks.length; i++) { if (weeks[i].offsetTop <= edge) found = weeks[i]; else break; }
    var into = found ? box.scrollTop - (found.offsetTop - bandHeightOf(box)) : 0;
    // Kept as a share of the week, so it still means the same place when the weeks change height.
    return found ? { week: found, share: found.offsetHeight ? into / found.offsetHeight : 0 } : null;
  }
  function setUp(box) {
    fit(box);
    var title = document.querySelector("[data-month-title-live]");
    var starts = box.querySelectorAll(".home-week[data-month-anchor]");
    var anchor = box.querySelector('.home-week[data-month-anchor="' + box.getAttribute("data-open-month") + '"]');
    // The box is positioned, so offsets are inside it; open with the month's heading at the top.
    function moved() { return box.hasAttribute("data-moved"); }
    function place() {
      if (anchor && !moved()) box.scrollTop = anchor.offsetTop - bandHeightOf(box);
    }
    // Size the box, then put it back where it was meant to be (27 Dec 2026). The weeks share the box's height, so any
    // change to it (the window resized, the fonts, the toolbar wrapping) moves every week; the selected month is placed
    // again, or, once the reader has scrolled, the week they were reading keeps its place.
    // What the reader is looking at is remembered as they scroll, not measured at resize time, when the layout has
    // already begun to change under it.
    var reading = null, own = false;
    box.addEventListener("scroll", function () { if (!own && moved()) reading = topWeek(box); }, { passive: true });
    function relayout() {
      if (moved() && !reading) reading = topWeek(box);
      fit(box);
      own = true;
      if (moved() && reading) box.scrollTop = reading.week.offsetTop - bandHeightOf(box) + reading.share * reading.week.offsetHeight;
      else place();
      window.requestAnimationFrame(function () { window.requestAnimationFrame(function () { own = false; }); });
    }
    box.relayoutMonth = relayout;
    place();
    // Only a deliberate move counts: wheel, touch, a press on the box or its scrollbar, or a key pressed inside it.
    ["wheel", "touchstart", "pointerdown", "keydown"].forEach(function (kind) {
      box.addEventListener(kind, function () { box.setAttribute("data-moved", "true"); }, { passive: true });
    });
    // Fonts and the page's own layout settle after this runs and change the weeks' height.
    window.addEventListener("load", relayout);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(relayout);
    if (window.ResizeObserver) {
      var scheduled = false;
      new window.ResizeObserver(function () {
        if (scheduled) return;
        scheduled = true;
        window.requestAnimationFrame(function () { scheduled = false; relayout(); });
      }).observe(box);
    }
    // The weekday header leaves room for the scrollbar, so the day columns line up.
    var head = box.parentNode.querySelector(".home-dow");
    if (head) head.style.paddingRight = (box.offsetWidth - box.clientWidth) + "px";
    if (!title || !starts.length) return;
    var pending = false;
    function follow() {
      pending = false;
      // The month whose heading is at the top: the last month whose heading has reached the top.
      var current = starts[0];
      for (var i = 0; i < starts.length; i++) {
        if (starts[i].offsetTop - bandHeightOf(box) <= box.scrollTop + 1) current = starts[i]; else break;
      }
      var text = current.getAttribute("data-month-title");
      if (text && title.textContent !== text) title.textContent = text;
    }
    box.addEventListener("scroll", function () {
      if (!pending) { pending = true; window.requestAnimationFrame(follow); }
    }, { passive: true });
    follow();
  }
  function run() {
    var boxes = document.querySelectorAll("[data-month-scroll]");
    for (var i = 0; i < boxes.length; i++) setUp(boxes[i]);
    var waiting = false;
    function refit() {
      if (waiting) return;
      waiting = true;
      window.requestAnimationFrame(function () {
        waiting = false;
        for (var j = 0; j < boxes.length; j++) { if (boxes[j].relayoutMonth) boxes[j].relayoutMonth(); else fit(boxes[j]); }
      });
    }
    window.addEventListener("resize", refit, { passive: true });
    window.addEventListener("orientationchange", refit, { passive: true });
    if (window.visualViewport) window.visualViewport.addEventListener("resize", refit, { passive: true });
    // Viewport-first (2 Nov 2026): what sits above the box can still change height after DOMContentLoaded (the
    // fonts, the header's buttons and the toolbar wrapping), which left the box's bottom below the screen. Measure
    // again once the page has fully loaded.
    window.addEventListener("load", refit);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run);
  else run();
})();
