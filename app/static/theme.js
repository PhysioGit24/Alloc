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

// A change in another frame (the phone version's app) reaches this one.
addEventListener('storage', (e) => {
  if (e.key !== THEME_KEY) return;
  current = e.newValue || 'dark';
  applyTheme(current);
  syncButtons();
});

document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.theme-toggle button').forEach((b) => {
    b.addEventListener('click', () => setTheme(b.dataset.theme));
  });
  syncButtons();
  // The chosen tab of a row that scrolls sideways starts in view.
  // No "?.": the update-your-browser page runs this file on old browsers.
  const tab = document.querySelector('.chips [aria-current="true"]');
  if (tab) tab.scrollIntoView({ block: 'nearest', inline: 'center' });
});
