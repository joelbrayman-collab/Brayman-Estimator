// Without JavaScript the full list remains visible before Set role.
(() => {
  const select = document.querySelector('[data-role-preset-select]');
  if (!select) return;
  const descriptions = select.form.querySelectorAll('[data-role-description]');
  function showRole() {
    for (const item of descriptions) {
      item.hidden = Boolean(select.value) && item.dataset.roleDescription !== select.value;
    }
  }
  select.addEventListener('change', showRole);
  window.addEventListener('pageshow', showRole);
  showRole();
})();
