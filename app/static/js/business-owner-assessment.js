(function () {
  const STEPS = ["today", "business", "market", "costs", "results"];
  const form = document.getElementById("boa-form");
  const resultsRoot = document.getElementById("boa-results");
  const errorRoot = document.getElementById("boa-error");
  const csrf = document.querySelector('meta[name="csrf-token"]');
  const profiles = JSON.parse(document.getElementById("boa-profiles").textContent || "{}");
  let stepIndex = 0;
  let generation = 0;
  const pdfButton = document.getElementById("boa-download-pdf");
  const retry = document.getElementById("boa-retry");

  function showFailure(action, message) {
    document.getElementById("boa-message").textContent = message;
    retry.onclick = action;
    errorRoot.hidden = false;
    retry.focus();
    errorRoot.scrollIntoView({block: "center"});
  }

  function clearHint(field) {
    if (!field.hasAttribute("aria-invalid")) return;
    field.removeAttribute("aria-invalid");
    field.removeAttribute("aria-describedby");
    document.getElementById(field.name + "-hint").remove();
  }

  function validateUntil(index) {
    for (const field of form.querySelectorAll('input[type="number"]')) {
      const panel = field.closest("[data-step]");
      const at = STEPS.indexOf(panel.dataset.step);
      if (at >= index || field.disabled) continue;
      const whole = field.name === "helper_count";
      const format = whole ? /^[0-9]{1,12}$/ : /^(?:[0-9]{1,12}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})$/;
      if (field.validity.valid && (!field.value || format.test(field.value))) continue;
      showStep(at, true);
      const details = field.closest("details");
      if (details) details.open = true;
      clearHint(field);
      const hint = document.createElement("span");
      hint.id = field.name + "-hint";
      hint.className = "boa-input-error";
      hint.textContent = whole ? "Enter a whole number of helpers, starting at 0."
        : field.max === "100" ? "Enter a percentage from 0 to 100 with up to two decimal places."
        : "Enter zero or more with up to two decimal places, like 40.50.";
      field.after(hint);
      field.setAttribute("aria-invalid", "true");
      field.setAttribute("aria-describedby", hint.id);
      field.focus();
      field.scrollIntoView({block: "center"});
      return false;
    }
    return true;
  }

  form.addEventListener("input", function (event) { clearHint(event.target); });

  function showStep(index, correcting) {
    if (!correcting && index > stepIndex && !validateUntil(index)) return;
    generation++;
    stepIndex = Math.max(0, Math.min(STEPS.length - 1, index));
    const current = STEPS[stepIndex];
    document.querySelectorAll("[data-step]").forEach(function (panel) {
      panel.hidden = panel.getAttribute("data-step") !== current;
    });
    document.querySelectorAll("[data-step-target]").forEach(function (button) {
      const name = button.getAttribute("data-step-target");
      const at = STEPS.indexOf(name);
      button.setAttribute("aria-current", name === current ? "step" : "false");
      button.classList.toggle("is-active", name === current);
      button.classList.toggle("is-complete", at < stepIndex);
    });
    if (document.activeElement !== document.body) {
      document.querySelector(".boa-steps").scrollIntoView({block: "start"});
    }
    if (current === "results") {
      calculate();
    }
  }

  function collectInputs() {
    const data = {};
    new FormData(form).forEach(function (value, key) {
      data[key] = value;
    });
    return data;
  }

  function money(value) {
    if (value === null || value === undefined || value === "") {
      return "—";
    }
    const number = Number(value);
    if (!Number.isFinite(number)) {
      return "—";
    }
    return (
      "$" +
      number.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    );
  }

  function hours(value) {
    if (value === null || value === undefined || value === "") {
      return "—";
    }
    const number = Number(value);
    if (!Number.isFinite(number)) {
      return "—";
    }
    return number.toLocaleString(undefined, { maximumFractionDigits: 2 }) + " hours";
  }

  function percent(value) {
    if (value === null || value === undefined || value === "") {
      return "—";
    }
    const number = Number(value);
    if (!Number.isFinite(number)) {
      return "—";
    }
    return number.toLocaleString(undefined, { maximumFractionDigits: 2 }) + "%";
  }

  function row(label, value) {
    return (
      '<div class="boa-row"><span>' +
      label +
      "</span><strong>" +
      value +
      "</strong></div>"
    );
  }

  function stressCard(item) {
    if (!item) {
      return "";
    }
    return (
      '<article class="boa-card"><h4>' +
      item.label +
      "</h4>" +
      row("Entrepreneurship economic value", money(item.entrepreneurship_economic_value)) +
      row("Difference vs employment", money(item.difference)) +
      row("Cash available to owner", money(item.cash_available_to_owner)) +
      "</article>"
    );
  }

  function render(result) {
    const employment = result.employment || {};
    const business = result.business || {};
    const comparison = result.comparison || {};
    const workload = result.workload || {};
    const startup = result.startup || {};
    const truth = result.what_has_to_be_true || {};
    const stress = result.stress || {};
    resultsRoot.innerHTML =
      '<div class="boa-hero">' +
      '<div class="boa-metric"><p>Employment economic value</p><strong>' +
      money(comparison.employment_economic_value) +
      "</strong></div>" +
      '<div class="boa-metric"><p>Entrepreneurship economic value</p><strong>' +
      money(comparison.entrepreneurship_economic_value) +
      "</strong></div>" +
      '<div class="boa-metric"><p>Difference</p><strong>' +
      money(comparison.difference) +
      "</strong></div>" +
      "</div>" +
      '<section class="boa-section"><h3>Cash and hours</h3><div class="boa-rows">' +
      row("Cash required to make the transition", money(startup.cash_required_to_make_transition)) +
      row(
        "Cash available to owner before personal income tax",
        money(business.cash_available_to_owner)
      ) +
      row("Owner productive / billable hours per week", hours(workload.owner_productive_hours_per_week)) +
      row("Owner admin / non-billable hours per week", hours(workload.owner_admin_hours_per_week)) +
      row("Total owner hours per week", hours(workload.owner_total_hours_per_week)) +
      row("Effective owner hourly return", money(business.effective_owner_hourly_return)) +
      row("Employment effective hourly value", money(employment.effective_hourly_value)) +
      "</div></section>" +
      '<section class="boa-section"><h3>What has to be true?</h3><p class="boa-help">Conditions under which entrepreneurship reaches the employment economic baseline. These are requirements, not a judgement.</p><div class="boa-rows">' +
      row("Required realized selling rate", money(truth.required_realized_selling_rate)) +
      row("Break-even selling rate at current productive hours", money(truth.break_even_selling_rate)) +
      row("Required productive / billable hours per week", hours(truth.required_productive_hours_per_week)) +
      row("Required owner productive hours per week", hours(truth.required_owner_productive_hours_per_week)) +
      row("Required utilization / productivity", percent(truth.required_utilization_percent)) +
      row(
        "Required total owner hours per week (productive + admin)",
        hours(truth.required_total_owner_hours_per_week)
      ) +
      "</div></section>" +
      '<section class="boa-section"><h3>If things do not go exactly as planned</h3><p class="boa-help">Three independent 10% cases from the same base inputs. The base case is not changed.</p><div class="boa-stress">' +
      stressCard(stress.base) +
      stressCard(stress.fewer_productive_hours) +
      stressCard(stress.lower_realized_rate) +
      stressCard(stress.higher_operating_costs) +
      "</div></section>" +
      (business.helper_used
        ? '<section class="boa-section"><h3>Helper / employee economics</h3><div class="boa-rows">' +
          row("Helper contribution hours per week", hours(business.helper_contribution_hours_per_week)) +
          row("Helper labour (annual)", money(business.helper_labour_annual)) +
          row("Payroll burden (annual)", money(business.helper_payroll_burden_annual)) +
          row("Helper cash cost (annual)", money(business.helper_cash_cost_annual)) +
          "</div></section>"
        : "");
  }

  function calculate() {
    const ticket = ++generation;
    pdfButton.disabled = true;
    resultsRoot.textContent = "Calculating…";
    errorRoot.hidden = true;
    fetch("/decision-tools/employment-vs-entrepreneurship/calculate", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrf ? csrf.getAttribute("content") : "",
      },
      body: JSON.stringify(collectInputs()),
    })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("Calculation was not available.");
        }
        return response.json();
      })
      .then(function (result) {
        if (ticket !== generation) return;
        if (!result || !result.comparison) throw new Error("Missing comparison");
        render(result);
        pdfButton.disabled = false;
      })
      .catch(function () {
        if (ticket !== generation) return;
        resultsRoot.replaceChildren();
        showFailure(calculate, "We couldn’t update the comparison. Your entries are still here. Check your connection and try again.");
      });
  }

  function downloadPdf() {
    if (pdfButton.disabled) return;
    const ticket = ++generation;
    pdfButton.disabled = true;
    errorRoot.hidden = true;
    const inputs = collectInputs();
    fetch("/decision-tools/employment-vs-entrepreneurship/results.pdf", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrf ? csrf.getAttribute("content") : "",
      },
      body: JSON.stringify(inputs),
    })
      .then(function (response) {
        if (!response.ok || !(response.headers.get("Content-Type") || "").startsWith("application/pdf")) {
          throw new Error("PDF was not available.");
        }
        const disposition = response.headers.get("Content-Disposition") || "";
        return response.blob().then(function (blob) {
          return { blob: blob, disposition: disposition };
        });
      })
      .then(function (payload) {
        if (ticket !== generation) return;
        const url = window.URL.createObjectURL(payload.blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = filenameFromDisposition(payload.disposition);
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.URL.revokeObjectURL(url);
      })
      .catch(function () {
        if (ticket !== generation) return;
        showFailure(downloadPdf, "We couldn’t download your PDF. Your results are still here. Try again or return to your figures.");
      })
      .finally(function () {
        if (ticket === generation) pdfButton.disabled = false;
      });
  }

  function filenameFromDisposition(header) {
    const match = /filename="([^"]+)"/i.exec(header || "");
    if (match && match[1]) {
      return match[1];
    }
    return "CalibraytAI_Employment_vs_Entrepreneurship.pdf";
  }

  function startOver() {
    form.reset();
    form.querySelectorAll("[aria-invalid]").forEach(clearHint);
    syncPayMode();
    resultsRoot.innerHTML = "";
    errorRoot.hidden = true;
    showStep(0);
  }

  function applyProfile() {
    const select = document.getElementById("trade_profile");
    const profile = profiles[select.value] || {};
    if (profile.realized_hourly_rate) {
      document.getElementById("realized_hourly_rate").value = profile.realized_hourly_rate;
    }
    if (profile.utilization_percent) {
      document.getElementById("utilization_percent").value = profile.utilization_percent;
    }
  }

  function syncPayMode() {
    const hourly = document.getElementById("employment_pay_mode").value === "hourly";
    form.elements.employment_hourly_wage.disabled = !hourly;
    form.elements.employment_annual_wages.disabled = hourly;
    document.getElementById("field-hourly-wage").hidden = !hourly;
    document.getElementById("field-annual-wages").hidden = hourly;
  }

  document.querySelectorAll("[data-next]").forEach(function (button) {
    button.addEventListener("click", function () {
      showStep(stepIndex + 1);
    });
  });
  document.querySelectorAll("[data-back]").forEach(function (button) {
    button.addEventListener("click", function () {
      showStep(stepIndex - 1);
    });
  });
  document.querySelectorAll("[data-step-target]").forEach(function (button) {
    button.addEventListener("click", function () {
      showStep(STEPS.indexOf(button.getAttribute("data-step-target")));
    });
  });
  document.getElementById("trade_profile").addEventListener("change", applyProfile);
  document.getElementById("employment_pay_mode").addEventListener("change", syncPayMode);
  document.getElementById("boa-recalculate").addEventListener("click", calculate);
  document.getElementById("boa-download-pdf").addEventListener("click", downloadPdf);
  document.getElementById("boa-start-over").addEventListener("click", startOver);
  syncPayMode();
  showStep(0);
})();
