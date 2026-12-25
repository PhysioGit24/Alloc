// The whole app fetching prices: the daily job, the lists and taps, through the real relay from fake
// sources on this computer. Needs openssl, (cd relay && npm ci), (cd web && npm install) and
// python web/build.py, then: node web/check-prices.mjs
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import https from 'node:https';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { chromium } from 'playwright';
import { createRelay } from '../relay/server.mjs';
import { NodeTCPSocket } from '../relay/node_modules/@mercuryworkshop/wisp-js/src/server/net.mjs';
import { HOSTS } from '../relay/hosts.mjs';

const PASSPHRASE = 'correct horse battery';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'alloc-prices-'));
const file = name => fs.readFileSync(path.join(tmp, name));
const openssl = (...args) => execFileSync('openssl', args, { cwd: tmp, stdio: 'ignore' });
const newKey = ['-newkey', 'rsa:2048', '-nodes', '-days', '2'];
openssl('req', '-x509', ...newKey, '-keyout', 'ca.key', '-out', 'ca.pem', '-subj', '/CN=Test authority',
  '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign');
openssl('req', '-x509', ...newKey, '-keyout', 'leaf.key', '-out', 'leaf.pem', '-subj', '/CN=fake source', '-CA', 'ca.pem', '-CAkey', 'ca.key',
  '-addext', `subjectAltName=${HOSTS.map(h => `DNS:${h}`).join(',')}`, '-addext', 'basicConstraints=CA:FALSE');

// The sources, with answers about as big as the real ones. `down` answers 500; `slow` delays every answer.
const down = new Set();
let slow = 0, asked = [], lastAsked = 0, offline = false;
const today = new Date().toISOString().slice(0, 10);
const securities = lang => JSON.stringify(Array.from({ length: 6000 }, (_, i) => ({ Id: 1000000 + i, Type: 4, Smb: `S${i}`,
  ISIN: `IL000${1000000 + i}`, SubTypeDesc: '', Name: `${lang} fund number ${i} ${'x'.repeat(170)}` })));
const lists = [securities('he'), securities('en')];
const months = Array.from({ length: 36 }, (_, i) => 202511 - Math.floor(i / 12) * 100 - (i % 12)).filter(m => m % 100 >= 1 && m % 100 <= 12);
const record = (id, period) => ({ FUND_ID: id, REPORT_PERIOD: period, FUND_NAME: `Track ${id}`, MANAGING_CORPORATION: 'A manager',
  FUND_CLASSIFICATION: 'קרנות השתלמות', SPECIALIZATION: 'כללי', SUB_SPECIALIZATION: 'כללי', MONTHLY_YIELD: 0.5,
  YIELD_TRAILING_3_YRS: 20, YIELD_TRAILING_5_YRS: 40 });
const allTracks = JSON.stringify({ result: { records: months.slice(0, 12).flatMap(m => Array.from({ length: 700 }, (_, i) => record(100 + i, m))) } });

function answer(host, url, body) {
  const u = new URL(url, `https://${host}`);
  if (host === 'boi.org.il') return { exchangeRates: [{ key: 'USD', unit: 1, currentExchangeRate: 3.6, lastUpdate: today }] };
  if (host === 'edge.boi.gov.il') return `TIME_PERIOD,OBS_VALUE\n${today},3.6\n`;
  if (host === 'api.cbs.gov.il') return { month: [{ date: [{ year: 2026, month: 11, currBase: { baseDesc: '2024', value: 103 } }] }] };
  if (host.endsWith('yahoo.com')) return { chart: { result: [{ meta: { currency: 'USD', longName: 'Example' }, timestamp: [Date.now() / 1000 | 0],
    indicators: { quote: [{ close: [100], low: [99], high: [101] }] } }] } };
  if (u.pathname === '/api/content/searchentities') return lists[u.searchParams.get('lang')];
  if (u.pathname === '/api/security/historyeod') {
    const [y, m, d] = today.split('-');
    return JSON.parse(body).oId.startsWith('5') ? { Items: [] } : { Items: [{ CloseRate: 12345, TradeDate: `${d}/${m}/${y}` }] };
  }
  if (/^\/api\/v1\/funds\/mutual\/51122\d\d$/.test(u.pathname)) return { Name: 'Example TASE fund' };
  if (host === 'maya.tase.co.il') return [{ sellPrice: 1250, tradeDate: `${today}T00:00:00` }];
  if (u.pathname.endsWith('package_show')) return { result: { resources: [{ id: 'r1', datastore_active: true, name: 'data' }] } };
  const filters = u.searchParams.get('filters');
  return filters ? { result: { records: months.map(m => record(JSON.parse(filters).FUND_ID, m)) } } : allTracks;
}

