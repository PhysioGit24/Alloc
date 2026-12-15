// Mirrors app/projection.py's future_value() exactly, so the sliders update the
// numbers live while dragging. The GET form submit (no JS required) recomputes
// the same thing server-side - this is purely a faster preview of that.
function futureValue(balance, monthly, years, rate) {
  const months = years * 12;
  const r = Math.pow(1 + rate, 1 / 12) - 1;
  const grown = balance * Math.pow(1 + r, months);
  const contributions = monthly * (r ? (Math.pow(1 + r, months) - 1) / r : months);
  return Math.round(grown + contributions);
}

function fmtMoney(agorot) {
  return '₪' + Math.round(agorot / 100).toLocaleString();
}

document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('whatif-form');
  if (!form) return;
  const pensionBalance = parseInt(form.dataset.pensionBalance, 10);
  const savingsBalance = parseInt(form.dataset.savingsBalance, 10);
  const factor = parseFloat(form.dataset.factor);

  const planTotal = parseInt(form.dataset.planTotal, 10);
  // A slider snaps to its steps. Until it's moved, count with the exact number behind it.
  const read = (el) => parseFloat(el.dataset.exact ?? el.value);

  function recompute(event) {
    delete event.target.dataset.exact;
    const years = parseInt(form.age.value, 10);
    const monthlySavings = Math.round(read(form.monthly) * 100);
    const monthlyPension = Math.round(read(form.pension_monthly) * 100);
    const rate = read(form.rate) / 100;
    const total = futureValue(pensionBalance, monthlyPension, years, rate)
                 + futureValue(savingsBalance, monthlySavings, years, rate);
    document.getElementById('whatif-total').textContent = fmtMoney(total);
    const difference = total - planTotal;
    document.getElementById('whatif-difference').textContent = '\u2066' + (difference < 0 ? '−' : '+') + fmtMoney(Math.abs(difference)) + '\u2069';
    document.getElementById('whatif-income').textContent = fmtMoney(Math.round(total / factor));
    document.getElementById('age-value').textContent = years;
    document.getElementById('monthly-value').textContent = Math.round(read(form.monthly));
    document.getElementById('pension-monthly-value').textContent = Math.round(read(form.pension_monthly));
    document.getElementById('rate-value').textContent = Math.round(read(form.rate) * 10) / 10;
  }

  form.querySelectorAll('input[type=range]').forEach((el) => el.addEventListener('input', recompute));
});
