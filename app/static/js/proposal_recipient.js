// Each proposal action has its own recipient. Keep manual entries when switching back.
document.querySelectorAll('select[name="recipient_contact_id"][data-send-to-contact]').forEach(function (picker) {
  const form = picker.form;
  const manual = form.querySelectorAll('input[name="client_name"], input[name="client_email"]');
  const button = form.querySelector('[data-quick-send-client], [data-quick-send-signature]');
  const original = button && button.textContent;
  function syncRecipient() {
    const selected = Boolean(picker.value);
    manual.forEach(function (input) {
      input.disabled = selected;
      const label = input.closest('label');
      if (label) label.hidden = selected;
    });
    if (button) {
      const action = button.hasAttribute('data-quick-send-client') ? 'Send to Client' : 'Send for signature (CaliSIGN)';
      button.textContent = selected ? action + ' (' + picker.selectedOptions[0].dataset.email + ')' : original;
    }
  }
  picker.addEventListener('change', syncRecipient);
  window.addEventListener('pageshow', syncRecipient);
  syncRecipient();
});
