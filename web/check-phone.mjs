// What check.js leaves out, at phone size: a first month approved, saving offline, two tabs, a page closed
// mid-save, a crash inside the app, a start that fails, and every main page with demo data in both languages and themes.
// Usage: python web/build.py, (cd web && npm install) once, then: PYTHON=python3 node web/check-phone.mjs
// SHOTS=<folder> keeps screenshots.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { webcrypto } from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { chromium } from 'playwright';

const PASSPHRASE = 'correct horse battery';
const PAGES = ['/', '/accounts', '/session', '/goals', '/returns', '/networth', '/year', '/settings', '/calculator'];
const { SHOTS } = process.env;
const python = process.env.PYTHON || 'python3';
const root = path.join(import.meta.dirname, '..');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'alloc-phone-'));
const sleep = ms => new Promise(r => setTimeout(r, ms));
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });

/** A backup file holding the demo database, locked as web/keys.js and web/store.js do it. */
async function demoBackup() {
  const db = path.join(tmp, 'demo.db');
  execFileSync(python, ['-m', 'scripts.seed_demo'], { cwd: root, env: { ...process.env, FD_DB_PATH: db }, stdio: 'ignore' });
  // An in-memory copy of a database in WAL mode can't be opened.
  execFileSync(python, ['-c', 'import sqlite3,sys; sqlite3.connect(sys.argv[1]).execute("PRAGMA journal_mode=DELETE")', db]);
  const { subtle } = webcrypto;
  const salt = webcrypto.getRandomValues(new Uint8Array(16)), nonce = webcrypto.getRandomValues(new Uint8Array(12));
  const data = await subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt']);
  const base = await subtle.importKey('raw', Buffer.from(PASSPHRASE), 'PBKDF2', false, ['deriveKey']);
  const wrapper = await subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: 600000 }, base,
    { name: 'AES-KW', length: 256 }, false, ['wrapKey']);
  const sealed = Buffer.concat([Buffer.from([1]), nonce,
    Buffer.from(await subtle.encrypt({ name: 'AES-GCM', iv: nonce }, data, fs.readFileSync(db)))]);
  const wrapped = Buffer.from(await subtle.wrapKey('raw', data, wrapper, 'AES-KW')).toString('base64');
  return JSON.stringify({ format: 'alloc-backup', version: 1, db: sealed.toString('base64'),
    keys: { version: 1, passphrase: { salt: Buffer.from(salt).toString('base64'), iterations: 600000, wrapped } } });
}

// A copy of the build; only here the worker runs a line of Python when asked, to break the app,
// and a file named break-start in the browser's storage makes the start fail.
const site = path.join(tmp, 'site');
fs.cpSync(path.join(import.meta.dirname, 'dist'), site, { recursive: true });
const workerJs = path.join(site, 'worker.js');
fs.writeFileSync(workerJs, fs.readFileSync(workerJs, 'utf8').replace('const py = await', 'py = await')
  .replace('async function start() {', 'let py;\nasync function start() {').replace('if (data.key) return',
    `if (data.check) return turn(async () => py.runPython(data.check)).then(() => reply(), failed);
  if (data.key) return`).replace("py.globals.get('start')(", `if (await (await navigator.storage.getDirectory()).getFileHandle('break-start').then(() => true, () => false))
    py.runPython('raise RuntimeError("the upgrade failed")');
  py.globals.get('start')(`));
const port = await new Promise(resolve => {
  const s = net.createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)); });
});
const server = spawn(python, ['-m', 'http.server', String(port), '--bind', '127.0.0.1', '--directory', site], { stdio: 'ignore' });
const origin = `http://localhost:${port}`;

let browser;
const problems = [];
const found = [];  // failed checks that don't stop the rest
const check = (ok, text) => { console.log(`${ok ? 'OK' : 'FAIL'} ${text}`); if (!ok) found.push(text); };

