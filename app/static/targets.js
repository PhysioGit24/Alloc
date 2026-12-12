// Keeps "Targets add up to" current while the target boxes are edited.
(function () {
  const form = document.querySelector('form[data-targets]');
  if (!form) return;
  const sum = form.querySelector('[data-target-sum]');
  const hint = form.querySelector('[data-target-hint]');
  if (!sum) return;
  function update() {
    let total = 0;
    form.querySelectorAll('[data-target]').forEach((el) => { total += parseFloat(el.value) || 0; });
    const ok = Math.abs(total - 100) < 0.05;
    sum.textContent = Math.round(total * 10) / 10 + '%';
    sum.classList.toggle('warn', !ok);
    hint.hidden = ok;
  }
  form.addEventListener('input', update);
})();
