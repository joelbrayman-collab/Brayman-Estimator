// Native selects truncate long cost names. Show the full choice before confirmation.
document.querySelectorAll(".quantity-review select[name=target]").forEach((select) => {
  const output = select.form.querySelector("[data-selected-cost]");
  const update = () => {
    const choice = select.selectedOptions[0];
    output.textContent = choice?.value ? choice.textContent : "";
  };
  select.addEventListener("change", update);
  window.addEventListener("pageshow", update);
  update();
});
