/* Start-date calendar for the client's Accept form (Joel, 21 Dec 2026).
   Progressive: without this script the field is a normal date box. With it, a branded pop-up calendar. */
(function () {
  var input = document.querySelector("[data-requested-start]");
  if (!input) return;
  var MONTHS = ["January","February","March","April","May","June","July","August","September","October","November","December"];
  var DAYS = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"];
  function iso(d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
  function parse(s) { var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ""); return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null; }
  var today = new Date(); today = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  var min = parse(input.getAttribute("min")) || today;
  if (min < today) min = today;
  var selected = parse(input.value);
  var view = new Date((selected || min).getFullYear(), (selected || min).getMonth(), 1);

  var wrap = document.createElement("div"); wrap.className = "sdp";
  var shown = document.createElement("input");
  shown.type = "text"; shown.readOnly = true; shown.className = "form-control sdp-field";
  shown.placeholder = "Choose a date"; shown.setAttribute("aria-haspopup", "dialog");
  shown.setAttribute("aria-label", "Date the project will be ready to start");
  if (input.closest("[data-calisign-start-date]")) {
    shown.id = "start-date-display";
    var dateLabel = input.parentNode.querySelector('label[for="requested_start_date"]');
    if (dateLabel) dateLabel.htmlFor = shown.id;
    input.setAttribute("aria-label", shown.getAttribute("aria-label"));
    input.tabIndex = -1;
    input.addEventListener("invalid", function (e) {
      e.preventDefault();
      shown.focus();
      open();
    });
  }
  var icon = document.createElement("span"); icon.className = "sdp-icon"; icon.setAttribute("aria-hidden", "true"); icon.textContent = "\uD83D\uDCC5";
  var pop = document.createElement("div"); pop.className = "sdp-pop"; pop.hidden = true; pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", "Choose the date the project will be ready to start");
  input.parentNode.insertBefore(wrap, input);
  input.classList.add("sdp-native");
  input.setAttribute("min", iso(min));
  wrap.appendChild(input); wrap.appendChild(shown); wrap.appendChild(icon); wrap.appendChild(pop);

  function label(d) {
    if (shown.id === "start-date-display") {
      return d.toLocaleDateString("en-CA", { year: "numeric", month: "short", day: "numeric" });
    }
    return d.toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" }); }
  function set(d) { selected = d; input.value = iso(d); shown.value = label(d); shown.setCustomValidity(""); close(); input.dispatchEvent(new Event("change", { bubbles: true })); }
  function render() {
    var y = view.getFullYear(), m = view.getMonth();
    var first = new Date(y, m, 1).getDay(), count = new Date(y, m + 1, 0).getDate();
    var prevOk = new Date(y, m, 0) >= min;
    var html = '<div class="sdp-head"><button type="button" class="sdp-nav" data-dir="-1" aria-label="Previous month"' + (prevOk ? "" : " disabled") + '>\u2039</button>' +
      '<div class="sdp-title">' + MONTHS[m] + " " + y + '</div><button type="button" class="sdp-nav" data-dir="1" aria-label="Next month">\u203A</button></div><div class="sdp-grid">';
    DAYS.forEach(function (n) { html += '<div class="sdp-dow">' + n + "</div>"; });
    for (var i = 0; i < first; i++) html += "<div></div>";
    for (var d = 1; d <= count; d++) {
      var day = new Date(y, m, d), off = day < min, cls = "sdp-day";
      if (off) cls += " is-off"; if (day.getTime() === today.getTime()) cls += " is-today";
      if (selected && day.getTime() === selected.getTime()) cls += " is-selected";
      if (day.getDay() === 0 || day.getDay() === 6) cls += " is-weekend";
      html += '<button type="button" class="' + cls + '" data-day="' + iso(day) + '"' + (off ? " disabled" : "") + ">" + d + "</button>";
    }
    html += '</div><div class="sdp-foot">Pick the date your project will be ready for us to start.</div>';
    pop.innerHTML = html;
  }
  function open() { render(); pop.hidden = false; shown.setAttribute("aria-expanded", "true"); }
  function close() { pop.hidden = true; shown.setAttribute("aria-expanded", "false"); }
  shown.addEventListener("click", function () { pop.hidden ? open() : close(); });
  icon.addEventListener("click", function () { shown.focus(); pop.hidden ? open() : close(); });
  shown.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " " || e.key === "ArrowDown") { e.preventDefault(); open(); } if (e.key === "Escape") close(); });
  pop.addEventListener("click", function (e) {
    e.stopPropagation(); // the grid is redrawn below, so the outside-click check must not see a detached button
    var nav = e.target.closest(".sdp-nav"), day = e.target.closest(".sdp-day");
    if (nav && !nav.disabled) { view = new Date(view.getFullYear(), view.getMonth() + +nav.getAttribute("data-dir"), 1); render(); }
    if (day && !day.disabled) set(parse(day.getAttribute("data-day")));
  });
  document.addEventListener("click", function (e) { if (!wrap.contains(e.target)) close(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });
  if (selected) shown.value = label(selected);
  var form = shown.form;
  if (form) form.addEventListener("submit", function (e) {
    if (!input.value) { e.preventDefault(); shown.setCustomValidity("Pick the date your project will be ready to start."); shown.reportValidity(); open(); }
  });
})();
