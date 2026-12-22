// Add a fund by its TASE number or ticker: looks it up while it's typed and fills
// in the name, price source, currency and exposure, showing the fund under the box.
// Without this script every field shows and the server does the same lookup when
// the form is saved.
(function () {
  // A Hebrew page carries its words as JSON (base.html); anything missing stays English.
  const words = JSON.parse((document.getElementById('words') || {}).textContent || '{}');
  const t = (text, values) => (words[text] || text).replace(/\{(\w+)\}/g, (m, k) => (values && k in values ? values[k] : m));
  const PRICED = ['maya', 'yahoo'];

  function money(value, currency, decimals) {
    const symbol = { ILS: '₪', USD: '$', EUR: '€', GBP: '£' }[currency] || '';
    const n = Number(value).toLocaleString(undefined, { minimumFractionDigits: decimals || 0, maximumFractionDigits: decimals || 0 });
    return symbol ? symbol + n : n + ' ' + currency;
  }

  function setup(form) {
    const adding = form.dataset.lookup === 'add';
    const el = (sel) => form.querySelector(sel);
    const symbol = form.elements.symbol;
    const check = el('[data-lookup-check]');
    const result = el('[data-lookup-result]');
    const nameField = el('[data-name]');
    const units = el('[data-units]');
    const balance = el('[data-balance]');
    const bought = el('[data-bought]');
    const unitsValue = el('[data-units-value]');
    const manual = el('[data-manual]');
    const bucket = form.elements.bucket;
    let last = symbol.value.trim().toUpperCase();
    let unitPrice = null; // agorot per unit, for "≈ ₪ today"
    let pending = null;
    let timer = null;

    // Fill a field the person hasn't typed in themselves (empty, or filled by us before).
    function fill(name, value) {
      const field = form.elements[name];
      if (!field || field.type === 'hidden' || value === undefined || value === null || value === '') return;
      if (field.value && field.dataset.filled !== 'true' && field.tagName !== 'SELECT') return;
      field.value = value;
      field.dataset.filled = 'true';
    }

    function label(name) {
      const field = form.elements[name];
      return field && field.tagName === 'SELECT' && field.value ? field.options[field.selectedIndex].text : '';
    }

    // `name` goes in its own <bdi> so a Hebrew fund name doesn't reorder the rest of the line.
    function show(text, kind, name) {
      result.textContent = '';
      if (name) {
        const b = document.createElement('bdi');
        b.textContent = name;
        result.append(b);
      }
      result.append(text);
      result.className = 'lookup-result' + (kind ? ' ' + kind : '');
    }

    // Units for a fund with a daily price; today's balance for anything else.
    function mode(priced) {
      if (!adding) return;
      units.hidden = !priced;
      if (balance) balance.hidden = priced;
      bought.hidden = !priced;
      showUnitsValue();
    }

    // The name is looked up, so on the add form it only shows when it couldn't be.
    function showName(show) {
      if (adding) nameField.hidden = !show;
    }

    function showUnitsValue() {
      if (!unitsValue) return; // first-time setup has no "≈ today" line
      const n = parseFloat(form.elements.shares.value.replace(/,/g, ''));
      const on = unitPrice && n > 0 && !units.hidden;
      unitsValue.textContent = on ? t('{n} units ≈ {amount} today', { n: n, amount: money(n * unitPrice / 100, 'ILS') }) : '';
      unitsValue.hidden = !on;
    }

    // Back to the start: the number box with units and target under it.
    function reset() {
      check.hidden = true;
      unitPrice = null;
      if (adding) {
        show(t("The TASE number from your broker's app, or a ticker like VOO."));
        manual.hidden = false;
        showName(false);
        mode(true);
      }
    }

    // A deposit or cash: no number, so a name and today's balance instead of units.
    function depositMode() {
      symbol.value = '';
      last = '';
      check.hidden = true;
      unitPrice = null;
      form.elements.price_source.value = '';
      show(t('A deposit or cash: type its name and how much is in it today.'));
      manual.hidden = true;
      showName(true);
      mode(false);
      form.elements.name.focus();
    }

    async function run() {
      const q = symbol.value.trim();
      if (q.toUpperCase() === last) return;
      last = q.toUpperCase();
      if (pending) pending.abort();
      if (!q) { reset(); return; }
      pending = new AbortController();
      check.hidden = true;
      if (manual) manual.hidden = true;
      show(t('Looking up {q}…', { q: q }));
      try {
        const params = new URLSearchParams({ q: q, bucket: bucket ? bucket.value : '' });
        const resp = await fetch('/funds/lookup?' + params, { credentials: 'same-origin', signal: pending.signal });
        const data = await resp.json();
        if (!data.found) {
          show(t(form.dataset.lookup === 'setup' ? "Couldn't find {q}. Check the number or ticker."
            : "Couldn't find {q}. Check the number, or type a name and add it anyway.", { q: q }), 'warn');
          unitPrice = null;
          showName(true);
          mode(true);
          return;
        }
        if (symbol.value.trim().toUpperCase() !== q.toUpperCase()) return; // typed on meanwhile
        fill('name', data.name);
        fill('price_source', data.price_source);
        fill('currency', data.currency);
        fill('exposure_market', data.exposure_market);
        fill('exposure_currency', data.exposure_currency);
        fill('institution', data.institution);
        unitPrice = data.unit_ils || null;
        const parts = [];
        if (data.price !== undefined) parts.push(money(data.price, data.currency, 2));
        if (data.last_return !== undefined) parts.push(t('{r}% last month', { r: data.last_return }));
        const market = label('exposure_market');
        if (market) parts.push(market);
        show(parts.map((p) => ' · ' + p).join(''), 'ok', data.name || data.symbol);
        check.hidden = false;
        showName(!data.name);
        mode(PRICED.includes(data.price_source));
      } catch (err) {
        if (err.name !== 'AbortError') {
          show(t("Couldn't look it up right now. Type a name and add it anyway."), 'warn');
          showName(true);
        }
      }
    }

    // Names are searched on the server (/funds/search) and offered in a listbox under the
    // box. (A native <datalist> hides options whose number doesn't contain the typed words.)
    const matches = el('[role=listbox]');
    const hebrew = document.documentElement.lang === 'he';
    let searching = null;
    let searchTimer = null;
    let active = -1;

    function close() {
      clearTimeout(searchTimer);
      if (searching) searching.abort();
      matches.hidden = true;
      matches.textContent = '';
      active = -1;
      symbol.setAttribute('aria-expanded', 'false');
      symbol.removeAttribute('aria-activedescendant');
    }
    function highlight(i) {
      const opts = matches.children;
      if (!opts.length) return;
      active = (i + opts.length) % opts.length;
      Array.from(opts).forEach((o, n) => o.setAttribute('aria-selected', String(n === active)));
      symbol.setAttribute('aria-activedescendant', opts[active].id);
      opts[active].scrollIntoView({ block: 'nearest' });
    }
    function pick(number) {
      symbol.value = number;
      close();
      clearTimeout(timer);
      run();
    }
    async function search() {
      const q = symbol.value.trim();
      if (searching) searching.abort();
      if (q.length < 2 || ['hishtalmut', 'pension'].includes(bucket ? bucket.value : '')) { close(); return; }
      searching = new AbortController();
      try {
        const resp = await fetch('/funds/search?' + new URLSearchParams({ q: q }), { credentials: 'same-origin', signal: searching.signal });
        const found = await resp.json();
        close();
        found.forEach((f, n) => {
          const o = document.createElement('li');
          o.id = 'fund-match-' + n;
          o.setAttribute('role', 'option');
          o.setAttribute('aria-selected', 'false');
          const name = document.createElement('bdi');
          name.textContent = hebrew ? f.name_he || f.name_en : f.name_en || f.name_he;
          const kind = document.createElement('small');
          kind.textContent = f.number + ' · ' + t(f.kind === 'etf' ? 'ETF' : f.kind);
          o.append(name, kind);
          o.dataset.number = f.number;
          o.addEventListener('mousedown', (e) => e.preventDefault()); // keep focus in the box
          o.addEventListener('click', () => pick(f.number));
          matches.append(o);
        });
        matches.hidden = !found.length;
        symbol.setAttribute('aria-expanded', String(found.length > 0));
      } catch (err) { /* the box still works by hand */ }
    }
    symbol.addEventListener('blur', close);
    symbol.addEventListener('keydown', (e) => {
      if (matches.hidden) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); highlight(active + (e.key === 'ArrowDown' ? 1 : -1)); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
      else if (e.key === 'Enter' && active >= 0) { e.preventDefault(); e.stopImmediatePropagation(); pick(matches.children[active].dataset.number); }
    }, true);

    // A number or a ticker is looked up as it's typed; a name only searches the list.
    const LOOKUP_LIKE = /^[0-9]{3,10}$|^[A-Za-z][A-Za-z0-9.\-]{0,11}$/;
    symbol.addEventListener('input', () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(search, 200);
      clearTimeout(timer);
      if (LOOKUP_LIKE.test(symbol.value.trim())) timer = setTimeout(run, 600);
    });
    symbol.addEventListener('change', () => {
      clearTimeout(timer);
      if (!symbol.value.trim() || LOOKUP_LIKE.test(symbol.value.trim())) run(); // a name was only searched
    });
    symbol.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); clearTimeout(timer); run(); }
    });
    if (unitsValue) form.elements.shares.addEventListener('input', showUnitsValue);

    // Fields that only matter for some buckets (target %, the Hishtalmut opening date).
    function toggle() {
      const current = bucket ? bucket.value : '';
      form.querySelectorAll('[data-only-bucket]').forEach((field) => {
        field.hidden = !field.dataset.onlyBucket.split(' ').includes(current);
      });
    }
    if (bucket) {
      bucket.addEventListener('change', () => { toggle(); last = ''; run(); });
      toggle();
    }
    if (adding) {
      manual.querySelector('button').addEventListener('click', depositMode);
      reset();
    }
    else showUnitsValue();
  }

  document.querySelectorAll('form[data-lookup]').forEach(setup);
})();
