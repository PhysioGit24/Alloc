// Add several funds: looks up each row's number or ticker as it's typed and shows the
// fund under it. Without this script the server does the same lookup on save.
(function () {
  // A Hebrew page carries its words as JSON (base.html); anything missing stays English.
  const words = JSON.parse((document.getElementById('words') || {}).textContent || '{}');
  const t = (text, values) => (words[text] || text).replace(/\{(\w+)\}/g, (m, k) => (values && k in values ? values[k] : m));
  const form = document.querySelector('form[data-several]');
  if (!form) return;
  const bucket = form.elements.bucket.value;
  const list = form.querySelector('.several-rows');

  function setup(row) {
    const symbol = row.querySelector('[data-row-symbol]');
    const result = row.querySelector('[data-row-result]');
    const name = row.querySelector('[data-row-name]');
    let last = '';
    let timer = null;

    function show(text, kind, fund) {
      result.textContent = '';
      if (fund) {
        const b = document.createElement('bdi');
        b.textContent = fund;
        result.append(b);
      }
      result.append(text);
      result.className = 'lookup-result' + (kind ? ' ' + kind : '');
    }

    async function run() {
      const q = symbol.value.trim();
      if (q.toUpperCase() === last) return;
      last = q.toUpperCase();
      name.value = '';
      if (!q) { show(''); return; }
      show(t('Looking up {q}…', { q: q }));
      try {
        const resp = await fetch('/funds/lookup?' + new URLSearchParams({ q: q, bucket: bucket }), { credentials: 'same-origin' });
        const data = await resp.json();
        if (symbol.value.trim().toUpperCase() !== q.toUpperCase()) return;
        if (!data.found) { show(t("Couldn't find {q}. It will be added under this number.", { q: q }), 'warn'); return; }
        name.value = data.name || '';
        const unit = data.unit_ils ? t(' · {price} a unit', { price: '₪' + (data.unit_ils / 100).toLocaleString(undefined, { maximumFractionDigits: 2 }) }) : '';
        const noUnits = ['maya', 'yahoo'].includes(data.price_source) ? '' : t(' · no daily price, so leave units empty');
        show(unit + noUnits, 'ok', data.name || data.symbol);
      } catch (err) {
        show(t("Couldn't look it up right now. It will be looked up again when you save."), 'warn');
      }
    }

    symbol.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 600); });
    symbol.addEventListener('change', () => { clearTimeout(timer); run(); });
    symbol.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); clearTimeout(timer); run(); } });
  }

  list.querySelectorAll('[data-row]').forEach(setup);

  form.querySelector('[data-add-row]').addEventListener('click', () => {
    const rows = list.querySelectorAll('[data-row]');
    const copy = rows[rows.length - 1].cloneNode(true);
    const index = rows.length;
    copy.querySelectorAll('input').forEach((input) => {
      input.name = input.name.replace(/_\d+$/, '_' + index);
      input.value = '';
    });
    copy.querySelector('[data-row-result]').textContent = '';
    list.append(copy);
    setup(copy);
    copy.querySelector('[data-row-symbol]').focus();
  });
})();
