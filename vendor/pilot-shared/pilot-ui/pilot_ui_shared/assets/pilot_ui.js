(function () {
  "use strict";

  const root = document.getElementById("pilot-app");
  if (!root) return;

  const csrf = root.dataset.pilotCsrf || "";
  const threadEl = root.querySelector("[data-pilot-thread]");
  const emptyEl = root.querySelector("[data-pilot-empty]");
  const inputEl = root.querySelector("[data-pilot-input]");
  const sendEl = root.querySelector("[data-pilot-send]");
  const fileEl = root.querySelector("[data-pilot-file-input]");
  const chipsEl = root.querySelector("[data-pilot-attachment-chips]");
  const sessionListEl = root.querySelector("[data-pilot-session-list]");
  const historyAside = root.querySelector("[data-pilot-history]");

  let sessionId = null;
  let pendingFiles = [];
  let pendingAttachmentIds = [];
  let sending = false;

  function api(path, options) {
    const opts = Object.assign(
      {
        credentials: "same-origin",
        headers: {
          Accept: "application/json",
          "X-CSRF-Token": csrf,
        },
      },
      options || {}
    );
    if (opts.body && typeof opts.body === "object" && !(opts.body instanceof FormData)) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(Object.assign({ csrf_token: csrf }, opts.body));
    }
    return fetch("/pilot" + path, opts).then((r) => r.json().then((j) => ({ ok: r.ok, status: r.status, json: j })));
  }

  function escapeHtml(text) {
    const d = document.createElement("div");
    d.textContent = text;
    return d.innerHTML;
  }

  function formatAssistantHtml(text) {
    return escapeHtml(text || "").replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br>");
  }

  function setEmptyVisible(show) {
    if (!emptyEl) return;
    emptyEl.hidden = !show;
  }

  function renderConfirm(conf) {
    if (!conf) return "";
    const preview = conf.preview || {};
    const details = (preview.details || [])
      .map((line) => "<li>" + escapeHtml(line) + "</li>")
      .join("");
    return (
      '<div class="pilot-confirm" data-pilot-confirm="' +
      escapeHtml(conf.tool_call_id) +
      '">' +
      '<p class="pilot-confirm__title">' +
      escapeHtml(conf.title || preview.title || "Confirm action") +
      "</p>" +
      "<p>" +
      escapeHtml(preview.summary || "") +
      "</p>" +
      (details ? "<ul>" + details + "</ul>" : "") +
      '<div class="pilot-confirm__actions">' +
      '<button type="button" class="pilot-confirm__approve" data-pilot-approve="' +
      escapeHtml(conf.tool_call_id) +
      '">Confirm</button>' +
      '<button type="button" class="pilot-confirm__cancel" data-pilot-cancel="' +
      escapeHtml(conf.tool_call_id) +
      '">Cancel</button>' +
      "</div></div>"
    );
  }

  function renderReceipt(receipt) {
    if (!receipt || receipt.status !== "verified") return "";
    const lines = (receipt.problems || []).length
      ? receipt.problems
      : [receipt.summary || "Completed"];
    const records = receipt.records || [];
    const links = records
      .map((l) => '<li><a href="' + escapeHtml(l.url || "#") + '">' + escapeHtml(l.label || l.kind || "Open") + "</a></li>")
      .join("");
    return (
      '<aside class="pilot-receipt">' +
      "<strong>" +
      escapeHtml(receipt.summary || "Completed") +
      "</strong>" +
      "<ul>" +
      lines.map((line) => "<li>" + escapeHtml(line) + "</li>").join("") +
      "</ul>" +
      (links ? "<ul>" + links + "</ul>" : "") +
      "</aside>"
    );
  }

  function appendMessageDom(role, content, extras) {
    setEmptyVisible(false);
    const wrap = document.createElement("div");
    wrap.className = "pilot-msg pilot-msg--" + (role === "user" ? "user" : "assistant");
    if (role === "assistant") {
      wrap.innerHTML = "<p>" + formatAssistantHtml(content) + "</p>";
      if (extras && extras.confirm) wrap.innerHTML += renderConfirm(extras.confirm);
      if (extras && extras.receipt) wrap.innerHTML += renderReceipt(extras.receipt);
    } else {
      wrap.textContent = content || "";
    }
    threadEl.appendChild(wrap);
    threadEl.scrollTop = threadEl.scrollHeight;
  }

  function clearThread() {
    threadEl.querySelectorAll(".pilot-msg").forEach((n) => n.remove());
    setEmptyVisible(true);
  }

  function refreshSessionList(currentId) {
    return api("/sessions").then((res) => {
      if (!res.ok || !sessionListEl) return;
      sessionListEl.innerHTML = "";
      (res.json || []).forEach((s) => {
        const li = document.createElement("li");
        li.className = "pilot-history__item";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "pilot-history__btn";
        btn.textContent = s.title || "Conversation";
        btn.dataset.sessionId = s.id;
        if (s.id === currentId) btn.setAttribute("aria-current", "true");
        btn.addEventListener("click", () => {
          loadSession(s.id);
          closeHistory();
        });
        li.appendChild(btn);
        sessionListEl.appendChild(li);
      });
    });
  }

  function loadSession(id) {
    return api("/sessions/" + encodeURIComponent(id)).then((res) => {
      if (!res.ok) return;
      sessionId = id;
      clearThread();
      const messages = res.json.messages || [];
      messages.forEach((m) => {
        if (m.role === "user" || m.role === "assistant") {
          appendMessageDom(m.role, m.content, m.receipt ? { receipt: m.receipt } : null);
        }
      });
      if (!messages.length) setEmptyVisible(true);
      refreshSessionList(id);
    });
  }

  function ensureSession() {
    if (sessionId) return Promise.resolve(sessionId);
    return api("/sessions", { method: "POST", body: {} }).then((res) => {
      if (!res.ok || !res.json.session_id) throw new Error("session");
      sessionId = res.json.session_id;
      refreshSessionList(sessionId);
      return sessionId;
    });
  }

  function uploadFiles(sid) {
    if (!pendingFiles.length) return Promise.resolve([]);
    const form = new FormData();
    pendingFiles.forEach((f) => form.append("file", f));
    return fetch("/pilot/sessions/" + encodeURIComponent(sid) + "/attachments", {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRF-Token": csrf },
      body: form,
    })
      .then((r) => r.json())
      .then((j) => {
        if (Array.isArray(j)) return j.map((x) => x.id);
        return j.id ? [j.id] : [];
      });
  }

  function renderChips() {
    if (!chipsEl) return;
    chipsEl.innerHTML = "";
    if (!pendingFiles.length) {
      chipsEl.hidden = true;
      return;
    }
    chipsEl.hidden = false;
    pendingFiles.forEach((f) => {
      const span = document.createElement("span");
      span.className = "pilot-chip";
      span.textContent = f.name;
      chipsEl.appendChild(span);
    });
  }

  function sendMessage() {
    if (sending) return;
    const text = (inputEl.value || "").trim();
    if (!text && !pendingFiles.length) return;
    sending = true;
    sendEl.disabled = true;
    ensureSession()
      .then((sid) => uploadFiles(sid).then((ids) => ({ sid, ids })))
      .then(({ sid, ids }) =>
        api("/sessions/" + encodeURIComponent(sid) + "/messages", {
          method: "POST",
          body: { text: text, attachment_ids: ids },
        }).then((res) => ({ res, sid }))
      )
      .then(({ res, sid }) => {
        if (!res.ok || !res.json.ok) return;
        const body = res.json;
        appendMessageDom("user", text || "(attachment)");
        appendMessageDom("assistant", body.reply_text || "", {
          confirm: body.confirmation,
          receipt: (body.receipts || []).find((r) => r.status === "verified"),
        });
        inputEl.value = "";
        pendingFiles = [];
        pendingAttachmentIds = [];
        if (fileEl) fileEl.value = "";
        renderChips();
        refreshSessionList(sid);
      })
      .finally(() => {
        sending = false;
        sendEl.disabled = false;
        inputEl.focus();
      });
  }

  function onConfirm(approved, toolCallId) {
    if (!sessionId) return;
    api("/sessions/" + encodeURIComponent(sessionId) + "/confirmations/" + encodeURIComponent(toolCallId), {
      method: "POST",
      body: { approved: approved },
    })
      .then((res) => {
        if (!res.ok) return;
        root.querySelectorAll("[data-pilot-confirm]").forEach((el) => el.remove());
        const receipt = res.json;
        return api("/sessions/" + encodeURIComponent(sessionId) + "/resume", { method: "POST", body: {} }).then(() => receipt);
      })
      .then((receipt) => {
        if (!receipt) return;
        if (receipt.status === "declined" || !approved) {
          appendMessageDom("assistant", "Understood — I have not changed anything.");
          return;
        }
        if (receipt.status === "verified") {
          appendMessageDom("assistant", "Done. I verified the records below.", { receipt: receipt });
        } else {
          appendMessageDom("assistant", receipt.summary || "Completed.");
        }
      });
  }

  function openHistory() {
    if (historyAside) historyAside.hidden = false;
  }

  function closeHistory() {
    if (historyAside && window.matchMedia("(max-width: 900px)").matches) {
      historyAside.hidden = true;
    }
  }

  sendEl.addEventListener("click", sendMessage);
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  if (fileEl) {
    fileEl.addEventListener("change", () => {
      pendingFiles = Array.from(fileEl.files || []);
      renderChips();
    });
  }

  root.querySelector("[data-pilot-new-chat]")?.addEventListener("click", () => {
    sessionId = null;
    clearThread();
    pendingFiles = [];
    renderChips();
    api("/sessions", { method: "POST", body: {} }).then((res) => {
      if (res.ok && res.json.session_id) {
        sessionId = res.json.session_id;
        refreshSessionList(sessionId);
      }
    });
    inputEl.focus();
  });

  root.querySelector("[data-pilot-history-open]")?.addEventListener("click", openHistory);
  root.querySelector("[data-pilot-history-close]")?.addEventListener("click", closeHistory);

  threadEl.addEventListener("click", (e) => {
    const t = e.target;
    if (!(t instanceof HTMLElement)) return;
    const approve = t.closest("[data-pilot-approve]");
    const cancel = t.closest("[data-pilot-cancel]");
    if (approve) onConfirm(true, approve.getAttribute("data-pilot-approve"));
    if (cancel) onConfirm(false, cancel.getAttribute("data-pilot-cancel"));
  });

  if (window.matchMedia("(min-width: 901px)").matches && historyAside) {
    historyAside.hidden = false;
  }

  refreshSessionList(null);
  inputEl.focus();
})();