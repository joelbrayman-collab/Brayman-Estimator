/* CaliSIGN (28 Oct 2026): one deliberate press per signing action, and the typed-signature preview.
   A form marked data-calisign-once sends once: the pressed button is held and says what is happening. A field
   marked data-calisign-name mirrors into its data-calisign-preview element (the signature as it will appear).
   The server is still the guard: a second signature is refused there too. */
(function () {
  document.querySelectorAll("form[data-calisign-once]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (form.dataset.sent) { event.preventDefault(); return; }
      if (form.checkValidity && !form.checkValidity()) return;
      form.dataset.sent = "1";
      var button = event.submitter || form.querySelector("button[type=submit]");
      setTimeout(function () {
        form.querySelectorAll("button[type=submit]").forEach(function (b) { b.disabled = true; b.setAttribute("aria-disabled", "true"); });
        if (button) { button.dataset.label = button.textContent; button.textContent = "Working…"; }
      }, 0);
    });
  });
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) return;
    document.querySelectorAll("form[data-calisign-once]").forEach(function (form) {
      delete form.dataset.sent;
      form.querySelectorAll("button[type=submit]").forEach(function (b) { b.disabled = false; if (b.dataset.label) b.textContent = b.dataset.label; });
    });
  });
  document.querySelectorAll("[data-calisign-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var text = button.getAttribute("data-calisign-copy") || "";
      var done = function () { button.textContent = "Copied"; setTimeout(function () { button.textContent = "Copy link"; }, 2500); };
      var fallback = function () {
        var box = button.closest("[data-calisign-share]").querySelector("input[data-signing-invitation]");
        box.focus(); box.select();
        try { if (document.execCommand("copy")) { done(); return; } } catch (e) {}
        button.textContent = "Press Cmd+C to copy";
      };
      if (navigator.clipboard && navigator.clipboard.writeText) { navigator.clipboard.writeText(text).then(done, fallback); } else { fallback(); }
    });
  });
  document.querySelectorAll("[data-calisign-group-numbers]").forEach(function (input) {
    var scope = input.closest("[data-calisign-share]");
    var link = scope.querySelector("[data-calisign-text]");
    var customer = scope.querySelector("[data-calisign-customer-phone]");
    var warning = scope.querySelector("[data-calisign-phone-warning]");
    var nameBox = scope.querySelector("[data-calisign-group-name]");
    var addButton = scope.querySelector("[data-calisign-group-add]");
    var chips = scope.querySelector("[data-calisign-chips]");
    var summary = scope.querySelector("[data-calisign-summary]");
    var KEY = "calisignGroupPeople";
    var people = [];
    function numbers(raw) {
      var out = [];
      String(raw || "").split(/[,;\n]+/).forEach(function (piece) {
        var digits = piece.replace(/[^0-9+]/g, "");
        if (digits.replace(/[^0-9]/g, "").length >= 7 && out.indexOf(digits) < 0) out.push(digits);
      });
      return out;
    }
    function pretty(n) { var d = n.replace(/[^0-9]/g, ""); return d.length === 10 ? d.slice(0, 3) + " " + d.slice(3, 6) + " " + d.slice(6) : n; }
    function save() { try { localStorage.setItem(KEY, JSON.stringify(people)); } catch (e) {} }
    function drawChips() {
      chips.textContent = "";
      people.forEach(function (person, index) {
        var li = document.createElement("li");
        li.className = "calisign-chip-person";
        li.appendChild(document.createTextNode((person.name ? person.name + " " : "") + pretty(person.number) + " "));
        var x = document.createElement("button");
        x.type = "button"; x.textContent = "x"; x.setAttribute("aria-label", "Remove " + (person.name || person.number));
        x.addEventListener("click", function () { people.splice(index, 1); save(); drawChips(); rebuild(); });
        li.appendChild(x);
        chips.appendChild(li);
      });
    }
    function rebuild() {
      var first = numbers(customer ? customer.value : "");
      var all = first.slice();
      people.forEach(function (p) { if (all.indexOf(p.number) < 0) all.push(p.number); });
      numbers(link.getAttribute("data-calisign-default-group") || "").forEach(function (n) { if (all.indexOf(n) < 0) all.push(n); });
      var ok = first.length > 0;
      link.classList.toggle("is-disabled", !ok);
      if (ok) { link.removeAttribute("aria-disabled"); link.removeAttribute("data-calisign-needs-phone"); }
      else { link.setAttribute("aria-disabled", "true"); link.setAttribute("data-calisign-needs-phone", "true"); }
      if (warning) warning.hidden = ok;
      // Apple's Messages (iPhone, iPad, Mac) keeps only the first number of "sms:a,b"; it needs sms://open?addresses=a,b.
      // Android takes the standard comma form.
      var apple = /iPhone|iPad|iPod|Macintosh|Mac OS X/.test(navigator.userAgent || "") || String(navigator.platform || "").indexOf("Mac") === 0;
      var body = link.getAttribute("data-calisign-body");
      link.setAttribute("href", !ok ? "#" : apple ? "sms://open?addresses=" + all.join(",") + "/&body=" + body : "sms:" + all.join(",") + "?&body=" + body);
      link.setAttribute("data-calisign-recipients", all.join(","));
      if (summary) {
        var names = people.map(function (p) { return (p.name || pretty(p.number)); });
        summary.textContent = ok ? "This text goes to: the customer (" + pretty(first[0]) + ")" + (names.length ? ", " + names.join(", ") : "") + "." : "";
      }
    }
    function add() {
      var list = numbers(input.value);
      if (!list.length) { input.focus(); return; }
      list.forEach(function (n) {
        var exists = people.some(function (p) { return p.number === n; });
        if (!exists) people.push({ name: (nameBox && list.length === 1 ? nameBox.value.trim() : ""), number: n });
      });
      input.value = ""; if (nameBox) nameBox.value = "";
      save(); drawChips(); rebuild();
    }
    // A number typed but not yet added is added when Text is pressed, so it is never silently left out.
    link.addEventListener("click", function (event) {
      if (numbers(input.value).length) add();
      if (link.getAttribute("aria-disabled") === "true") event.preventDefault();
    });
    try { var saved = JSON.parse(localStorage.getItem(KEY) || "[]"); if (Array.isArray(saved)) people = saved.filter(function (p) { return p && p.number; }); } catch (e) {}
    if (addButton) addButton.addEventListener("click", add);
    [input, nameBox].forEach(function (box) { if (box) box.addEventListener("keydown", function (event) { if (event.key === "Enter") { event.preventDefault(); add(); } }); });
    if (customer) customer.addEventListener("input", rebuild);
    drawChips(); rebuild();
  });
  document.querySelectorAll("[data-calisign-name]").forEach(function (input) {
    var scope = input.closest("[data-calisign-adopt]") || document;
    var preview = scope.querySelector("[data-calisign-preview]");
    if (!preview) return;
    var empty = preview.getAttribute("data-empty") || "";
    function show() { var v = (input.value || "").trim(); preview.textContent = v || empty; preview.classList.toggle("is-empty", !v); }
    input.addEventListener("input", show);
    show();
  });
})();