const sources = https.createServer({ key: file('leaf.key'), cert: file('leaf.pem') }, async (req, res) => {
  let body = '';
  for await (const chunk of req) body += chunk;
  const host = req.headers.host;
  asked.push(`${host}${req.url}`);
  await sleep(slow);
  lastAsked = Date.now();
  if (down.has(host)) return res.writeHead(500).end('down');
  const out = answer(host, req.url, body);
  res.end(typeof out === 'string' ? out : JSON.stringify(out));
});
let upstream = 0;
sources.on('connection', () => upstream++);
sources.listen(0, '127.0.0.1');
await once(sources, 'listening');

const freePort = () => new Promise(resolve => {
  const s = net.createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)); });
});
const port = await freePort();
const origin = `http://localhost:${port}`;

// The real relay with its real limits; only where it connects to is swapped.
const connect = NodeTCPSocket.prototype.connect;
NodeTCPSocket.prototype.connect = function () {
  this.port = offline ? 1 : sources.address().port;  // port 1: nothing listens, as with no internet
  return connect.call(this, '127.0.0.1');
};
const relay = createRelay({ origins: [origin], lookup: async () => '93.184.216.34' });
let bytes = 0, connections = 0;
relay.prependListener('upgrade', (req, socket) => {
  connections++;
  socket.on('data', d => { bytes += d.length; });
  const write = socket.write.bind(socket);
  socket.write = (d, ...rest) => { bytes += d.length; return write(d, ...rest); };
});
relay.listen(0, '127.0.0.1');
await once(relay, 'listening');

// The built app with this relay, in a copy. Test only: the served libcurl.js trusts our authority too.
const site = path.join(tmp, 'site');
fs.cpSync(path.join(import.meta.dirname, 'dist'), site, { recursive: true });
execFileSync('python3', ['-c', `import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import build
build.DIST = Path(sys.argv[2]); build.relay(build.relay_url()); build.service_worker()`, import.meta.dirname, site],
  { env: { ...process.env, FD_RELAY_URL: `ws://localhost:${relay.address().port}` } });
const libcurl = path.join(site, 'net', 'libcurl.mjs');
fs.writeFileSync(libcurl, fs.readFileSync(libcurl, 'utf8').replace('_init_curl();',
  `_init_curl(); HEAPU8.set(new TextEncoder().encode(${JSON.stringify(`${file('ca.pem')}\0`)}), _get_cacert());`));
// Test only too: the served worker runs a line of Python when asked.
const workerJs = path.join(site, 'worker.js');
fs.writeFileSync(workerJs, fs.readFileSync(workerJs, 'utf8').replace('if (data.key) return', `if (data.check) return turn(async () => py.runPython(data.check)).then(answer => reply({ answer }), failed);
  if (data.key) return`).replace('const py = await', 'py = await').replace('async function start() {', 'let py;\nasync function start() {'));
const server = spawn('python3', ['-m', 'http.server', String(port), '--bind', '127.0.0.1', '--directory', site], { stdio: 'ignore' });

/** Until the sources haven't been asked anything for `quiet` ms. */
async function settled(quiet = 8000) {
  const began = Date.now();
  while (Date.now() - Math.max(began, lastAsked) < quiet) await sleep(200);
}

