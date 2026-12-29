// Leave entries in the current tab. Reconnecting must never replay a submission.
(function () {
  const warning = document.createElement("div");
  warning.setAttribute("role", "alert");
  warning.setAttribute("data-connection-warning", "");
  warning.hidden = true;
  warning.textContent = "You’re offline. Keep this page open. Check your connection and review your entries before submitting.";
  warning.style.cssText = "position:fixed;top:0;left:0;right:0;z-index:10000;padding:12px 16px;background:#1f3a5f;color:white;border-bottom:3px solid #c79a2b;text-align:center;line-height:1.4";
  function update() {
    if (navigator.onLine !== false) {
      warning.remove();
    } else if (!warning.isConnected) {
      warning.hidden = false;
      document.body.prepend(warning);
    }
  }
  window.addEventListener("offline", update);
  window.addEventListener("online", update);
  window.addEventListener("pageshow", update);
  document.addEventListener("submit", function (event) {
    if (navigator.onLine !== false || event.target.method.toLowerCase() !== "post") return;
    event.preventDefault();
    event.stopImmediatePropagation();
    update();
  }, true);
  update();
})();
