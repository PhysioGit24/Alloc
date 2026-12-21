const THEME_KEY = 'fd-theme';
document.documentElement.classList.add('js');

// Dark is the default; "auto" follows the device.
function applyTheme(choice) {
  const light = choice === 'light' || (choice === 'auto' && matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.setAttribute('data-theme', light ? 'light' : 'dark');
}

let current = 'dark';
try { current = localStorage.getItem(THEME_KEY) || 'dark'; } catch (e) {}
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
  // The chosen tab of a row that scrolls sideways starts in view.
  document.querySelector('.chips [aria-current="true"]')?.scrollIntoView({ block: 'nearest', inline: 'center' });
});
