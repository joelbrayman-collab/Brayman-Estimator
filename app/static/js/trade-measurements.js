// Convert only measured values. Counts, pitch, sheet choices and waste have no unit switch.
(() => {
  const root = document.querySelector("[data-trade-calculator]");
  const picker = root.querySelector("[data-unit-switch]");
  const error = root.querySelector("[data-conversion-error]");
  const note = root.querySelector("[data-conversion-note]");
  const previous = new WeakMap();
  const factors = { length: [3048n, 4], area: [9290304n, 8], thickness: [254n, 1] };

  function convert(text, kind, metric) {
    if (!/^\+?(?:(?:[0-9]+|[1-9][0-9]{0,2}(?:,[0-9]{3})+)(?:\.[0-9]*)?|\.[0-9]+)$/.test(text)) return null;
    const [whole, fraction = ""] = text.replace(/[+,]/g, "").split(".");
    const [factor, digits] = factors[kind];
    const value = BigInt(whole + fraction);
    // Exact forward multiplication. Keep twelve extra places for repeating inverse ratios.
    const places = fraction.length + (metric ? digits : 12);
    const n = metric ? value * factor : (value * 10n ** BigInt(12 + digits) + factor / 2n) / factor;
    const raw = String(n).padStart(places + 1, "0");
    return (raw.slice(0, -places) + "." + raw.slice(-places)).replace(/\.?0+$/, "") || "0";
  }

  const form = picker.form;
  for (const hint of form.querySelectorAll("[data-original-for]")) {
    const input = document.getElementById(hint.dataset.originalFor);
    if (input) previous.set(input, {source: "metric", text: hint.value, next: input.value});
  }

  picker.addEventListener("change", () => {
    const source = root.dataset.units;
    const target = picker.value;
    if (source === target) return;
    const changes = [];
    note.hidden = true;
    for (const input of root.querySelectorAll("[data-measure]")) {
      const text = input.value.trim();
      if (!text) continue;
      const prior = previous.get(input);
      const next = prior && prior.source === target && prior.next === text
        ? prior.text : convert(text, input.dataset.measure, target === "metric");
      if (next === null) {
        picker.value = source;
        error.textContent = "Check " + input.labels[0].innerText.trim() + " before switching units. Use a number like 2.5.";
        error.setAttribute("role", "alert");
        error.hidden = false;
        input.focus({preventScroll: true});
        error.scrollIntoView({block: "center"});
        return;
      }
      changes.push({input, text, next, source});
    }
    form.querySelectorAll("[data-original-for]").forEach(hint => hint.remove());
    for (const change of changes) {
      if (source === "metric") {
        const hint = document.createElement("input");
        hint.type = "hidden";
        hint.name = "metric_" + change.input.id;
        hint.dataset.originalFor = change.input.id;
        hint.value = change.text.replace(/[+,]/g, "").replace(/^\./, "0.").replace(/\.$/, "");
        form.append(hint);
      }
      change.input.value = change.next;
      previous.set(change.input, change);
    }
    root.dataset.units = target;
    error.hidden = true;
    error.removeAttribute("role");
    note.hidden = !changes.length;
  });
  for (const option of picker.options) option.disabled = false;
})();