async function phone() {
  const context = await browser.newContext({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true });
  await context.addInitScript(() => {
    try { localStorage.lang ||= 'en'; } catch { /* a new tab's about:blank has no storage */ }
    const Real = Worker;
    window.Worker = class extends Real { constructor(...a) { super(...a); window.appWorker = this; } };
  });
  const watch = page => {
    page.on('pageerror', e => problems.push(`page error: ${e.message} ${e.stack?.split("\n").slice(1, 3).join(" ")} [${page.frames().map(f => f.url().replace(origin, "")).join(",")}]`));
    page.on('console', m => { if (m.type() === 'error' || /Content Security Policy/.test(m.text())) problems.push(`console: ${m.text()}`); });
    page.on('requestfailed', r => problems.push(`request failed: ${r.url().replace(origin, '')}`));
    page.on('response', r => { if (r.status() >= 400) problems.push(`${r.status()}: ${r.url().replace(origin, '')}`); });
  };
  context.on('page', watch);
  return context;
}

function screens(page) {
  const gate = page.frameLocator('#unlock');
  const app = page.frameLocator('#page');
  const ready = () => page.waitForFunction(() => {
    const s = document.getElementById('status').textContent;
    return /^(Failed|Something went wrong)/.test(s) || (!s && document.getElementById('page').dataset.url);
  }, null, { timeout: 60000 });
  const settled = async () => { await ready(); assert.equal(await page.textContent('#status'), ''); };
  const button = name => gate.getByRole('button', { name, exact: true });
  const unlock = async () => {
    await gate.locator('#open-passphrase input').fill(PASSPHRASE);
    await button('Unlock').click();
    await settled();
  };
  // A link of our own reaches any page; wait for the frame to be replaced before looking at it.
  const visit = async url => {
    await app.locator('body').evaluate((body, url) => {
      body.dataset.old = '1';
      body.insertAdjacentHTML('beforeend', `<a id="go" href="${url}">go</a>`);
      body.querySelector('#go').click();
    }, url);
    await page.waitForFunction(() => /^(Failed|Something went wrong)/.test(document.getElementById('status').textContent)
      || (!document.getElementById('status').textContent && !document.getElementById('page').contentDocument?.body?.dataset.old
        && document.getElementById('page').contentDocument?.querySelector('main')), null, { timeout: 60000 });
  };
  const post = (url, fields) => app.locator('body').evaluate((body, [url, fields]) =>
    fetch(url, { method: 'POST', body: new URLSearchParams(fields) }).then(r => r.status), [url, fields]);
  const text = url => app.locator('body').evaluate((body, url) => fetch(url).then(r => r.text()), url);
  const python = code => page.evaluate(code => new Promise(resolve => {
    const done = ({ data }) => { if (data.id === 'check') { window.appWorker.removeEventListener('message', done); resolve(data.error || ''); } };
    window.appWorker.addEventListener('message', done);
    window.appWorker.postMessage({ id: 'check', check: code });
  }), code);
  const shot = name => SHOTS && page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
  const language = lang => page.evaluate(lang => { localStorage.lang = lang; dispatchEvent(new Event('storage')); }, lang);
  // A screenshot in both languages; the Hebrew must have no English left in `selector`.
  const bilingual = async (name, selector) => {
    await shot(`${name}-en`);
    await language('he');
    assert.doesNotMatch((await page.textContent(selector)).replaceAll('Alloc', ''), /[A-Za-z]/, `${name} in Hebrew`);
    await shot(`${name}-he`);
    await language('en');
  };
  return { gate, app, ready, settled, button, unlock, visit, post, text, python, shot, bilingual };
}

