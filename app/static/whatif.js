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
  return '₪' + Math.round(agorot / 100).toLocaleString('he-IL');
}

document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('whatif-form');
  if (!form) return;
  const pensionBalance = parseInt(form.dataset.pensionBalance, 10);
  const savingsBalance = parseInt(form.dataset.savingsBalance, 10);
  const factor = parseFloat(form.dataset.factor);
  const withdrawalRate = parseFloat(form.dataset.withdrawalRate);

  const planTotal = parseInt(form.dataset.planTotal, 10);
  // A slider snaps to its steps. Until it's moved, count with the exact number behind it.
  const read = (el) => parseFloat(el.dataset.exact ?? el.value);

  const numbers = form.querySelectorAll('input[type=number]');

  // The server draws the chart, so ask it again once the sliders settle.
  const chart = document.getElementById('whatif-chart');
  let timer, latest = 0;
  function redraw() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++latest;
      const query = new URLSearchParams({ age: form.age.value, monthly: read(form.monthly),
        pension_monthly: read(form.pension_monthly), rate: read(form.rate) });
      const response = await fetch('/retirement?' + query);
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const fresh = page.getElementById('whatif-chart');  // missing if signed out meanwhile
      if (!response.ok || !fresh || mine !== latest) return;
      chart.replaceChildren(...fresh.childNodes);
      chart.querySelectorAll('.chart-box').forEach(readChart);
    }, 200);
  }

  function recompute() {
    redraw();
    const years = parseInt(form.age.value, 10);
    const monthlySavings = Math.round(read(form.monthly) * 100);
    const monthlyPension = Math.round(read(form.pension_monthly) * 100);
    const rate = read(form.rate) / 100;
    const pensionTotal = futureValue(pensionBalance, monthlyPension, years, rate);
    const savingsTotal = futureValue(savingsBalance, monthlySavings, years, rate);
    const total = pensionTotal + savingsTotal;
    document.getElementById('whatif-total').textContent = fmtMoney(total);
    const difference = total - planTotal;
    document.getElementById('whatif-difference').textContent = fmtMoney(Math.abs(difference));
    document.getElementById('whatif-more').hidden = difference < 0;
    document.getElementById('whatif-less').hidden = difference >= 0;
    const pensionIncome = Math.round(pensionTotal / factor / 100) * 100;  // whole shekels, like the server
    const savingsIncome = Math.round(savingsTotal * withdrawalRate / 12 / 100) * 100;
    document.getElementById('whatif-income').textContent = fmtMoney(pensionIncome + savingsIncome);
    document.getElementById('whatif-pension-income').textContent = fmtMoney(pensionIncome);
    document.getElementById('whatif-savings-income').textContent = fmtMoney(savingsIncome);
    document.getElementById('age-value').textContent = years;
    document.getElementById('monthly-value').textContent = fmtMoney(monthlySavings);
    document.getElementById('pension-monthly-value').textContent = fmtMoney(monthlyPension);
    document.getElementById('rate-value').textContent = Math.round(read(form.rate) * 10) / 10;
    document.getElementById('whatif-chip-rate').textContent = Math.round(read(form.rate) * 10) / 10;
    // Never rewrite the box someone is typing in.
    numbers.forEach((n) => { if (n !== document.activeElement) n.value = Math.round(read(form[n.dataset.for])); });
  }

  // An exact amount for a money slider, which may be off its steps or past its end.
  function setAmount(slider, value) {
    const amount = Math.min(Math.max(value, 0), 100000);  // the server's limit
    if (amount > Number(slider.max)) slider.max = amount;
    slider.value = amount;
    slider.dataset.exact = amount;
    recompute();
  }

  form.querySelectorAll('input[type=range]').forEach((el) => el.addEventListener('input', () => {
    delete el.dataset.exact;
    recompute();
  }));
  numbers.forEach((n) => {
    n.disabled = false;
    n.addEventListener('input', () => { if (n.value !== '') setAmount(form[n.dataset.for], Number(n.value)); });
    n.addEventListener('change', recompute);
  });
  form.querySelectorAll('button[data-step]').forEach((b) => b.addEventListener('click', () => {
    setAmount(form[b.dataset.for], read(form[b.dataset.for]) + Number(b.dataset.step));
  }));
  // The numbers are already live, and submitting would snap them to the slider's steps.
  form.addEventListener('submit', (event) => event.preventDefault());
});
