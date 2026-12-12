const THEME_KEY = 'fd-theme';

function applyTheme(choice) {
  if (choice === 'light' || choice === 'dark') {
    document.documentElement.setAttribute('data-theme', choice);
  } else {
    document.documentElement.removeAttribute('data-theme');
  }
}

let current = 'auto';
try { current = localStorage.getItem(THEME_KEY) || 'auto'; } catch (e) {}
applyTheme(current);

function setTheme(choice) {
  current = choice;
  try { localStorage.setItem(THEME_KEY, choice); } catch (e) {}
  applyTheme(choice);
  syncButtons();
}

function syncButtons() {
  document.querySelectorAll('.theme-toggle button').forEach((b) => {
    b.setAttribute('aria-pressed', b.dataset.theme === current ? 'true' : 'false');
  });
}

document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.theme-toggle button').forEach((b) => {
    b.addEventListener('click', () => setTheme(b.dataset.theme));
  });
  syncButtons();
});
