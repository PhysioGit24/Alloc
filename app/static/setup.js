// The split step of first-time setup: − and + buttons, and the total and example bad
// year as you type. Without this script the server checks the total on Continue.
(function () {
  // A Hebrew page carries its words as JSON (base.html); anything missing stays English.
  const words = JSON.parse((document.getElementById('words') || {}).textContent || '{}');
  const t = (text, values) => (words[text] || text).replace(/\{(\w+)\}/g, (m, k) => (values && k in values ? values[k] : m));
  const form = document.querySelector('form[data-split]');
  if (!form) return;
  const parts = Array.from(form.querySelectorAll('[data-part]'));
  const total = form.querySelector('[data-split-total]');
  const badYear = form.querySelector('[data-bad-year]');
  const badYearPct = form.querySelector('[data-bad-year-pct]');
  const value = (input) => parseInt(input.value, 10) || 0;

  function update() {
    const sum = parts.reduce((t, p) => t + value(p), 0);
    total.textContent = sum === 0 ? '' : sum === 100 ? t('Adds up to 100%')
      : sum < 100 ? t('{sum}% so far, {left}% left to place', { sum: sum, left: 100 - sum }) : t('{sum}%, which is {over}% too much', { sum: sum, over: sum - 100 });
    total.classList.toggle('off', sum !== 100);
    badYear.hidden = sum !== 100;
    badYearPct.textContent = Math.round(parts.reduce((t, p) => t + value(p) * Number(p.dataset.fall), 0) / 100);
  }

  form.querySelectorAll('.step-btn').forEach((button) => {
    button.hidden = false;
    button.addEventListener('click', () => {
      const input = document.getElementById(button.dataset.for);
      input.value = Math.max(0, Math.min(100, value(input) + Number(button.dataset.by)));
      update();
    });
  });
  parts.forEach((p) => p.addEventListener('input', update));
  update();
})();
