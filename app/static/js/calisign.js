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
    var link = input.closest("[data-calisign-share]").querySelector("[data-calisign-text]");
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
      var all = numbers(link.getAttribute("data-calisign-customer-phone") + "," + input.value);
      var server = (link.getAttribute("href").split("?")[0] || "sms:").replace(/^sms:/, "");
      numbers(server).forEach(function (n) { if (all.indexOf(n) < 0) all.push(n); });
      link.setAttribute("href", "sms:" + all.join(",") + "?&body=" + link.getAttribute("data-calisign-body"));
    }
    try { var saved = localStorage.getItem(KEY); if (saved) input.value = saved; } catch (e) {}
    input.addEventListener("input", function () { try { localStorage.setItem(KEY, input.value); } catch (e) {} rebuild(); });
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
