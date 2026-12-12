// The split step of first-time setup: − and + buttons, and the total and example bad
// year as you type. Without this script the server checks the total on Continue.
(function () {
  const form = document.querySelector('form[data-split]');
  if (!form) return;
  const parts = Array.from(form.querySelectorAll('[data-part]'));
  const total = form.querySelector('[data-split-total]');
  const badYear = form.querySelector('[data-bad-year]');
  const badYearPct = form.querySelector('[data-bad-year-pct]');
  const value = (input) => parseInt(input.value, 10) || 0;

  function update() {
    const sum = parts.reduce((t, p) => t + value(p), 0);
    total.textContent = sum === 0 ? '' : sum === 100 ? 'Adds up to 100%'
      : sum < 100 ? sum + '% so far, ' + (100 - sum) + '% left to place' : sum + '%, which is ' + (sum - 100) + '% too much';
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
