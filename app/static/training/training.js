(function () {
  var token = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
  // Screenshot full size.
  var box = document.querySelector("[data-lightbox]");
  document.querySelectorAll("[data-enlarge]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (!box || !box.showModal) { window.open(btn.querySelector("img").src, "_blank"); return; }
      var img = box.querySelector("img"); var src = btn.querySelector("img");
      img.src = src.src; img.alt = src.alt; box.showModal();
    });
  });
  if (box) box.addEventListener("click", function (e) { if (e.target === box || e.target.tagName === "IMG") box.close(); });
  // The Tutor follows the step the trainee is on (a ticked step moves it on; tapping a step points it there).
  function followStep(card) {
    var tutor = document.querySelector("[data-tutor]");
    if (!tutor || !card) return;
    var n = Number(card.getAttribute("data-step-card"));
    var set = function (sel, val) { var el = tutor.querySelector(sel); if (el) el.textContent = val; };
    set("[data-tutor-number]", String(n + 1));
    var title = tutor.querySelector("[data-tutor-title]");
    if (title) title.innerHTML = "Step <span data-tutor-number>" + (n + 1) + "</span>: ";
    if (title) title.appendChild(document.createTextNode(card.getAttribute("data-t-title")));
    set("[data-tutor-why]", card.getAttribute("data-t-why"));
    set("[data-tutor-app]", card.getAttribute("data-t-app"));
    set("[data-tutor-where]", card.getAttribute("data-t-where"));
    set("[data-tutor-do]", card.getAttribute("data-t-do"));
    set("[data-tutor-expect]", card.getAttribute("data-t-expect"));
    var input = tutor.querySelector("[data-tutor-step-input]"); if (input) input.value = String(n);
    tutor.setAttribute("data-step", String(n));
  }
  document.querySelectorAll("[data-step-card]").forEach(function (card) {
    card.addEventListener("click", function (e) {
      if (e.target.closest("button, a, input, summary, form")) return;
      document.querySelectorAll("[data-step-card]").forEach(function (c) { c.classList.remove("is-current"); });
      card.classList.add("is-current");
      followStep(card);
    });
  });

  // A missing reply may follow a committed save. Never resubmit the POST.
  function readReply(response) {
    if (response.redirected || response.status === 401 || response.status === 400) {
      throw new Error("refresh");
    }
    if (!response.ok) throw new Error("Unexpected training response");
    return response.json();
  }
  function recover(form, message, action) {
    var notice = document.createElement("p");
    notice.className = "tc-answer";
    notice.setAttribute("data-save-recovery", "");
    notice.setAttribute("role", "alert");
    notice.tabIndex = -1;
    notice.textContent = message + " ";
    if (action) {
      var link = document.createElement("a");
      link.textContent = action;
      link.href = window.location.pathname + window.location.search;
      notice.appendChild(link);
    }
    form.appendChild(notice);
    notice.focus();
  }

  // Step check-offs: tick a step and it turns green at once; the tick is saved on the server.
  document.querySelectorAll("[data-tick-form]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var button = form.querySelector("[data-tick]");
      if (button.disabled) return;
      button.disabled = true;
      fetch(form.action, { method: "POST", body: new FormData(form), headers: { "X-Requested-With": "fetch", "X-CSRFToken": token } })
        .then(readReply)
        .then(function (data) {
          if (typeof data.done !== "boolean") throw new Error("Missing step result");
          button.disabled = false;
          var card = form.closest("[data-step-card]");
          var btn = form.querySelector("[data-tick]");
          var n = Number(card.getAttribute("data-step-card")) + 1;
          card.classList.toggle("is-done", data.done);
          btn.classList.toggle("is-done", data.done);
          btn.setAttribute("aria-pressed", data.done ? "true" : "false");
          btn.querySelector(".tc-tick-box").textContent = data.done ? "\u2713" : "";
          btn.querySelector(".tc-tick-label").textContent = data.done ? "Done" : "I did this step";
          card.querySelector(".tc-check").textContent = data.done ? "\u2713" : String(n);
          form.querySelector('[name="done"]').value = data.done ? "0" : "1";
          var count = document.querySelector("[data-ticked]"); if (count) count.textContent = data.ticked;
          var bar = document.querySelector("[data-step-bar]"); if (bar) bar.style.width = Math.round(100 * data.ticked / data.total) + "%";
          document.querySelectorAll("[data-step-card]").forEach(function (c) { c.classList.remove("is-current"); });
          var next = document.querySelector("[data-step-card]:not(.is-done)");
          if (data.done) {
            if (next) { next.classList.add("is-current"); followStep(next); next.scrollIntoView({ behavior: "smooth", block: "start" }); }
            else { var ex = document.getElementById("exercise"); if (ex) ex.scrollIntoView({ behavior: "smooth", block: "start" }); }
          }
        })
        .catch(function () {
          recover(form, "We couldn’t confirm this step. Check your progress before marking it again.", "Check saved progress");
        });
    });
  });
  // Tutor: a header button opens it as a drawer that scrolls on its own; it starts closed on every page.
  // Closing and opening are still saved on the server (the same /training/tutor call as before).
  var tutor = document.querySelector("[data-tutor]");
  if (!tutor) return;
  document.documentElement.classList.add("tc-js");
  var toggle = tutor.querySelector("[data-tutor-toggle]");
  var launch = document.querySelector("[data-tutor-launch]");
  var tbtn = toggle.querySelector("[data-tutor-button]");
  var nav = document.querySelector(".tc-top .tc-nav") || document.querySelector(".tc-top");
  if (launch) { if (nav) nav.appendChild(launch); launch.hidden = false; }
  tbtn.textContent = "Minimize";
  tbtn.setAttribute("aria-expanded", "false");
  var saveState = function (minimized) {
    var body = new FormData(toggle);
    body.set("minimized", minimized ? "1" : "0");
    tutor.classList.toggle("is-min", minimized);
    fetch(toggle.action, { method: "POST", body: body, headers: { "X-Requested-With": "fetch", "X-CSRFToken": token } }).catch(function () {});
  };
  var setOpen = function (open, returnFocus) {
    tutor.classList.toggle("is-open", open);
    tbtn.setAttribute("aria-expanded", open ? "true" : "false");
    if (launch) launch.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) { var q = tutor.querySelector("#tutor-q"); (q || tutor).focus({ preventScroll: true }); }
    else if (returnFocus && launch) launch.focus();
    saveState(!open);
  };
  if (launch) launch.addEventListener("click", function () { setOpen(!tutor.classList.contains("is-open"), true); });
  toggle.addEventListener("submit", function (e) { e.preventDefault(); setOpen(false, true); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && tutor.classList.contains("is-open")) setOpen(false, true);
  });
  var ask = tutor.querySelector("[data-tutor-ask]");
  tutor.querySelectorAll("[data-tutor-quick]").forEach(function (chip) {
    chip.addEventListener("click", function () {
      ask.querySelector('[name="question"]').value = chip.getAttribute("data-tutor-quick");
      if (ask.requestSubmit) ask.requestSubmit(); else ask.dispatchEvent(new Event("submit", { cancelable: true }));
    });
  });
  var out = tutor.querySelector("[data-tutor-live]");
  ask.addEventListener("submit", function (e) {
    e.preventDefault();
    var button = ask.querySelector("button[type=submit]");
    if (button.disabled) return;
    button.disabled = true;
    var previous = ask.querySelector("[data-save-recovery]");
    if (previous) previous.remove();
    out.hidden = true;
    var body = new FormData(ask);
    fetch(ask.action, { method: "POST", body: body, headers: { "X-Requested-With": "fetch", "X-CSRFToken": token } })
      .then(readReply)
      .then(function (data) {
        if (!data.answer) throw new Error("Missing tutor answer");
        out.textContent = data.answer;
        out.hidden = false;
        button.disabled = false;
      })
      .catch(function (error) {
        button.disabled = false;
        if (error.message === "refresh") {
          recover(ask, "This page needs refreshing. Copy your question first, then reopen the page.", "Reopen page");
          return;
        }
        recover(ask, "The Tutor couldn’t answer. Your question is still here. Select Ask to try again.");
      });
  });
})();
