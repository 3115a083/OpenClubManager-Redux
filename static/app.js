'use strict';
const passwordLogin = document.getElementById('password-login');
if (passwordLogin) {
  const password = passwordLogin.elements.password;
  if (password.autofocus && (document.activeElement === document.body || document.activeElement === password)) {
    password.focus();
    const end = password.value.length;
    password.setSelectionRange(end, end);
  }
  passwordLogin.addEventListener('focusin', ({ target }) => {
    if (target.name === 'email' || target.name === 'password') {
      passwordLogin.elements.focus_field.value = target.name;
    }
  });
}
document.querySelectorAll('.language-switch select[name="language"]').forEach(select => {
  select.addEventListener('change', () => select.form.requestSubmit());
});
const menu = document.getElementById('menu-button');
const closeMenu = document.getElementById('menu-close');
const sidebar = document.getElementById('sidebar');
const backdrop = document.getElementById('menu-backdrop');
const mainShell = document.getElementById('main-shell');
const mobile = window.matchMedia('(max-width: 760px)');
function setMenu(open, restoreFocus = true) {
  if (!menu) return;
  open = open && mobile.matches;
  menu.setAttribute('aria-expanded', String(open));
  sidebar.classList.toggle('is-open', open);
  sidebar.inert = mobile.matches && !open;
  backdrop.hidden = !open;
  mainShell.inert = open;
  document.body.classList.toggle('menu-open', open);
  if (open) closeMenu.focus();
  else if (restoreFocus && mobile.matches) menu.focus();
}
if (menu) {
  setMenu(false, false);
  menu.addEventListener('click', () => setMenu(menu.getAttribute('aria-expanded') !== 'true'));
  closeMenu.addEventListener('click', () => setMenu(false));
  backdrop.addEventListener('click', () => setMenu(false));
  mobile.addEventListener('change', () => setMenu(false, false));
  sidebar.querySelectorAll('a[href]').forEach(link => link.addEventListener('click', () => setMenu(false, false)));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') setMenu(false);
  });
}
document.querySelectorAll('[data-copy]').forEach(button => {
  button.addEventListener('click', async () => {
    const input = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(input.value);
      button.textContent = button.dataset.labelCopied;
    } catch {
      input.focus(); input.select(); button.textContent = button.dataset.labelCopyFallback;
    }
  });
});
const token = document.querySelector('#signup-form input[name="token"]');
if (token && window.location.hash.length > 1) {
  token.value = window.location.hash.slice(1);
  history.replaceState(null, '', window.location.pathname);
}
// Network-only PWA. No club data, responses or credentials enter CacheStorage.
if ('serviceWorker' in navigator && window.isSecureContext) {
  navigator.serviceWorker.register('/sw.js', {scope: '/'}).catch(() => {});
}
document.querySelectorAll('[data-select-contributions]').forEach(button => {
  button.addEventListener('click', () => {
    document.querySelectorAll('input[name="payments"]:not(:disabled)').forEach(input => {
      input.checked = button.dataset.selectContributions === 'all';
    });
  });
});
