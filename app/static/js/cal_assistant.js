/* Cal Assistant, Phase 1 — Find It.
 * Opens only when the header icon is clicked. Sends a GET query and shows links.
 * Never submits a change: results are ordinary links to records the user can open. */
(function () {
    "use strict";

    var launch = document.getElementById("cal-launch");
    var panel = document.getElementById("cal-panel");
    if (!panel) {
        return;
    }
    var headerInput = document.getElementById("header-ds-search-q");
    var returning = false;
    if (!launch && !headerInput) {
        return;
    }
    var form = document.getElementById("cal-form");
    var input = document.getElementById("cal-query");
    var results = document.getElementById("cal-results");
    var closeBtn = document.getElementById("cal-close");
    var findUrl = panel.getAttribute("data-cal-find-url");
    var pending = null;

    function open() {
        panel.hidden = false;
        if (launch) {
            launch.setAttribute("aria-expanded", "true");
        }
        window.setTimeout(function () {
            if (input) { input.focus(); } else if (headerInput) { headerInput.focus(); }
            try { panel.scrollIntoView({ block: "nearest" }); } catch (e) { /* ignore */ }
        }, 0);
    }

    function close(returnFocus) {
        if (panel.hidden) {
            return;
        }
        panel.hidden = true;
        if (launch) {
            launch.setAttribute("aria-expanded", "false");
        }
        if (returnFocus) {
            if (input && document.activeElement === input) {
                input.blur();
            }
            if (launch && launch.offsetParent !== null) {
                launch.focus();
            } else if (headerInput) {
                // Giving the focus back to the header search must not open Cal again: it opens on focus.
                returning = true;
                headerInput.focus();
                returning = false;
            }
        }
    }

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) {
            node.className = className;
        }
        if (text) {
            node.textContent = text;
        }
        return node;
    }

    function render(data) {
        results.textContent = "";
        if (data.message) {
            var msg = el("p", "cal-message" + (data.status === "none" ? " is-none" : ""), data.message);
            results.appendChild(msg);
        }
        if (data.hint) {
            results.appendChild(el("p", "cal-message is-none", data.hint));
        }
        (data.groups || []).forEach(function (group) {
            var section = el("section", "cal-group");
            section.appendChild(el("h3", "cal-group-title", group.title));
            var list = el("ul");
            group.items.forEach(function (item) {
                var li = el("li");
                var a = el("a", "cal-result");
                a.href = item.url;
                a.setAttribute("data-cal-kind", item.kind || "");
                a.appendChild(el("span", "cal-result-title", item.title));
                if (item.detail) {
                    a.appendChild(el("span", "cal-result-detail", item.detail));
                }
                li.appendChild(a);
                list.appendChild(li);
            });
            section.appendChild(list);
            results.appendChild(section);
        });
    }

    function search(query) {
        if (pending) {
            pending.abort();
        }
        pending = window.AbortController ? new AbortController() : null;
        results.textContent = "";
        results.appendChild(el("p", "cal-message is-none", panel.getAttribute("data-cal-searching")));
        fetch(findUrl + "?q=" + encodeURIComponent(query) + "&here=" + encodeURIComponent(window.location.pathname + window.location.search), {
            method: "GET",
            credentials: "same-origin",
            headers: { "Accept": "application/json" },
            signal: pending ? pending.signal : undefined
        }).then(function (response) {
            var type = response.headers.get("Content-Type") || "";
            if (response.status === 401 || (response.redirected && new URL(response.url).pathname === panel.dataset.calLogin)) {
                throw new Error("signed-out");
            }
            if (!response.ok || type.indexOf("application/json") === -1) {
                throw new Error("error");
            }
            return response.json();
        }).then(render).catch(function (err) {
            if (err && err.name === "AbortError") {
                return;
            }
            results.textContent = "";
            var key = err && err.message === "signed-out" ? "data-cal-signed-out" : "data-cal-error";
            results.appendChild(el("p", "cal-message is-none", panel.getAttribute(key)));
            if (key === "data-cal-signed-out") {
                var login = el("a", "cal-result", "Sign in again");
                login.href = panel.dataset.calLogin;
                results.appendChild(login);
            }
        });
    }

    if (launch) {
        launch.addEventListener("click", function () {
            if (panel.hidden) {
                open();
            } else {
                close(true);
            }
        });
    }
    if (headerInput && input) {
        headerInput.addEventListener("focus", function () { if (!returning) { open(); } });
        // Closing restores focus, so the next click or keystroke may have no focus event.
        headerInput.addEventListener("click", function () { if (panel.hidden) { open(); } });
        headerInput.addEventListener("input", function () {
            input.value = headerInput.value;
            if (panel.hidden && headerInput.value) { open(); }
        });
        var headerForm = document.getElementById("header-ds-search-form");
        if (headerForm) {
            headerForm.addEventListener("submit", function (event) {
                event.preventDefault();
                input.value = headerInput.value;
                var query = (headerInput.value || "").trim();
                if (query) {
                    if (panel.hidden) { open(); }
                    search(query);
                }
            });
        }
    }
    closeBtn.addEventListener("click", function () { close(true); });
    form.addEventListener("submit", function (event) {
        event.preventDefault();
        var query = (input.value || "").trim();
        if (query) {
            search(query);
        }
    });
    panel.addEventListener("click", function (event) {
        var example = event.target.closest("[data-cal-example]");
        if (example) {
            input.value = example.getAttribute("data-cal-example");
            search(input.value);
        }
    });
    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !panel.hidden) {
            close(true);
        }
    });
    document.addEventListener("click", function (event) {
        if (panel.hidden) {
            return;
        }
        if (panel.contains(event.target) || (launch && launch.contains(event.target))
            || (headerInput && headerInput.contains(event.target))) {
            return;
        }
        // The tap that dismisses the panel only dismisses it (like the scrim of a pop-up): it does not also follow
        // whatever link lay underneath, so a phone user is not taken to another page by accident.
        event.preventDefault();
        event.stopPropagation();
        close(false);
    }, true);
}());
