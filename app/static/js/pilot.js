(() => {
  const root = document.querySelector('#pilot');
  const get = selector => root.querySelector(selector);
  const thread = get('#thread'), history = get('#conversations'), input = get('textarea');
  const status = get('[role=status]');
  let session = null, busy = false;
  function showHistory(open) {
    history.hidden = !open;
    get('#past').setAttribute('aria-expanded', String(open));
  }
  function reset() {
    session = null;
    showHistory(false);
    thread.replaceChildren(get('#welcome').content.cloneNode(true));
    input.value = status.textContent = '';
    input.focus();
  }
  function bubble(role, text, links = []) {
    const item = document.createElement('article');
    const name = document.createElement('strong');
    name.textContent = role === 'user' ? 'You' : 'PILOT';
    item.className = role;
    item.append(name, document.createTextNode(text));
    for (const link of links) {
      if (!link.url.startsWith('/') || new URL(link.url, location.href).origin !== location.origin) continue;
      const a = document.createElement('a');
      a.href = link.url;
      a.textContent = link.label;
      item.append(a);
    }
    thread.append(item);
    thread.scrollTop = thread.scrollHeight;
  }
  async function load(path, done, body) {
    if (busy) return;
    busy = true;
    input.readOnly = true;
    status.textContent = 'Looking up…';
    try {
      const options = body ? {method: 'POST', headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': document.querySelector('meta[name=csrf-token]').content
      }, body: JSON.stringify(body)} : {};
      const response = await fetch(root.dataset.base + path, {...options, redirect: 'error'});
      const result = await response.json();
      if (response.ok) {
        status.textContent = '';
        done(result);
      } else status.textContent = result.error || 'Unable to open this chat.';
    } catch {
      status.textContent = body
        ? 'Check your connection. Your question is still here. If it’s missing from History, select Ask again.'
        : 'Check your connection and sign-in, then reopen History.';
    } finally {
      busy = input.readOnly = false;
    }
  }
  get('#fresh').onclick = () => { if (!busy) reset(); };
  get('#past').onclick = () => {
    if (!history.hidden) return showHistory(false);
    load('sessions', rows => {
      history.textContent = rows.length ? '' : 'No previous chats.';
      for (const row of rows) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = row.title;
        button.onclick = () => load('sessions/' + row.id, messages => {
          session = row.id;
          thread.replaceChildren();
          for (const m of messages) bubble(m.role, m.text);
          showHistory(false);
          input.focus();
        });
        history.append(button);
      }
      showHistory(true);
    });
  };
  thread.onclick = event => {
    if (!busy && event.target.matches('#examples button')) {
      input.value = event.target.textContent;
      get('form').requestSubmit();
    }
  };
  input.onkeydown = event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      get('form').requestSubmit();
    }
  };
  get('form').onsubmit = event => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || busy) return;
    load('messages', result => {
      showHistory(false);
      if (!session) thread.replaceChildren();
      session = result.session;
      bubble('user', question);
      bubble('assistant', result.text, result.links);
      input.value = '';
      input.focus();
    }, {session, question});
  };
  for (const control of [input, get('button[type=submit]'), get('#fresh'), get('#past')]) {
    control.disabled = false;
  }
  reset();
})();