let browser;
try {
  await sleep(1000);
  browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  await context.addInitScript(() => { localStorage.lang ||= 'en'; });  // the checks read English
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const cdp = await context.newCDPSession(page);
  await cdp.send('WebAuthn.enable');
  await cdp.send('WebAuthn.addVirtualAuthenticator', { options: { protocol: 'ctap2', ctap2Version: 'ctap2_1', transport: 'internal',
    hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true, hasPrf: true } });
  // Keeps hold of the app's worker, to time the copy each tap takes.
  await page.addInitScript(() => {
    const Real = Worker;
    window.Worker = class extends Real { constructor(...a) { super(...a); window.appWorker = this; } };
  });
  await page.goto(origin);

  const gate = page.frameLocator('#unlock');
  const app = page.frameLocator('#page');
  const button = name => gate.getByRole('button', { name, exact: true });
  const ready = () => page.waitForFunction(() => !document.getElementById('status').textContent && document.getElementById('page').dataset.url,
    null, { timeout: 90000 });
  const reopen = async () => {
    await page.reload();
    await button('Use Face ID / fingerprint').click();
    await ready();
  };
  const inPage = (url, init) => app.locator('body').evaluate(async (body, [url, init]) => {
    const began = performance.now();
    const r = await fetch(url, init && { method: 'POST', body: new URLSearchParams(init) });
    return { status: r.status, text: await r.text(), ms: performance.now() - began };
  }, [url, init]);
  const timesOpened = () => app.locator('html').evaluate(e => e.dataset.mark ? 0 : (e.dataset.mark = 1));
  const count = part => asked.filter(a => a.includes(part)).length;

  offline = true;
  await gate.locator('#new-passphrase [name="passphrase"]').fill(PASSPHRASE);
  await gate.locator('#new-passphrase [name="again"]').fill(PASSPHRASE);
  await button('Continue').click();
  await button('Use Face ID / fingerprint').click();
  await ready();
  const worker = code => page.evaluate(code => new Promise(resolve => {
    const done = ({ data }) => { if (data.id === 'check') { window.appWorker.removeEventListener('message', done); resolve(data.answer); } };
    window.appWorker.addEventListener('message', done);
    window.appWorker.postMessage({ id: 'check', check: code });
  }), code);
  await settled();
  const left = `f"{conn.execute('SELECT COUNT(*) FROM source_status').fetchone()[0]} {db.get_setting(conn, 'full_run_day')!r}"`;
  assert.equal(await worker(left), "0 ''", 'a job that reached nothing leaves nothing');
  assert.equal(await page.locator('#alert').isVisible(), false);
  console.log('OK opened offline: no error, nothing saved about it');

  offline = false;
  down.add('api.cbs.gov.il').add('api.tase.co.il').add('data.gov.il');
  await reopen();
  await settled();
  assert.match(await worker(left), /^[1-9]\d* '\d{4}-/);
  assert.ok(count('boi.org.il') === 1 && count('api.cbs') === 1 && count('searchentities') >= 1, asked.join('\n'));
  console.log('OK the first open fetches rates and lists, with no error on screen');

  // 40 funds: 20 tickers, 10 securities, 5 mutual funds (their numbers start with 5), 5 savings tracks.
  down.add('query1.finance.yahoo.com').add('query2.finance.yahoo.com').add('maya.tase.co.il');
  for (let i = 0; i < 40; i++) {
    const [bucket, price_source, symbol] = i < 20 ? ['long_term', 'yahoo', `T${i}`] : i < 30 ? ['long_term', 'maya', `${1100000 + i}`]
      : i < 35 ? ['long_term', 'maya', `${5100000 + i}`] : ['hishtalmut', 'gemelnet', `${100 + i}`];
    const { status } = await inPage('/accounts', { name: `Fund ${i}`, bucket, price_source, symbol, balance: '1,000' });
    assert.equal(status, 200);
  }
  await settled(3000);

  down.clear();
  [asked, bytes, connections, upstream] = [[], 0, 0, 0];
  const began = Date.now();
  await reopen();
  await timesOpened();
  await settled();
  console.log(`OK 40 funds and both lists: ${asked.length} requests, ${(bytes / 1e6).toFixed(1)} MB, `
    + `${((lastAsked - began) / 1000).toFixed(1)} s (unlock included), ${connections} relay connection(s), ${upstream} source connections`);
  assert.ok(count('/v8/finance/chart/') >= 20 && count('searchentities') === 2, asked.join('\n'));
  assert.equal(count('boi.org.il/PublicApi'), 0, 'what already answered today is not asked again');
  assert.equal(await timesOpened(), 1, 'the screen is shown again with the new numbers');
  console.log('OK only what failed or is new was asked, and the screen was shown again');
  const found = JSON.parse((await inPage('/funds/search?q=fund+number+12')).text);
  assert.ok(found.length, 'the fund list is searchable');

  asked = [];
  await reopen();
  await settled();
  assert.deepEqual(asked, []);
  console.log('OK a second open the same day makes no calls');

  // A source that failed is asked again next time, and only it.
  down.add('api.cbs.gov.il');
  await inPage('/accounts', { name: 'New', bucket: 'long_term', price_source: 'yahoo', symbol: 'NEW', balance: '1,000' });
  await reopen();
  await settled();
  asked = [];
  await reopen();
  await settled();
  assert.ok(asked.every(a => !a.includes('yahoo')), asked.join('\n'));
  down.clear();

  // Closing the page during the job saves nothing of it: the next open asks for the same again.
  await inPage('/accounts', { name: 'Held', bucket: 'long_term', price_source: 'yahoo', symbol: 'HELD', balance: '1,000' });
  slow = 8000;
  asked = [];
  await reopen();
  while (!count('HELD')) await sleep(100);
  slow = 0;
  asked = [];
  await reopen();
  await settled();
  assert.ok(count('HELD') === 1, asked.join('\n'));
  assert.equal(await page.locator('#alert').isVisible(), false);
  console.log('OK closing during the job leaves nothing half-done');

  // Taps while the job waits on the network, and while the lists are read; then the copy a tap takes.
  for (const [name, symbol] of [['A', 'SLOWA'], ['B', 'SLOWB']]) await inPage('/accounts', { name, bucket: 'long_term', price_source: 'yahoo', symbol, balance: '1,000' });
  slow = 3000;
  await reopen();
  await app.locator('body').click({ position: { x: 1, y: 1 } });  // someone is using the screen
  await timesOpened();
  let longest = 0;
  for (const until = Date.now() + 8000; Date.now() < until;) longest = Math.max(longest, (await inPage('/goals')).ms);
  assert.equal(await timesOpened(), 0, 'a screen someone has touched is left alone');
  slow = 0;
  await settled();
  console.log(`OK longest tap while the job fetched: ${Math.round(longest)} ms`);
  assert.ok(longest < 1000);

  // The lists again, as after a week: a second app in this browser would not do, so age them in place.
  await worker(`conn.execute("UPDATE source_status SET last_ok = '2000-01-01' WHERE source LIKE '%list'")
conn.execute("UPDATE fund_tracks SET updated = '2000-01-01'")
conn.commit()`);
  asked = [];
  await page.evaluate(() => window.appWorker.postMessage({ id: 'again', daily: true }));
  while (!count('searchentities')) await sleep(100);  // they start once nobody has tapped for 5 s
  longest = 0;
  let taps = 0;
  for (const until = Date.now() + 1000; Date.now() < until || Date.now() - lastAsked < 3000; taps++) {
    longest = Math.max(longest, (await inPage('/goals')).ms);
  }
  console.log(`OK longest of ${taps} taps while the lists were fetched and read: ${Math.round(longest)} ms`);

  const timing = await worker(`import time
began = time.perf_counter(); kept = conn.serialize(); took = time.perf_counter() - began
f"{len(kept) / 1e6:.1f} MB database, copy {took * 1000:.1f} ms, {conn.execute('SELECT COUNT(*) FROM fund_list').fetchone()[0]} funds"`);
  console.log(`OK copy per tap: ${timing}`);
  // One fund the way a person adds it: the number, the name and price found, units, the home screen.
  const open = async url => {
    await app.locator('body').evaluate((body, url) => {
      body.insertAdjacentHTML('beforeend', `<a id="go" href="${url}">go</a>`);
      body.querySelector('#go').click();
    }, url);
    await page.waitForFunction(url => !document.getElementById('status').textContent && document.getElementById('page').contentDocument
      ?.querySelector('main') && !document.getElementById('page').contentDocument.getElementById('go') , url);
  };
  const home = async () => {
    await open('/');
    return (await app.locator('main').innerText()).replace(/[\u2066\u2069]/g, '');
  };
  const total = async () => Number((await home()).match(/₪([\d,]+)/)[1].replaceAll(',', ''));
  const before = await total();
  await open('/accounts/add?g=long_term');
  await app.locator('form.fund-form input[name="symbol"]').fill('5112233');
  await app.locator('[data-lookup-result]').getByText('Example TASE fund').waitFor();
  const shown = await app.locator('[data-lookup-result]').innerText();
  assert.match(shown, /₪/, shown);
  await app.locator('input[name="shares"]').fill('4,000');
  await app.getByRole('button', { name: 'Add fund' }).click();
  await app.getByText('Example TASE fund').first().waitFor();
  assert.equal(await total() - before, 50000);
  await reopen();
  await settled();
  asked = [];
  await reopen();
  await settled();
  assert.deepEqual(asked, []);
  console.log(`OK a number typed, found (${shown.replace(/\s+/g, ' ')}), saved with units, on the home screen; reopened with no calls`);

  // A tap that fetches is undone and tried again; the language picked before it stays.
  await inPage('/settings/language', { language: 'he' });
  asked = [];
  await open('/accounts/add?g=long_term');
  await app.locator('form.fund-form input[name="symbol"]').fill('5112244');
  await app.locator('[data-lookup-result]').getByText('Example TASE fund').waitFor();
  assert.ok(asked.length, 'it had to fetch');
  await open('/');
  assert.equal(await app.locator('html').getAttribute('lang'), 'he');
  console.log('OK Hebrew picked in Settings stays through a tap that fetches');
  await inPage('/settings/language', { language: 'en' });
  await open('/');

  offline = true;
  await reopen();
  await settled();
  await home();
  assert.equal(await total() - before, 50000);
  const dated = await app.locator('header.app-bar .status').innerText();
  assert.match(dated, /^(Updated: |Prices from )\S/);
  assert.equal(await page.locator('#alert').isVisible(), false);
  const missed = JSON.parse((await inPage('/funds/lookup?q=1234567')).text);
  assert.match(missed.message, /by hand/);
  assert.equal((await inPage('/accounts', { name: 'By hand', bucket: 'long_term', balance: '250' })).status, 200);
  assert.equal(await total() - before, 50250);
  console.log(`OK offline: ${dated}, the value stays, no error, and a fund is added by hand`);
  offline = false;

  // A save that is still waiting for its price: tapped twice, then left by locking. Saved once each.
  const saved = symbol => worker(`conn.execute("SELECT COUNT(*) FROM accounts WHERE symbol = '${symbol}'").fetchone()[0]`);
  const startSaving = async symbol => {
    await open('/accounts/add?g=long_term');
    // Filled without input events, so no lookup runs first and it is the save that waits for the price.
    return app.locator('form.fund-form').evaluate((form, symbol) => {
      Object.entries({ name: symbol, symbol, shares: '10' }).forEach(([name, value]) => { form.elements[name].value = value; });
      const button = form.querySelector('button:not([type="button"])');
      button.click();
      button.click();
      form.requestSubmit();
      return button.disabled;
    }, symbol);
  };
  await reopen();
  await settled();
  slow = 4000;
  assert.equal(await startSaving('TWICE'), true, 'the button is disabled while saving');
  await page.waitForFunction(() => !document.getElementById('status').textContent, null, { timeout: 60000 });
  assert.equal(await saved('TWICE'), 1);
  console.log('OK tapped twice while waiting for the price: saved once');
  await startSaving('LOCKME');
  const reloaded = page.waitForEvent('load', { timeout: 60000 });
  await app.locator('body').evaluate(body => {
    body.insertAdjacentHTML('beforeend', '<a id="go" href="/lock">go</a>');
    body.querySelector('#go').click();
  });
  await reloaded;
  slow = 0;
  await button('Use Face ID / fingerprint').click();
  await ready();
  assert.equal(await saved('LOCKME'), 1);
  console.log('OK locked while a save waited for its price: it is there, once');

  // No list yet and someone searching without a pause: the lists still arrive.
  await settled();
  await worker(`conn.execute("DELETE FROM fund_list")
conn.execute("DELETE FROM fund_tracks")
conn.execute("DELETE FROM source_status WHERE source LIKE '%list'")
conn.commit()`);
  await page.evaluate(() => window.appWorker.postMessage({ id: 'first', daily: true }));
  let listed = [], tracks = [];
  for (const until = Date.now() + 30000; Date.now() < until && !(listed.length && tracks.length); await sleep(300)) {
    listed = JSON.parse((await inPage('/funds/search?q=fund+number+12')).text);
    tracks = JSON.parse((await inPage('/funds/search?q=Track&bucket=hishtalmut')).text);
  }
  assert.ok(listed.length && tracks.length, `${listed.length} funds, ${tracks.length} tracks`);
  console.log('OK with no list yet, searching without a pause does not hold the lists back');

  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  server.kill();
  relay.closeAllConnections?.();
  relay.close();
  sources.closeAllConnections();
  sources.close();
  fs.rmSync(tmp, { recursive: true });
}
process.exit(0);
