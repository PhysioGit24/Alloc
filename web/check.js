// Usage: python web/build.py, (cd web && npm install) once, then: node web/check.js
const assert = require('assert');
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');

const PASSPHRASE = 'correct horse battery';
const NEXT = 'staple under the zebra';
// The checks below read English; the first visit is checked on its own.
const english = () => { localStorage.lang ||= 'en'; };

const freePort = () => new Promise(resolve => {
  const s = net.createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)); });
});

(async () => {
  const port = await freePort();
  // A copy of the build, so the update check below can change it.
  const site = fs.mkdtempSync(path.join(os.tmpdir(), 'alloc-check-'));
  fs.cpSync(`${__dirname}/dist`, site, { recursive: true });
  // Only in this copy: a switch that makes saving fail ('full'), fail after a moment ('slow') or never answer ('hang').
  const storeJs = path.join(site, 'store.js');
  fs.writeFileSync(storeJs, fs.readFileSync(storeJs, 'utf8').replace('export const save = async bytes => ',
    `let broken; new BroadcastChannel('check').onmessage = e => { broken = e.data; };
export const save = async bytes => broken === 'hang' ? new Promise(() => {}) : broken === 'slow' ? new Promise((_, no) => setTimeout(no, 1000, new Error('not enough space on the device'))) : broken ? Promise.reject(new Error('not enough space on the device')) : `));
  const server = spawn('python3', ['-u', '-m', 'http.server', String(port), '--bind', '127.0.0.1', '--directory', site], { stdio: ['ignore', 'ignore', 'pipe'] });
  let served = '';
  server.stderr.on('data', d => { served += d; });
  let browser;
  try {
    await new Promise(r => setTimeout(r, 1000));
    browser = await chromium.launch();
    const errors = [];
    // A fresh browser with a fingerprint reader; rpId can't be an IP address, so the address is localhost.
    const fresh = async hasPrf => {
      const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
      await context.addInitScript(english);
      const page = await context.newPage();
      page.on('pageerror', e => errors.push(e.message));
      page.on('console', m => { if (/Content Security Policy/.test(m.text())) errors.push(m.text()); });
      const cdp = await page.context().newCDPSession(page);
      await cdp.send('WebAuthn.enable');
      await cdp.send('WebAuthn.addVirtualAuthenticator', { options: { protocol: 'ctap2', ctap2Version: 'ctap2_1', transport: 'internal',
        hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true, hasPrf } });
      await page.clock.install();
      await page.goto(`http://localhost:${port}/`);
      return page;
    };
    const gate = page => page.frameLocator('#unlock');

    const button = (page, name) => gate(page).getByRole('button', { name, exact: true });
    const refused = (page, text) => gate(page).locator('#error').filter({ hasText: text }).waitFor({ timeout: 30000 });
    const type = async (page, passphrase) => {
      await gate(page).locator('#open-passphrase input').fill(passphrase);
      await button(page, 'Unlock').click();
    };
    const choose = async (page, form, passphrase, again, name) => {
      await gate(page).locator(`${form} [name="passphrase"]`).fill(passphrase);
      await gate(page).locator(`${form} [name="again"]`).fill(again);
      await button(page, name).click();
    };
    // A first visit is in Hebrew, right to left; the switch changes it without a reload.
    const first = await (await browser.newContext()).newPage();
    first.on('pageerror', e => errors.push(e.message));
    await first.goto(`http://localhost:${port}/`);
    const shows = async (lang, dir, heading) => {
      await gate(first).getByRole('heading', { name: heading }).waitFor();
      assert.deepStrictEqual(await gate(first).locator('html').evaluate(h => [h.lang, h.dir]), [lang, dir]);
      assert.strictEqual(await gate(first).locator(`[data-lang="${lang}"]`).getAttribute('aria-pressed'), 'true');
    };
    await shows('he', 'rtl', 'בחרו ביטוי סיסמה');
    first.on('console', m => { if (/Content Security Policy/.test(m.text())) errors.push(m.text()); });
    // The legal pages open from the first screen, offline too, and lead back to it.
    const legal = async () => {
      await gate(first).locator('.legal a[lang="he"]').click();
      await first.getByRole('heading', { level: 1, name: 'פרטיות, תנאים ונגישות' }).waitFor();
      await first.getByRole('link', { name: 'חזרה ל־Alloc' }).first().click();
      await shows('he', 'rtl', 'בחרו ביטוי סיסמה');
    };
    await legal();
    await first.evaluate(() => navigator.serviceWorker.ready);
    await first.context().setOffline(true);
    await legal();
    await first.context().setOffline(false);
    console.log('OK the legal pages open from the first screen, offline too');
    await gate(first).locator('[data-lang="en"]').click();
    await shows('en', 'ltr', 'Choose a passphrase');
    await first.waitForFunction(() => document.documentElement.lang === 'en');
    await gate(first).locator('[data-lang="he"]').click();
    await shows('he', 'rtl', 'בחרו ביטוי סיסמה');
    await choose(first, '#new-passphrase', PASSPHRASE, PASSPHRASE, 'המשך');
    await first.locator('#unlock').waitFor({ state: 'detached', timeout: 90000 });
    await first.reload();
    await gate(first).locator('#open-passphrase').waitFor();
    assert(!await gate(first).locator('[data-lang="en"]').isVisible());
    await first.context().close();
    console.log('OK Hebrew on a first visit, and the switch changes it, only before there is an account');

    /** First start up to the unlocked app; with or without a passkey that works. */
    const setUp = async (page, hasPrf) => {
      await choose(page, '#new-passphrase', 'short', 'short', 'Continue');
      await refused(page, 'at least 10');
      await choose(page, '#new-passphrase', PASSPHRASE, PASSPHRASE + 'x', 'Continue');
      await refused(page, 'not the same');
      await choose(page, '#new-passphrase', PASSPHRASE, PASSPHRASE, 'Continue');
      await gate(page).locator('#new-passkey').waitFor();
      assert(!await gate(page).locator('.legal').isVisible());  // leaving here would restart setup
      await button(page, 'Use Face ID / fingerprint').click();
      if (!hasPrf) {
        await refused(page, "can't unlock Alloc");
        await button(page, 'Not now').click();
      }
    };

    const page = await fresh(true);
    const app = page.frameLocator('#page');
    const ready = () => page.waitForFunction(() => {
      const s = document.getElementById('status').textContent;
      return s.startsWith('Failed') || (!s && document.getElementById('page').dataset.url);
    }, null, { timeout: 90000 }).then(() => page.textContent('#status')).then(s => assert.strictEqual(s, ''));
    const click = async target => { await target.click(); await ready(); };
    const open = path => click(app.locator(`a[href="${path}"]:visible`).first());

    await setUp(page, true);
    await ready();  // an empty app starts in first-time setup
    await click(app.getByRole('button', { name: /Skip setup/ }));
    await open('/goals');
    const form = app.locator('form[action="/goals"]').filter({ has: app.getByRole('button', { name: 'Add goal' }) });
    await form.evaluate(f => { for (let d = f.closest('details'); d; d = d.parentElement.closest('details')) d.open = true; });
    await form.locator('input[name="name"]').fill('Zebra fund');
    await form.locator('input[name="target_amount"]').fill('12,345');
    await click(form.getByRole('button', { name: 'Add goal' }));
    await app.getByText('Zebra fund').first().waitFor();
    console.log('OK goal saved and listed');

    // A link of our own, to reach any page of the app.
    const visitPage = async href => {
      await app.locator('body').evaluate((body, href) => {
        const a = Object.assign(body.ownerDocument.createElement('a'), { href: href });
        a.setAttribute('href', href);
        body.append(a);
        a.click();
      }, href);
      await ready();
    };
    const addFund = name => app.locator('body').evaluate((body, name) => fetch('/accounts',
      { method: 'POST', body: new URLSearchParams({ name, bucket: 'emergency', balance: '1,000' }) }).then(r => r.status), name);
    const month = new Date().toLocaleDateString('sv').slice(0, 7);
    await addFund('Cash');
    await visitPage(`/session/${month}?step=amount`);
    await app.locator('#savings_amount').fill('50,000');
    await app.locator('#savings_amount').press('Enter');
    await click(app.getByRole('button', { name: "Yes, it's right" }));
    await visitPage(`/session/${month}?step=amount`);
    assert.strictEqual((await app.locator('#savings_amount').inputValue()).replace(/,/g, ''), '50000');
    console.log('OK an unusual amount asks first, then is saved');

    const stored = name => page.evaluate(async name => {
      const dir = await navigator.storage.getDirectory();
      const file = await (await dir.getFileHandle(name)).getFile();
      return Array.from(new Uint8Array(await file.arrayBuffer()), b => String.fromCharCode(b)).join('');
    }, name);
    const reloadToGoals = async () => {
      await page.reload();
      await button(page, 'Use Face ID / fingerprint').click();
      await ready();
      await open('/goals');
      await app.getByText('Zebra fund').first().waitFor();
    };
    await reloadToGoals();
    console.log('OK goal still there after a reload');

    await page.evaluate(() => navigator.serviceWorker.ready);
    await page.context().setOffline(true);
    served = '';
    await reloadToGoals();
    // Closing a sheet, and a script sending the frame somewhere, with no network.
    await visitPage(`/session/${month}?step=approve`);
    await app.locator('.sheet').press('Escape');
    await app.locator('.sheet').waitFor({ state: 'detached' });
    await ready();
    assert.match(await page.getAttribute('#page', 'data-url'), /step=(buy|split)/);
    await app.locator('body').evaluate(() => { location.href = '/nowhere'; });
    await page.waitForFunction(() => document.getElementById('page').dataset.url === '/');
    await ready();
    assert(!/GET (?!\/sw\.js )/.test(served), served);  // nothing but the browser's own update check
    await page.context().setOffline(false);
    console.log('OK opens and unlocks with the network off');

    const saved = await stored('alloc.db.enc');
    assert(saved.length > 1000 && saved.charCodeAt(0) === 1);
    assert(!saved.includes('Zebra') && !saved.includes('SQLite format'));
    const keyFile = JSON.parse(await stored('alloc.keys.json'));
    assert.deepStrictEqual(Object.keys(keyFile).sort(), ['passkey', 'passphrase', 'version']);
    assert.strictEqual(keyFile.passphrase.iterations, 600000);
    console.log('OK saved file is encrypted');

    // A save cut off half-way: the temp file holds garbage, the real one was never touched.
    await page.evaluate(async () => {
      const dir = await navigator.storage.getDirectory();
      const out = await (await dir.getFileHandle('alloc.db.tmp', { create: true })).createWritable();
      await out.write('half a save');
      await out.close();
    });
    await reloadToGoals();
    console.log('OK a half-written save leaves the last good copy');

    // Backup: the reminder, the download, and starting another browser from the file.
    const due = app.locator('#backup-due');
    const overview = async () => { await app.locator('a[href="/"]').first().evaluate(a => a.click()); await ready(); };
    const age = (name, days) => page.evaluate(([name, days]) => { localStorage[name] = Date.now() - days * 86400000; }, [name, days]);
    await overview();
    assert.strictEqual(await due.count(), 0);
    await age('alloc-since', 31);  // never backed up
    await overview();
    await due.waitFor();
    await age('alloc-since', 0);
    await age('alloc-last-backup', 31);
    await overview();
    await due.getByRole('link', { name: 'Download a backup' }).click();
    await type(page, PASSPHRASE);
    const [saving] = await Promise.all([page.waitForEvent('download'), button(page, 'Download backup').click()]);
    assert.match(saving.suggestedFilename(), /^alloc-\d{4}-\d\d-\d\d\.alloc$/);
    const backup = fs.readFileSync(await saving.path(), 'utf8');
    assert(!backup.includes('Zebra') && !backup.includes('SQLite format'));
    const held = JSON.parse(backup);
    assert.deepStrictEqual(Object.keys(held.keys).sort(), ['passphrase', 'version']);
    const bytes = Buffer.from(held.db, 'base64');
    assert(!bytes.includes('Zebra') && !bytes.includes('SQLite format'));
    await button(page, 'Back').click();
    assert.strictEqual(await due.count(), 0);
    await overview();
    assert.strictEqual(await due.count(), 0);
    console.log('OK backup downloads with nothing readable; reminder shows after 30 days and not after a backup');

    const pick = (other, text) => gate(other).locator('#backup-file')
      .setInputFiles({ name: 'mine.alloc', mimeType: 'application/octet-stream', buffer: Buffer.from(text) });
    const files = p => p.evaluate(async () => {
      const names = [];
      for await (const name of (await navigator.storage.getDirectory()).keys()) names.push(name);
      return names;
    });
    // A database whose key file is gone.
    const orphaned = async () => {
      const other = await fresh(true);
      await gate(other).locator('#new-passphrase').waitFor();
      await other.evaluate(async () => {
        const dir = await navigator.storage.getDirectory();
        const out = await (await dir.getFileHandle('alloc.db.enc', { create: true })).createWritable();
        await out.write('no key opens this');
        await out.close();
      });
      await other.reload();
      await gate(other).getByRole('heading', { name: "Your data can't be opened" }).waitFor();
      return other;
    };
    const empty = await orphaned();
    empty.once('dialog', dialog => dialog.accept());
    await button(empty, 'Start fresh (deletes the unreadable data)').click();
    await gate(empty).locator('#new-passphrase').waitFor();
    assert.deepStrictEqual(await files(empty), []);
    await empty.context().close();
    console.log('OK data without keys can be deleted to start fresh');

    const restored = async (unlock, passkey, other, text = backup) => {
      const before = other ? ['alloc.db.enc'] : [];
      other ||= await fresh(true);
      await button(other, 'Start from a backup file').click();
      // Not a backup at all, one cut in half, and the computer version's database file.
      for (const bad of ['not a backup', text.slice(0, text.length / 2), 'SQLite format 3\0\x10\0\x02\x02']) {
        await gate(other).locator('#error').evaluate(e => { e.textContent = ''; });
        await pick(other, bad);
        await refused(other, 'not an Alloc backup file');
      }
      const damaged = Buffer.from(bytes);
      damaged[damaged.length - 1] ^= 1;
      await pick(other, JSON.stringify({ ...held, db: damaged.toString('base64') }));
      await type(other, PASSPHRASE);
      await refused(other, 'damaged');
      assert.deepStrictEqual(await files(other), before);
      await pick(other, text);
      await gate(other).locator('#open').waitFor();
      assert(!await gate(other).locator('.legal').isVisible());  // nor while a picked backup is being opened
      await unlock(other);
      await button(other, passkey ? 'Use Face ID / fingerprint' : 'Not now').click();
      const theirs = other.frameLocator('#page');
      await other.locator('#page[data-url]').waitFor({ timeout: 90000 });
      await theirs.locator('a[href="/goals"]:visible').first().click();
      await theirs.getByText('Zebra fund').first().waitFor();
      // As if the app was killed between saving the keys and renaming the database into place.
      await other.evaluate(async () => {
        const dir = await navigator.storage.getDirectory();
        await (await dir.getFileHandle('alloc.db.enc')).move('alloc.db.restore');
      });
      await other.reload();
      if (passkey) await button(other, 'Use Face ID / fingerprint').click();
      else await type(other, PASSPHRASE);
      await other.locator('#page[data-url]').waitFor({ timeout: 90000 });
      await theirs.locator('a[href="/goals"]:visible').first().click();
      await theirs.getByText('Zebra fund').first().waitFor();
      await other.context().close();
    };
    await restored(other => type(other, PASSPHRASE), false);
    // A backup from before the recovery words were dropped still restores; the entry is ignored.
    await restored(other => type(other, PASSPHRASE), true, undefined,
      JSON.stringify({ ...held, keys: { ...held.keys, recovery: { wrapped: 'old' } } }));
    await restored(other => type(other, PASSPHRASE), false, await orphaned());
    console.log('OK backup restores with the passphrase, older files too; bad files are refused');

    // The iPhone app shares the file, and only a share that went through counts.
    await age('alloc-last-backup', 31);
    await overview();
    await due.getByRole('link', { name: 'Download a backup' }).click();
    await type(page, PASSPHRASE);
    await gate(page).locator('body').evaluate(() => {
      let tries = 0;
      Object.defineProperties(navigator, { standalone: { value: true, configurable: true }, canShare: { value: () => true },
        share: { value: () => tries++ ? Promise.resolve() : Promise.reject(new DOMException('', 'AbortError')) } });
    });
    await button(page, 'Download backup').click();
    await refused(page, 'was not saved');
    assert(await page.evaluate(() => Date.now() - localStorage['alloc-last-backup'] > 30 * 86400000));
    await button(page, 'Download backup').click();
    await gate(page).getByText('Backup started.').waitFor();
    assert(await page.evaluate(() => Date.now() - localStorage['alloc-last-backup'] < 86400000));
    await button(page, 'Back').click();
    console.log('OK a cancelled share is not a backup');

    // The only upload form takes .xlsx, so a CSV must arrive and be turned down for what it is.
    await app.locator('a[href="/accounts"]').first().evaluate(a => a.click());
    await ready();
    await open('/accounts/import');
    await app.locator('input[name="transactions"]').setInputFiles({ name: 'small.csv', mimeType: 'text/csv', buffer: Buffer.from('a,b\n1,2\n') });
    await click(app.getByRole('button', { name: 'Preview' }));
    await app.getByText('This is not an Excel (.xlsx) file.').waitFor();
    console.log('OK file upload reached the app');

    // The app offers no download of its own yet; its manifest stands in for one.
    await app.locator('body').evaluate(body => body.insertAdjacentHTML('afterbegin', '<a id="dl" href="/manifest.json">Get</a>'));
    const [download] = await Promise.all([page.waitForEvent('download'), app.locator('#dl').click()]);
    assert.strictEqual(download.suggestedFilename(), 'manifest.json');
    assert(JSON.parse(fs.readFileSync(await download.path(), 'utf8')).start_url === '/');
    console.log('OK download');

    // The what-if sliders fetch() a fresh chart; only an answer from the app replaces the old one.
    await app.locator('a[href="/more"]').first().evaluate(a => { a.href = '/retirement'; a.click(); });
    await ready();
    await app.locator('#whatif-chart').evaluate(chart => chart.insertAdjacentHTML('beforeend', '<i id="stale"></i>'));
    await app.locator('input[name="rate"]').evaluate(el => { el.value = el.max; el.dispatchEvent(new Event('input', { bubbles: true })); });
    await app.locator('#stale').waitFor({ state: 'detached', timeout: 30000 });
    console.log('OK what-if update came through the worker');

    // Lock, then each way back in.
    const locked = () => gate(page).locator('#open-passphrase').waitFor({ timeout: 30000 });
    const lock = async () => { await app.locator('a[href="/lock"]').first().evaluate(a => a.click()); await locked(); };
    await lock();
    assert.strictEqual(await page.locator('#page').getAttribute('data-url'), null);
    await type(page, 'not the passphrase');
    await refused(page, 'That passphrase is not right.');
    await type(page, PASSPHRASE);
    await ready();
    console.log('OK lock, wrong passphrase refused, passphrase unlocks');
    await lock();
    await button(page, 'Use Face ID / fingerprint').click();
    await ready();
    console.log('OK passkey unlocks');

    await page.clock.fastForward('14:00');
    assert(await app.locator('a[href="/lock"]').count());
    await page.clock.fastForward('02:00');
    await locked();
    console.log('OK locks after 15 minutes without a tap');
    await button(page, 'Use Face ID / fingerprint').click();
    await ready();

    // Settings: confirm, then change the passphrase and the passkey. The data file stays as it is.
    await app.locator('a[href="/more"]').first().evaluate(a => { a.href = '/settings'; a.click(); });
    await ready();
    // The legal page shows inside the unlocked app, and its Back link returns to the Overview.
    await click(app.locator('a[href="/static/legal/en.html"]'));
    await app.getByRole('heading', { level: 1, name: 'Privacy, terms and accessibility' }).waitFor();
    await click(app.getByRole('link', { name: 'Back to Alloc' }).first());
    assert.strictEqual(await page.getAttribute('#page', 'data-url'), '/');
    console.log('OK the legal page opens from Settings and leads back');
    await app.locator('a[href="/more"]').first().evaluate(a => { a.href = '/settings'; a.click(); });
    await ready();
    await app.locator('a[href="/security"]').waitFor();
    assert.strictEqual(await app.locator('#backups').count(), 0);  // the computer's card; the phone has its own backup file
    await app.locator('a[href="/security"]').click();
    await type(page, PASSPHRASE);
    await gate(page).locator('#settings').waitFor();
    assert.strictEqual(await gate(page).locator('.legal').count(), 0);
    await choose(page, '#change-passphrase', NEXT, NEXT, 'Change passphrase');
    await gate(page).getByText('Passphrase changed.').waitFor();
    const data = await stored('alloc.db.enc');
    await button(page, 'Set up a new passkey').click();
    await gate(page).getByText('New passkey saved.').waitFor();
    const changed = JSON.parse(await stored('alloc.keys.json'));
    assert.notStrictEqual(changed.passkey.id, keyFile.passkey.id);
    assert.strictEqual(await stored('alloc.db.enc'), data);
    await button(page, 'Back').click();
    await lock();
    await type(page, PASSPHRASE);
    await refused(page, 'That passphrase is not right.');
    await type(page, NEXT);
    await ready();
    await lock();
    await button(page, 'Use Face ID / fingerprint').click();
    await ready();
    console.log('OK new passphrase and passkey unlock, old passphrase refused');

    await lock();
    for (let i = 0; i < 5; i++) {
      await type(page, 'not the passphrase');
      await refused(page, 'That passphrase is not right.');
    }
    await type(page, NEXT);
    await refused(page, 'Too many wrong tries.');
    await page.clock.fastForward('00:06');
    await type(page, NEXT);
    await ready();
    console.log('OK five wrong passphrases start a delay');

    // Saving fails: a banner, and locking keeps the screen until the person says otherwise.
    const breakSaving = how => page.evaluate(how => new Promise(r => { new BroadcastChannel('check').postMessage(how); setTimeout(r, 300); }), how);
    const banner = page.locator('#alert');
    const tapLock = () => app.locator('a[href="/lock"]').first().evaluate(a => a.click());
    await breakSaving('full');
    await addFund('Jar');
    await banner.filter({ hasText: "Couldn't save on this phone: not enough space" }).waitFor();
    await tapLock();
    await new Promise(r => setTimeout(r, 1000));
    assert(await page.locator('#page').isVisible() && await page.getAttribute('#page', 'data-url'));
    // A Back while that lock is under way: the entry it lands on then stands for the screen still shown.
    const onScreen = url => page.waitForFunction(url => document.getElementById('page').dataset.url === url, url);
    const tapTo = async url => { await app.locator(`.tabbar a[href="${url}"]`).evaluate(a => a.click()); await onScreen(url); };
    await tapTo('/goals');
    await tapTo('/funds');
    await breakSaving('slow');  // so the Back arrives before the lock has failed
    await page.evaluate(() => {
      document.getElementById('page').contentDocument.querySelector('a[href="/lock"]').click();
      history.back();
    });
    await page.locator('#page').waitFor();  // hidden while locking, back when it failed
    await tapTo('/more');
    await page.goBack();
    await onScreen('/funds');
    await breakSaving('');
    await tapLock();  // saving is tried again first
    await locked();
    await type(page, NEXT);
    await ready();
    assert(await app.locator('body').evaluate(() => fetch('/accounts/goal/emergency').then(r => r.text()).then(t => t.includes('Jar'))));
    await breakSaving('full');
    await addFund('Sock');
    await banner.getByRole('button', { name: 'Lock without saving' }).click();
    await locked();
    await type(page, NEXT);
    await ready();
    console.log('OK a failed save shows a banner and is not thrown away by locking');

    await breakSaving('hang');
    await app.locator('body').evaluate(() => { fetch('/accounts', { method: 'POST', body: new URLSearchParams({ name: 'Box', bucket: 'emergency', balance: '1' }) }).catch(() => {}); });
    await new Promise(r => setTimeout(r, 1000));
    await page.clock.fastForward('01:31');
    await banner.filter({ hasText: 'Alloc stopped.' }).waitFor();
    await banner.getByRole('button', { name: 'Reload' }).click();
    await type(page, NEXT);
    await ready();
    console.log('OK an app that stops answering offers a reload');

    // A new build: the open screen keeps the old files, the next open has the new ones, the data stays.
    const sw = path.join(site, 'sw.js');
    fs.writeFileSync(sw, fs.readFileSync(sw, 'utf8').replace(/VERSION = '\w+'/, "VERSION = 'newer'"));
    fs.appendFileSync(path.join(site, 'index.css'), '\n/* newer build */\n');
    const css = p => p.evaluate(() => fetch('index.css').then(r => r.text()));
    await page.evaluate(async () => {
      const registration = await navigator.serviceWorker.ready;
      await registration.update();
      while (!registration.waiting) await new Promise(r => requestAnimationFrame(r));
    });
    assert(!(await css(page)).includes('newer build'));
    const context = page.context();
    await page.close();
    const next = await context.newPage();
    await next.goto(`http://localhost:${port}/`);
    await next.waitForFunction(async () => String(await caches.keys()) === 'alloc-newer');
    assert((await css(next)).includes('newer build'));
    await type(next, NEXT);
    await next.locator('#page[data-url]').waitFor({ timeout: 90000 });
    console.log('OK a new version replaces the cached files on the next open');
    await context.close();

    const visit = async (userAgent, script) => {
      const context = await browser.newContext({ userAgent });
      await context.addInitScript(english);
      if (script) await context.addInitScript(script);
      const page = await context.newPage();
      page.on('pageerror', e => errors.push(e.message));
      await page.goto(`http://localhost:${port}/`);
      return page;
    };
    const iphone = os => `Mozilla/5.0 (iPhone; CPU iPhone OS ${os} like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/${os.replace('_', '.')} Mobile/15E148 Safari/604.1`;
    for (const userAgent of [iphone('16_3'),
      'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.3 Safari/605.1.15',
      'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/111.0.0.0 Mobile Safari/537.36',
      'Mozilla/5.0 (Android 10; Mobile; rv:113.0) Gecko/113.0 Firefox/113.0']) {
      const old = await visit(userAgent);
      await old.getByRole('heading', { name: 'Please update your browser' }).waitFor();
      await old.context().close();
    }
    console.log('OK old browsers see the update page');

    const safari = await visit(iphone('18_0'));
    await gate(safari).getByRole('heading', { name: 'Add Alloc to your Home Screen' }).waitFor();
    assert(!await gate(safari).locator('#new-passphrase').isVisible());
    await button(safari, 'Continue anyway').click();
    assert(await gate(safari).locator('#home-warning').isVisible());
    assert.deepStrictEqual(await safari.evaluate(async () => {
      const names = [];
      for await (const name of (await navigator.storage.getDirectory()).keys()) names.push(name);
      return names;
    }), []);
    await button(safari, 'I understand, continue in the browser').click();
    await gate(safari).locator('#new-passphrase').waitFor();
    await safari.context().close();
    const installed = await visit(iphone('18_0'), () => Object.defineProperty(Navigator.prototype, 'standalone', { get: () => true }));
    await gate(installed).locator('#new-passphrase').waitFor();
    await installed.context().close();
    console.log('OK iPhone Safari is asked to add to the Home Screen first');

    const plain = await fresh(false);
    await setUp(plain, false);
    await plain.locator('#unlock').waitFor({ state: 'detached', timeout: 90000 });
    await plain.reload();
    await gate(plain).locator('#open-passphrase').waitFor();
    assert(!await button(plain, 'Use Face ID / fingerprint').isVisible());
    await type(plain, PASSPHRASE);
    await plain.locator('#page[data-url]').waitFor({ timeout: 90000 });
    console.log('OK without PRF only the passphrase is offered');

    assert.deepStrictEqual(errors, []);
    console.log('OK');
  } finally {
    if (browser) await browser.close();
    server.kill();
    fs.rmSync(site, { recursive: true, force: true });
  }
})().catch(e => { console.error(e.message); process.exit(1); });
