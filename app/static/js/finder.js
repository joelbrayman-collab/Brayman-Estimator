/* Finder-style column browser for documents (Joel, 9 Dec 2026). Reads the tree embedded in the page; folders marked
   "lazy" load their children from the server when opened. No external libraries. */
(function () {
  const root = document.querySelector("[data-finder]");
  if (!root) return;
  const tree = JSON.parse(document.getElementById("finder-data").textContent);
  const cols = root.querySelector("[data-finder-columns]");
  const path = [];
  const fmt = (n) => (n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  function loadChildren(node) {
    if (node.children || !node.lazy) return Promise.resolve(node.children || []);
    return fetch(node.lazy, { credentials: "same-origin" }).then((r) => r.json()).then((c) => { node.children = c; return c; });
  }
  function render() {
    cols.innerHTML = "";
    let node = tree;
    cols.appendChild(column(tree.children, 0, path[0]));
    for (let i = 0; i < path.length; i++) {
      node = path[i];
      if (node.kind === "file") { cols.appendChild(preview(node)); break; }
      if (node.children) cols.appendChild(column(node.children, i + 1, path[i + 1], node));
    }
    cols.scrollLeft = cols.scrollWidth;
    const crumb = document.querySelector("[data-documents-finder-page] [data-finder-crumb]");
    if (crumb) crumb.textContent = [tree.name].concat(path.map((n) => n.name)).join("  ›  ");
  }
  function column(items, depth, selected, parent) {
    const c = el("div", "finder-col");
    if (!items.length) c.appendChild(el("p", "finder-empty", "Nothing here yet."));
    items.forEach((n) => {
      const row = el("button", "finder-row" + (n === selected ? " selected" : ""));
      row.type = "button";
      const icon = el("i", "bi " + (n.kind === "folder" ? "bi-folder-fill finder-folder" : "bi-file-earmark-text finder-file"));
      row.appendChild(icon);
      row.appendChild(el("span", "finder-name", n.name));
      if (n.kind === "folder") {
        if (n.children && n.children.length) row.appendChild(el("span", "finder-count", String(n.children.length)));
        row.appendChild(el("i", "bi bi-chevron-right finder-chev"));
      }
      row.addEventListener("click", () => {
        path.length = depth; path.push(n);
        loadChildren(n).then(render);
      });
      c.appendChild(row);
    });
    return c;
  }
  function preview(n) {
    const c = el("div", "finder-col finder-preview");
    c.appendChild(el("h3", "", n.title));
    c.appendChild(el("p", "muted-copy", n.name));
    [["Type", n.type], ["Added", n.added], ["Size", n.size ? fmt(n.size) : ""], ["Version", n.version || ""]].forEach((p) => {
      if (p[1]) { const l = el("p", "finder-meta"); l.appendChild(el("strong", "", p[0] + " ")); l.appendChild(document.createTextNode(p[1])); c.appendChild(l); }
    });
    const a = el("a", "button-primary", "Open"); a.href = n.open;
    const d = el("a", "button-secondary", "Download"); d.href = n.download;
    const b = el("p", "finder-actions"); b.appendChild(a); b.appendChild(d); c.appendChild(b);
    return c;
  }
  render();
})();
