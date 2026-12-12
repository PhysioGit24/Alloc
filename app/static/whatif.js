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

  function recompute() {
    const years = parseInt(form.age.value, 10);
    const monthlySavings = Math.round(parseFloat(form.monthly.value) * 100);
    const monthlyPension = Math.round(parseFloat(form.pension_monthly.value) * 100);
    const rate = parseFloat(form.rate.value) / 100;
    const total = futureValue(pensionBalance, monthlyPension, years, rate)
                 + futureValue(savingsBalance, monthlySavings, years, rate);
    document.getElementById('whatif-total').textContent = fmtMoney(total);
    document.getElementById('whatif-income').textContent = fmtMoney(Math.round(total / factor));
    document.getElementById('age-value').textContent = years;
    document.getElementById('monthly-value').textContent = form.monthly.value;
    document.getElementById('pension-monthly-value').textContent = form.pension_monthly.value;
    document.getElementById('rate-value').textContent = form.rate.value;
  }

  form.querySelectorAll('input[type=range]').forEach((el) => el.addEventListener('input', recompute));
  recompute();
});
