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
  document.querySelectorAll("[data-calisign-members]").forEach(function (box) {
    var link = box.querySelector("[data-calisign-text]");
    var customer = box.querySelector("[data-calisign-customer-phone]");
    var warning = box.querySelector("[data-calisign-phone-warning]");
    var input = box.querySelector("[data-calisign-group-numbers]");
    var nameBox = box.querySelector("[data-calisign-group-name]");
    var addButton = box.querySelector("[data-calisign-group-add]");
    var confirmButton = box.querySelector("[data-calisign-confirm-group]");
    var list = box.querySelector("[data-calisign-member-list]");
    var summary = box.querySelector("[data-calisign-summary]");
    var customerName = box.getAttribute("data-calisign-customer-name") || "The customer";
    var myName = box.getAttribute("data-calisign-my-name") || "";
    // Never load the old browser-wide list into a different project or account.
    var scope = box.getAttribute("data-group-scope");
    var KEY = scope && "calisignGroupPeople:" + scope;
    var people = [];
    var confirmed = false;
    function numbers(raw) {
      var out = [];
      String(raw || "").split(/[,;\n]+/).forEach(function (piece) {
        var digits = piece.replace(/[^0-9+]/g, "");
        if (digits.replace(/[^0-9]/g, "").length >= 7 && out.indexOf(digits) < 0) out.push(digits);
      });
      return out;
    }
    function pretty(n) { var d = n.replace(/[^0-9]/g, ""); return d.length === 10 ? d.slice(0, 3) + " " + d.slice(3, 6) + " " + d.slice(6) : n; }
    function save() { if (!KEY) return; try { localStorage.setItem(KEY, JSON.stringify(people)); } catch (e) {} }
    function row(label, detail, removeIndex) {
      var li = document.createElement("li");
      li.className = "calisign-member";
      var text = document.createElement("span");
      text.textContent = label + (detail ? " - " + detail : "");
      li.appendChild(text);
      if (removeIndex !== null) {
        var x = document.createElement("button");
        x.type = "button"; x.textContent = "Remove"; x.setAttribute("aria-label", "Remove " + label);
        x.addEventListener("click", function () { people.splice(removeIndex, 1); confirmed = false; save(); render(); });
        li.appendChild(x);
      }
      list.appendChild(li);
    }
    function members() {
      var first = numbers(customer ? customer.value : "");
      var all = first.slice();
      var defaults = [];
      try { defaults = JSON.parse(link.getAttribute("data-calisign-default-people") || "[]"); } catch (e) {}
      people.forEach(function (p) { if (all.indexOf(p.number) < 0) all.push(p.number); });
      defaults.forEach(function (d) { if (all.indexOf(d.number) < 0) all.push(d.number); });
      return { first: first, all: all, defaults: defaults };
    }
    function render() {
      var m = members();
      list.textContent = "";
      row(customerName + " (customer)", m.first.length ? m.first.map(pretty).join(", ") : "NUMBER MISSING", null);
      people.forEach(function (p, i) { row(p.name || "Added", pretty(p.number), i); });
      m.defaults.forEach(function (d) { if (!people.some(function (p) { return p.number === d.number; })) row((d.name || "Company group") + " (company group)", pretty(d.number), null); });
      if (myName) row(myName + " (you, sending)", "added automatically by Messages", null);
      var ok = m.first.length > 0;
      if (warning) warning.hidden = ok;
      var ready = ok && confirmed;
      link.classList.toggle("is-disabled", !ready);
      if (ready) { link.removeAttribute("aria-disabled"); } else { link.setAttribute("aria-disabled", "true"); }
      if (!ok) link.setAttribute("data-calisign-needs-phone", "true"); else link.removeAttribute("data-calisign-needs-phone");
      if (confirmed) link.removeAttribute("data-calisign-needs-confirm"); else link.setAttribute("data-calisign-needs-confirm", "true");
      confirmButton.textContent = confirmed ? "Group confirmed" : "Confirm group";
      confirmButton.classList.toggle("is-primary", !confirmed);
      confirmButton.disabled = !ok;
      // Apple's Messages (iPhone, iPad, Mac) keeps only the first number of "sms:a,b"; it needs sms://open?addresses=a,b.
      // Android takes the standard comma form.
      var apple = /iPhone|iPad|iPod|Macintosh|Mac OS X/.test(navigator.userAgent || "") || String(navigator.platform || "").indexOf("Mac") === 0;
      var body = link.getAttribute("data-calisign-body");
      link.setAttribute("href", !ready ? "#" : apple ? "sms://open?addresses=" + m.all.join(",") + "/&body=" + body : "sms:" + m.all.join(",") + "?&body=" + body);
      link.setAttribute("data-calisign-recipients", m.all.join(","));
      link.textContent = ready ? "Text these " + (m.all.length + (myName ? 1 : 0)) + " people" : "Text it (group)";
      summary.textContent = !ok ? "" : confirmed ? "Confirmed. The text will go to everyone listed above." : "Not confirmed yet. Check the list, then press Confirm group.";
    }
    function add() {
      var nums = numbers(input.value);
      if (!nums.length) { input.focus(); return; }
      nums.forEach(function (n) {
        if (!people.some(function (p) { return p.number === n; })) people.push({ name: (nameBox && nums.length === 1 ? nameBox.value.trim() : ""), number: n });
      });
      input.value = ""; if (nameBox) nameBox.value = "";
      confirmed = false; save(); render();
    }
    link.addEventListener("click", function (event) { if (link.getAttribute("aria-disabled") === "true") event.preventDefault(); });
    try { var saved = JSON.parse((KEY && localStorage.getItem(KEY)) || "[]"); if (Array.isArray(saved)) people = saved.filter(function (p) { return p && p.number; }); } catch (e) {}
    addButton.addEventListener("click", add);
    // A number typed but not added is added to the list and NOT confirmed, so the list is always seen before it is used.
    confirmButton.addEventListener("click", function () {
      if (numbers(input.value).length) { add(); return; }
      if (members().first.length) { confirmed = true; render(); }
    });
    [input, nameBox].forEach(function (field) { if (field) field.addEventListener("keydown", function (event) { if (event.key === "Enter") { event.preventDefault(); add(); } }); });
    input.addEventListener("input", function () { confirmed = false; render(); });
    if (customer) customer.addEventListener("input", function () { confirmed = false; render(); });
    render();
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

// A saved contact replaces both manual fields. Reconfirm after changing the recipient.
document.querySelectorAll('form[data-calisign-send-form] [name="signer_contact_id"]').forEach(function (picker) {
  const form = picker.form;
  const fields = form.querySelectorAll('[name="signer_name"], [name="signer_email"]');
  const ready = form.querySelector('[name="confirm_ready"]');
  const label = ready.closest('label').querySelector('span');
  const original = label.textContent;
  function sync() {
    const saved = Boolean(picker.value);
    fields.forEach(function (field) {
      field.disabled = saved;
      field.closest('label').hidden = saved;
    });
    label.textContent = saved ? 'Confirm this is ready to send to ' + picker.selectedOptions[0].textContent.trim() : original;
    ready.checked = false;
  }
  picker.addEventListener('change', sync);
  fields.forEach(function (field) {
    field.addEventListener('input', function () { ready.checked = false; });
  });
  window.addEventListener('pageshow', sync);
  sync();
});
