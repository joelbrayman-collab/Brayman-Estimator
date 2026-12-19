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
    var KEY = "calisignGroupNumbers";
    function numbers(raw) {
      var out = [];
      String(raw || "").split(/[,;\n]+/).forEach(function (piece) {
        var digits = piece.replace(/[^0-9+]/g, "");
        if (digits.replace(/[^0-9]/g, "").length >= 7 && out.indexOf(digits) < 0) out.push(digits);
      });
      return out;
    }
    function rebuild() {
      var first = numbers(customer ? customer.value : "");
      var all = first.slice();
      numbers(input.value + "," + (link.getAttribute("data-calisign-default-group") || "")).forEach(function (n) { if (all.indexOf(n) < 0) all.push(n); });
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
    }
    link.addEventListener("click", function (event) { if (link.getAttribute("aria-disabled") === "true") event.preventDefault(); });
    try { var saved = localStorage.getItem(KEY); if (saved) input.value = saved; } catch (e) {}
    input.addEventListener("input", function () { try { localStorage.setItem(KEY, input.value); } catch (e) {} rebuild(); });
    if (customer) customer.addEventListener("input", rebuild);
    rebuild();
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
