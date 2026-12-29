(() => {
  const dialog = document.querySelector('[data-proposal-reminder]');
  const trigger = document.querySelector('[data-open-reminder]');
  if (!dialog || !trigger) return;
  trigger.addEventListener('click', () => dialog.showModal());
  dialog.querySelector('[data-close-reminder]').addEventListener('click', () => dialog.close());
  const form = dialog.querySelector('form');
  const send = form.querySelector('[type=submit]');
  form.addEventListener('submit', event => {
    if (send.disabled) event.preventDefault();
    send.disabled = true;
  });
  window.addEventListener('pageshow', () => { send.disabled = false; });
})();