try {
  const backup = await demoBackup();
  await sleep(500);
  browser = await chromium.launch();

  // 1. Nothing to first approved month, then offline.
  {
    const context = await phone();
    const page = await context.newPage();
    const { gate, app, settled, button, unlock, visit, post, text, shot } = screens(page);
    const began = Date.now();
    await page.goto(origin);
    await gate.locator('#new-passphrase').waitFor();
    console.log(`time first load to the first screen: ${Date.now() - began} ms`);
    await page.evaluate(() => navigator.serviceWorker.ready);
    console.log(`time until it is kept for offline use: ${Date.now() - began} ms`);
    await gate.locator('#new-passphrase [name="passphrase"]').fill(PASSPHRASE);
    await gate.locator('#new-passphrase [name="again"]').fill(PASSPHRASE);
    await button('Continue').click();
    await settled();
    await app.getByRole('button', { name: /Skip setup/ }).click();
    await settled();
    assert.equal(await post('/accounts', { name: 'Zebra cash', bucket: 'emergency', balance: '1,000' }), 200);
    assert.equal(await post('/goals', { name: 'Zebra goal', target_amount: '12,345', bucket: 'long_term' }), 200);
    const month = new Date().toLocaleDateString('sv').slice(0, 7);
    await visit(`/session/${month}?step=amount`);
    await app.locator('#savings_amount').fill('5,000');
    await app.locator('#savings_amount').press('Enter');
    await settled();
    const sure = app.getByRole('button', { name: "Yes, it's right" });
    if (await sure.count()) { await sure.click(); await settled(); }
    await app.locator('form[action$="/plan"] button.primary').first().click();  // the split
    await settled();
    await visit(`/session/${month}?step=approve`);
    await app.locator(`form[action="/session/${month}/approve"] button`).click();
    await settled();
    const approved = () => text(`/session/${month}?step=approve`).then(t => !t.includes(`action="/session/${month}/approve"`));
    await visit('/');
    assert(await approved(), 'the month is approved');
    await page.reload();
    await unlock();
    assert(await approved() && (await text('/goals')).includes('Zebra goal'));
    await shot('first-month');
    console.log('OK first visit to an approved month, still there after a reload');

    await context.setOffline(true);
    await page.reload();
    await unlock();
    assert.equal(await post('/goals', { name: 'Offline goal', target_amount: '100', bucket: 'long_term' }), 200);
    await page.reload();
    await unlock();
    assert((await text('/goals')).includes('Offline goal'));
    for (const url of PAGES) await visit(url);
    assert.equal(await page.textContent('#status'), '');
    console.log('OK with the network off: opens, saves, keeps it, and every main page opens');
    await context.setOffline(false);

    const second = await context.newPage();
    await second.goto(origin);
    await second.locator('#status').filter({ hasText: 'open in another tab' }).waitFor();
    assert.equal(await second.locator('#unlock').count(), 0);
    await page.close();
    await second.frameLocator('#unlock').locator('#open-passphrase').waitFor();
    console.log('OK a second tab waits, and takes over when the first one closes');
    await context.close();
  }

  // 2. Demo data through a restore, then every page.
  const context = await phone();
  let page = await context.newPage();
  let s = screens(page);
  await page.goto(origin);
  await s.button('Start from a backup file').click();
  await s.gate.locator('#backup-file').setInputFiles({ name: 'demo.alloc', mimeType: 'application/octet-stream', buffer: Buffer.from(backup) });
  await s.unlock();
  await page.reload();
  let began = Date.now();
  await s.unlock();
  console.log(`time unlock to the Overview (demo data): ${Date.now() - began} ms`);
  assert((await s.text('/goals')).includes('Demo Holiday'));
  console.log('OK the demo data restores into an empty browser');

  // Back goes to the screen before, still unlocked. Real taps: Funds, More, Accounts, a fund, Back.
  const entries = [];  // what the browser's history was given, and the address it showed meanwhile
  const step = () => page.evaluate(() => history.state);
  const shows = async url => {
    await page.waitForFunction(url => document.getElementById('page')?.dataset.url === url
      && !document.getElementById('status').textContent, url);
    entries.push([await step(), page.url()]);
  };
  const tap = async (link, url) => { await s.app.locator(link).first().click(); await shows(url); };
  const back = async url => { await page.goBack(); await shows(url); };
  await tap('.tabbar a[href="/funds"]', '/funds');
  await tap('.tabbar a[href="/more"]', '/more');
  await tap('main a[href="/accounts"]', '/accounts');
  const fund = await s.app.locator('.lines a.plain').first().getAttribute('href');
  await tap(`a[href="${fund}"]`, fund);
  await page.goBack();
  assert.equal(page.url(), `${origin}/`, 'Back stays in the app');
  await shows('/accounts');
  assert.equal(await page.locator('#unlock').count(), 0, 'Back leaves it unlocked');
  await s.app.locator('.wallet-hero').waitFor();
  console.log('OK Back from a fund shows Accounts, still unlocked');

  // Saves the fund's name by tapping through its Name line; returns the form's address and fields.
  const rename = async value => {
    const line = s.app.locator('details.line').filter({ has: s.app.locator('summary', { hasText: 'Name' }) }).first();
    await line.locator('summary').click();
    await line.locator('input:not([type="hidden"])').fill(value);
    const sent = await line.locator('form').evaluate(f => [f.getAttribute('action'), Object.fromEntries(new FormData(f))]);
    await line.getByRole('button', { name: 'Save' }).click();
    await shows(`${fund}?saved=1`);
    return sent;
  };
  const named = () => s.app.locator('h1.fund-name').textContent();
  await tap(`a[href="${fund}"]`, fund);
  const [action, fields] = await rename('Saved once');
  const key = Object.keys(fields).find(k => fields[k] === 'Saved once');
  assert.equal(await s.post(action, { ...fields, [key]: 'Changed since' }), 200);
  await back(fund);
  assert.equal(await named(), 'Changed since', 'Back does not send the form again');
  // A form answered by an error page, at an address that only takes forms.
  const refused = async () => {
    await s.app.locator('main').evaluate(main => main.insertAdjacentHTML('beforeend',
      '<form method="post" action="/accounts/999999/set"><input type="hidden" name="field" value="name"><button id="bad">bad</button></form>'));
    await tap('#bad', '/accounts/999999/set');
  };
  await refused();
  await back(fund);
  await refused();
  await tap('.tabbar a[href="/goals"]', '/goals');
  await back(fund);  // the error page's own entry
  console.log('OK Back after a save or an error page shows the form\'s screen, and nothing is sent twice');

  await tap('.tabbar a[href="/more"]', '/more');
  await tap('main a[href="/accounts"]', '/accounts');
  const list = await step();
  await tap(`a[href="${fund}"]`, fund);
  await rename('Saved again');
  await s.app.locator('.back-link').evaluate(a => { a.click(); a.click(); });  // a double tap
  await shows('/accounts');
  assert.equal(await step(), list, 'the back link goes back to the entry the fund was opened from');
  await back('/more');
  console.log('OK a fund\'s back link goes back, and the next Back does not reopen the fund');

  await tap('main a[href="/settings"]', '/settings');
  await s.app.locator('body').evaluate(body => { body.dataset.kept = '1'; });
  const overlay = page.locator('#unlock');
  const security = async () => {
    await s.app.locator('main a[href="/security"]').click();
    await s.gate.locator('#open .close').waitFor();
  };
  await security();
  await page.goBack();
  await overlay.waitFor({ state: 'detached', timeout: 5000 });
  assert.equal(await page.getAttribute('#page', 'data-url'), '/settings');
  assert.equal(await s.app.locator('body').getAttribute('data-kept'), '1', 'the screen under Security stays as it was');
  await security();
  await page.evaluate(() => {  // a double tap, from outside the frame it closes
    const close = document.getElementById('unlock').contentDocument.querySelector('#open .close');
    close.click();
    close.click();
  });
  await overlay.waitFor({ state: 'detached', timeout: 5000 });
  await page.goBack();
  await page.waitForFunction(() => document.getElementById('page').dataset.url === '/more', null, { timeout: 5000 });
  assert.equal(await overlay.count(), 0, 'closing Security leaves no entry behind');
  console.log('OK Security closes with Back and with its own button');

  // The taps' messages wait on the page's side, so the next tap or Back always comes before the answer.
  const hold = () => page.evaluate(() => {
    const worker = window.appWorker, send = worker.postMessage;
    window.held = [];
    worker.postMessage = message => window.held.push(message);
    window.release = () => { worker.postMessage = send; window.held.forEach(message => worker.postMessage(message)); };
  });
  const asked = method => page.waitForFunction(method => window.held.some(m => m.method === method), method);
  const release = () => page.evaluate(() => window.release());
  // Answers the held save as the worker does when it can't be done: a sentence, and no new screen.
  const refuse = text => page.evaluate(text => {
    const { id } = window.held.find(m => m.method === 'POST');
    window.held = [];
    window.release();
    window.appWorker.onmessage({ data: { id, error: text, plain: true } });
  }, text);
  // A save tapped on the page shown, then Back before its answer: that Back is undone.
  const saveThenBack = async save => {
    await hold();
    await save.click();
    await asked('POST');
    const at = await step();
    await page.goBack();
    await page.waitForFunction(at => history.state === at, at, { timeout: 5000 });
  };
  const inject = () => s.app.locator('main').evaluate(main => main.insertAdjacentHTML('beforeend',
    '<form method="post" action="/goals"><button id="bad">bad</button></form>'));
  const state = async () => [await page.getAttribute('#page', 'data-url'), await page.textContent('#status'), await overlay.count()];

  await tap('.tabbar a[href="/more"]', '/more');
  await tap('main a[href="/settings"]', '/settings');
  const under = await step();
  await hold();
  await s.app.locator('.tabbar a[href="/goals"]').click();
  await security();  // loaded, so closing it below cuts no request short
  await release();
  await s.python('1');  // answered after the Goals screen was
  assert.deepEqual([...await state(), await step()], ['/settings', '', 1, under + 1],
    'a screen on its way does not arrive under Security');
  await back('/settings');
  console.log('OK Security drops the screen still on its way');

  await tap('.tabbar a[href="/more"]', '/more');
  await tap('.tabbar a[href="/goals"]', '/goals');
  await inject();
  await saveThenBack(s.app.locator('#bad'));
  const CRASH = 'Something went wrong. Your saved data is safe. Go back and try again.';
  await refuse(CRASH);
  assert.deepEqual(await state(), ['/goals', CRASH, 0]);
  await back('/more');
  assert.equal(page.url(), `${origin}/`);
  console.log('OK Back during a save that fails, then Back again, shows the screen before the form');

  await tap('main a[href="/settings"]', '/settings');
  await inject();
  await hold();
  await s.app.locator('#bad').click();
  await asked('POST');
  await s.app.locator('main a[href="/security"]').click();
  assert.equal(await overlay.count(), 0, 'Security waits for the save');
  await refuse('Refused for the check');
  assert.deepEqual(await state(), ['/settings', 'Refused for the check', 0]);
  const settingsStep = await step();
  await security();
  await s.gate.locator('#open .close').click();
  await page.waitForFunction(at => history.state === at, settingsStep);
  console.log('OK Security tapped during a save waits, and the refusal shows');

  await tap('.tabbar a[href="/more"]', '/more');
  await tap('main a[href="/accounts"]', '/accounts');
  await tap(`a[href="${fund}"]`, fund);
  const line = s.app.locator('details.line').filter({ has: s.app.locator('summary', { hasText: 'Name' }) }).first();
  const fill = async value => {
    await line.locator('summary').click();
    await line.locator('input:not([type="hidden"])').fill(value);
    return line.getByRole('button', { name: 'Save' });
  };
  await page.evaluate(() => {
    const send = window.appWorker.postMessage.bind(window.appWorker);
    window.posts = 0;
    window.appWorker.postMessage = message => { if (message.method === 'POST') window.posts++; send(message); };
  });
  await saveThenBack(await fill('Held once'));
  await release();
  await shows(`${fund}?saved=1`);
  assert.equal(await named(), 'Held once');
  assert.equal(await page.evaluate(() => window.posts), 1, 'sent once');
  await back(fund);
  // Again, from a saved fund page: the answer comes back to the address already shown.
  await rename('Held twice');
  await saveThenBack(await fill('Held thrice'));
  await release();
  await shows(`${fund}?saved=1`);
  assert.equal(await named(), 'Held thrice');
  await back(fund);
  await back('/accounts');
  await back('/more');
  console.log('OK Back during a save shows its answer, and the next Back the form, then the screens before it');

  // The swipe, on a fund page: an Android phone swipes it here, an iPhone does that by itself.
  const cdp = await context.newCDPSession(page);
  const agent = userAgent => cdp.send('Network.setUserAgentOverride', { userAgent });
  const own = await page.evaluate(() => navigator.userAgent);
  const swipe = () => s.app.locator('main').evaluate(main => {
    const fire = (type, x) => main.dispatchEvent(new TouchEvent(type,
      { bubbles: true, touches: x === undefined ? [] : [new Touch({ identifier: 1, target: main, clientX: x, clientY: 300 })] }));
    fire('touchstart', 5);
    fire('touchmove', innerWidth / 2);
    const moved = main.style.transform;
    fire('touchend');
    return moved;
  });
  await tap('main a[href="/accounts"]', '/accounts');
  await agent('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148');
  await tap(`a[href="${fund}"]`, fund);
  let at = await step();
  assert.equal(await swipe(), '', 'on an iPhone the page leaves the swipe to the phone');
  assert.equal(await step(), at);
  await back('/accounts');
  await agent('Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Mobile Safari/537.36');
  await tap(`a[href="${fund}"]`, fund);
  at = await step();
  assert.notEqual(await swipe(), '', 'the page follows the finger');
  await shows('/accounts');
  assert.equal(await step(), at - 1, 'a swipe goes back one screen');
  await agent(own);
  console.log('OK the swipe goes back once, and does nothing on an iPhone');

  assert(entries.every(([n, url]) => (n === null || typeof n === 'number') && url === `${origin}/`),
    `the history holds only numbers and the address never changes: ${JSON.stringify(entries)}`);
  console.log(`OK ${entries.length} screens: history holds only numbers, the address never changes`);

  // Lock with several entries open: they are still the browser's, and show nothing.
  await tap(`a[href="${fund}"]`, fund);
  assert(await step() > 1);
  await s.app.locator('a[href="/lock"]').click();
  await s.gate.locator('#open-passphrase input').waitFor();
  await page.waitForFunction(() => history.state === null);
  await page.evaluate(() => { window.moves = []; addEventListener('popstate', () => moves.push(history.state)); });
  await page.goForward();
  await page.waitForFunction(() => window.moves.length === 2, null, { timeout: 5000 });  // forward, and straight back
  assert.equal(await page.evaluate(() => history.state), null);
  assert.equal(await overlay.count(), 1, 'Forward keeps the lock screen');
  assert.deepEqual(await page.evaluate(() => {
    const frame = document.getElementById('page');
    return [frame.dataset.url ?? null, frame.contentDocument.body.childElementCount, document.getElementById('status').textContent];
  }), [null, 0, ''], 'no screen shows behind the lock');
  await s.unlock();
  console.log('OK after a lock, Forward shows nothing and unlocking works');

  // Back after 15 idle minutes locks instead. In one go, so the timer's own check can't lock first.
  await tap('.tabbar a[href="/goals"]', '/goals');
  await page.evaluate(() => {
    const now = Date.now;
    Date.now = () => now() + 16 * 60 * 1000;
    history.back();
  });
  await s.gate.locator('#open-passphrase input').waitFor({ timeout: 5000 });
  await s.unlock();
  console.log('OK Back after 15 idle minutes shows the lock screen');

  // More entries than a browser keeps: after a reload the way back still ends at the oldest, where Back leaves.
  await page.evaluate(() => { for (let i = 0; i < 60; i++) history.pushState((history.state || 0) + 1, ''); });
  await page.reload();
  await s.unlock();
  const browsers = await context.newCDPSession(page);
  await page.goBack();
  for (const end = Date.now() + 5000; ;) {
    const { currentIndex } = await browsers.send('Page.getNavigationHistory');
    if (!currentIndex) break;
    assert(Date.now() < end, `one Back passes over every entry left from before, still at ${currentIndex}`);
    await sleep(50);
  }
  console.log('OK after a reload with more entries than the browser keeps, one Back passes over them all');
  await tap('.tabbar a[href="/goals"]', '/goals');
  await back('/');
  console.log('OK from the oldest entry kept, a link and Back return to it');

  const wide = new Set(), failed = new Set(), times = {};
  for (const [lang, theme] of [['en', 'dark'], ['en', 'light'], ['he', 'dark'], ['he', 'light']]) {
    await page.evaluate(theme => { localStorage['fd-theme'] = theme; }, theme);
    await s.post('/settings/language', { language: lang });
    for (const url of PAGES) {
      began = Date.now();
      await s.visit(url);
      (times[url] ||= []).push(Date.now() - began);
      if (await page.textContent('#status')) failed.add(`${url} ${lang}`);
      const over = await s.app.locator('html').evaluate(html => html.scrollWidth - html.clientWidth);
      if (over > 0) wide.add(`${url} ${lang} ${theme}: ${over}px`);
      assert.deepEqual(await s.app.locator('html').evaluate(h => [h.lang, h.dir, h.dataset.theme]),
        [lang, lang === 'he' ? 'rtl' : 'ltr', theme], url);
      await s.shot(`${url === '/' ? 'overview' : url.slice(1)}-${lang}-${theme}`);
    }
  }
  console.log(`time per page, slowest of 4, ms: ${PAGES.map(url => `${url} ${Math.max(...times[url])}`).join(', ')}`);
  check(!failed.size, `every main page opens ${[...failed]}`);
  check(!wide.size, `no sideways scrolling ${[...wide].join('; ')}`);
  check(!problems.length, `no console errors, failed requests or CSP errors ${[...new Set(problems)].join('; ')}`);
  await s.post('/settings/language', { language: 'en' });
  await s.visit('/');  // the unlock screen takes the language of the last page shown

  // 3. The page closed at different moments of a save: it opens again, and the save is all there or not at all.
  const kept = [];
  for (const [i, delay] of [0, 10, 25, 50, 100, 250].entries()) {
    await s.app.locator('body').evaluate((body, name) => {
      fetch('/goals', { method: 'POST', body: new URLSearchParams({ name, target_amount: '100', bucket: 'long_term' }) }).catch(() => {});
    }, `Cut ${i}`);
    await sleep(delay);
    await page.close();
    page = await context.newPage();
    s = screens(page);
    await page.goto(origin);
    await s.unlock();
    const goals = await s.text('/goals');
    assert(goals.includes('Demo Holiday'));
    kept.push(goals.includes(`Cut ${i}`) ? 'saved' : 'not saved');
  }
  console.log(`OK closed during a save, the file always opens (${kept.join(', ')})`);

  // 4. A crash inside the app.
  await s.visit('/');
  assert.equal(await s.python('conn.execute("ALTER TABLE goals RENAME TO goals_away")'), '');
  await s.visit('/goals');
  const shown = await page.textContent('#status');
  const box = await page.locator('#status').boundingBox();
  console.log(`crash text: ${shown.length} characters, box ${Math.round(box.height)}px of 812`);
  check(shown === 'Something went wrong. Your saved data is safe. Go back and try again.', 'a crash shows the plain message');
  check(box.height < 406, 'a crash message leaves the screen usable');
  await s.bilingual('crash', '#status');
  await s.app.locator('.tabbar a[href="/funds"]').click();  // a real tap, in the frame that is still there
  await s.settled();
  assert.equal(await page.getAttribute('#page', 'data-url'), '/funds');
  console.log('OK another page opens after a crash');
  assert.equal(await s.python('conn.execute("ALTER TABLE goals_away RENAME TO goals")'), '');
  await page.reload();
  await s.unlock();
  const goals = await s.text('/goals');
  assert(goals.includes('Demo Holiday'));
  console.log('OK after a reload the data is all there');

  // 5. A start that fails: the data stays as it is, and its backup can still be downloaded.
  const stored = () => page.evaluate(async () => {
    const dir = await navigator.storage.getDirectory();
    return String(new Uint8Array(await (await (await dir.getFileHandle('alloc.db.enc')).getFile()).arrayBuffer()));
  });
  const before = await stored();
  await page.evaluate(async () => (await navigator.storage.getDirectory()).getFileHandle('break-start', { create: true }));
  await page.reload();
  await s.gate.locator('#open-passphrase input').fill(PASSPHRASE);
  await s.button('Unlock').click();
  await page.locator('#alert').waitFor({ timeout: 60000 });
  assert.match(await page.textContent('#alert p'), /^Alloc couldn't open your data\./);
  assert.equal(await page.textContent('#status'), '');
  await s.bilingual('stuck', '#alert');
  await page.locator('#alert button').click();
  await s.gate.locator('#open-passphrase input').fill(PASSPHRASE);
  await s.button('Unlock').click();
  const [download] = await Promise.all([page.waitForEvent('download'), s.button('Download backup').click()]);
  const rescued = fs.readFileSync(await download.path());
  await s.button('Back').click();
  assert(await page.locator('#alert').isVisible(), 'the way to the backup stays');
  assert.equal(await stored(), before, 'nothing wrote over the saved file');
  console.log('OK a failed start says so, and the backup downloads with the saved file untouched');

  const clean = await phone();
  const fresh = await clean.newPage();
  const f = screens(fresh);
  await fresh.goto(origin);
  await f.button('Start from a backup file').click();
  await f.gate.locator('#backup-file').setInputFiles({ name: 'rescued.alloc', mimeType: 'application/octet-stream', buffer: rescued });
  await f.unlock();
  const names = html => html.match(/Demo [A-Za-z ]+|Cut \d/g).sort();
  assert.deepEqual(names(await f.text('/goals')), names(goals));
  console.log('OK that backup restores into a clean browser with the data intact');
  await clean.close();
  await context.close();
  if (found.length) process.exitCode = 1;
} finally {
  await browser?.close();
  server.kill();
  fs.rmSync(tmp, { recursive: true, force: true });
}
