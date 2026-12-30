// Filter only the links already rendered for this person.
document.querySelectorAll("[data-hub-filter]").forEach((label) => {
  const choice = label.querySelector("select");
  const sections = label.closest("[data-link-hub]").querySelectorAll("[data-link-hub-section]");
  function update() {
    sections.forEach((section) => {
      section.hidden = !!choice.value && section.dataset.linkHubSection !== choice.value;
    });
  }
  choice.addEventListener("change", update);
  window.addEventListener("pageshow", update);
  update();
  label.hidden = false;
});
