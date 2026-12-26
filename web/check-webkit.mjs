// The phone version's saving in Safari's engine, and in Chromium beside it.
// Usage: python web/build.py, (cd web && npm install && npx playwright install chromium webkit) once, then: node web/check-webkit.mjs
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { chromium, webkit } from 'playwright';

const WEB = import.meta.dirname;
const PASSPHRASE = 'correct horse battery';
const GOALS = ['Zebra fund', 'Yak fund'];
const SAVE_CUTS = 4;  // one write: open, write, before and after its rename
const RESTORE_CUTS = 10;  // two writes, then before and after the last rename

const temps = [], servers = [];
const temp = () => { const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'alloc-webkit-')); temps.push(dir); return dir; };
const freePort = () => new Promise(resolve => {
  const s = net.createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)); });
});
// localhost rather than an IP address, as in check.js.
async function serve(dir) {
  const port = await freePort();
  servers.push(spawn('python3', ['-m', 'http.server', String(port), '--bind', '127.0.0.1', '--directory', dir], { stdio: 'ignore' }));
  await new Promise(r => setTimeout(r, 1000));
  return `http://localhost:${port}/`;
}

/** Waits for the first of these to be true and gives its name; for things in different frames. */
async function first(checks, timeout = 90000) {
  for (const end = Date.now() + timeout; Date.now() < end; await new Promise(r => setTimeout(r, 100))) {
    for (const [name, check] of Object.entries(checks)) if (await check()) return name;
  }
  throw new Error(`none of these appeared: ${Object.keys(checks).join(', ')}`);
}

// Stops the worker's save at its Nth step (?at=N), then says so; the page kills the worker.
const CUT = `const at = Number(new URLSearchParams(self.location.search).get('at'));
let step = 0;
const cut = () => ++step === at && (postMessage({ cut: true }), true);
const never = new Promise(() => {});
const file = FileSystemFileHandle.prototype, access = FileSystemSyncAccessHandle.prototype;
const { createSyncAccessHandle, move } = file, { write } = access;
file.createSyncAccessHandle = function () { return cut() ? never : createSyncAccessHandle.call(this); };
access.write = function (data, options) {
  if (!cut()) return write.call(this, data, options);
  write.call(this, data.subarray(0, data.length >> 1), options);
  throw new Error('cut');
};
file.move = async function (...args) {
  if (cut()) return never;
  await move.apply(this, args);
  if (cut()) return never;
};
`;
// The real store.js, one call per message.
const PROBE = `import * as store from './store.js';
onmessage = async ({ data: { op, args } }) => {
  try {
    postMessage({ value: await store[op](...args) });
  } catch (e) {
    postMessage({ error: String(e) });
  }
};
`;

/** The folder for the cut-off points: the real store.js and worker.js, and no Python. */
function bareFolder() {
  const dir = temp();
  for (const name of ['store.js', 'worker.js', 'relay.js', 'keys.js', 'update.html', 'compat.js', 'words.js', 'static']) {
    fs.cpSync(`${WEB}/dist/${name}`, `${dir}/${name}`, { recursive: true });
  }
  fs.writeFileSync(`${dir}/cut.js`, CUT);
  fs.writeFileSync(`${dir}/probe.js`, PROBE);
  // Static imports run in order, so cut.js has patched before the real module loads.
  fs.writeFileSync(`${dir}/cut-probe.js`, "import './cut.js';\nimport './probe.js';\n");
  fs.writeFileSync(`${dir}/cut-worker.js`, "import './cut.js';\nimport './worker.js';\n");
  return dir;
}

/** Part A: the real screens, from setting up to a restore on a second phone. */
async function screens(profile, url, log) {
  const errors = [];
  let refills = 0;
  const fresh = async () => {
    const context = await profile();
    await context.addInitScript(() => { localStorage.lang ||= 'en'; });
    const page = await context.newPage();
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(url);
    return page;
  };
  const gate = page => page.frameLocator('#unlock');
  const button = (page, name) => gate(page).getByRole('button', { name, exact: true });
  const app = page => page.frameLocator('#page');
  const ready = page => page.waitForFunction(() => {
    const s = document.getElementById('status').textContent;
    return s.startsWith('Failed') || (!s && document.getElementById('page').dataset.url);
  }, null, { timeout: 90000 }).then(() => page.textContent('#status')).then(s => assert.equal(s, ''));
  const click = async (page, target) => { await target.click(); await ready(page); };
  // WebKit sometimes loses text typed right after a reload, so the typing alone is tried again.
  const type = async page => {
    await gate(page).locator('#open-passphrase').waitFor({ timeout: 30000 });
    await gate(page).locator('html').evaluate(() => document.readyState === 'complete'
      || new Promise(r => addEventListener('load', r, { once: true })));
    const box = gate(page).locator('#open-passphrase input');
    for (let attempt = 1; ; attempt++) {
      await box.fill(PASSPHRASE);
      if (await box.inputValue() === PASSPHRASE) break;
      assert(attempt < 3, 'the passphrase box lost its text 3 times in a row');
      refills++;
      log('the passphrase box lost its text; filling it again');
    }
    await button(page, 'Unlock').click();
  };
  /** Waits for the app, passing the passkey offer if there is one; fails with the unlock screen's own words. */
  const inside = async page => {
    const error = gate(page).locator('#error').filter({ hasText: /./ });
    const skip = button(page, 'Not now');
    const checks = {
      error: () => error.isVisible(),
      app: async () => await page.locator('#page[data-url]').count() > 0,
    };
    let got = await first({ offer: () => skip.isVisible(), ...checks });
    if (got === 'offer') {
      await skip.click();
      got = await first(checks);
    }
    if (got === 'error') assert.fail(await error.textContent());
    await ready(page);
  };
  const listed = async page => {
    await click(page, app(page).locator('a[href="/goals"]:visible').first());
    for (const goal of GOALS) await app(page).getByText(goal).first().waitFor();
  };
  const unlockAgain = async page => {
    await page.reload();
    await type(page);
    await inside(page);
    await listed(page);
  };

  const page = await fresh();
  await gate(page).locator('#new-passphrase [name="passphrase"]').fill(PASSPHRASE);
  await gate(page).locator('#new-passphrase [name="again"]').fill(PASSPHRASE);
  await button(page, 'Continue').click();
  await inside(page);
  await click(page, app(page).getByRole('button', { name: /Skip setup/ }));
  await click(page, app(page).locator('a[href="/goals"]:visible').first());
  const form = app(page).locator('form[action="/goals"]').filter({ has: app(page).getByRole('button', { name: 'Add goal', includeHidden: true }) });
  for (const goal of GOALS) {
    await form.evaluate(f => { for (let d = f.closest('details'); d; d = d.parentElement.closest('details')) d.open = true; });
    await form.locator('input[name="name"]').fill(goal);
    await form.locator('input[name="target_amount"]').fill('12,345');
    await click(page, form.getByRole('button', { name: 'Add goal' }));
    await app(page).getByText(goal).first().waitFor();
    assert(await page.locator('#alert').isHidden(), await page.textContent('#alert'));
  }
  await unlockAgain(page);
  log('OK set up, two saves, and both are there after a reload');

  await app(page).locator('a[href="/more"]').first().evaluate(a => { a.href = '/settings'; a.click(); });
  await ready(page);
  await app(page).locator('a[href="/security"]').click();
  await type(page);
  const [download] = await Promise.all([page.waitForEvent('download', { timeout: 30000 }), button(page, 'Download backup').click()]);
  const backup = await download.path();
  await gate(page).getByText('Backup started.').waitFor();  // the download left the page where it was

  const other = await fresh();
  await button(other, 'Start from a backup file').click();
  await gate(other).locator('#backup-file').setInputFiles(backup);
  await type(other);
  await inside(other);
  await listed(other);
  log('OK the backup file restores on a second phone');

  // As if the app was killed between saving the keys and renaming the database into place.
  await other.evaluate(async () => {
    const dir = await navigator.storage.getDirectory();
    await (await dir.getFileHandle('alloc.db.enc')).move(dir, 'alloc.db.restore');
  });
  await unlockAgain(other);
  const files = await other.evaluate(async () => {
    const names = [];
    for await (const name of (await navigator.storage.getDirectory()).keys()) names.push(name);
    return names;
  });
  assert(files.includes('alloc.db.enc') && !files.includes('alloc.db.restore'), String(files));
  log('OK a restore cut off before its rename is finished by the next unlock');
  assert.deepEqual(errors, []);
  log(`passphrase refills: ${refills}`);
}

/** Part B: a save and a restore stopped at every step, against the real store.js and worker.js. */
async function cutOffs(profile, url, log) {
  const page = await (await profile()).newPage();
  await page.goto(`${url}update.html`);
  await page.evaluate(() => {
    // One worker for several messages, since open() leaves the key behind for the next one.
    const talk = (script, messages) => new Promise((resolve, reject) => {
      const worker = new Worker(script, { type: 'module' });
      const end = (done, value) => { clearTimeout(late); worker.terminate(); done(value); };
      const late = setTimeout(end, 20000, reject, new Error(`no answer from ${script}`));
      const next = () => worker.postMessage(messages.shift());
      worker.onmessage = ({ data }) => {
        if (data.cut || data.error || !messages.length) return end(resolve, data);
        next();
      };
      worker.onerror = e => end(reject, new Error(e.message || `${script} failed`));
      next();
    });
    const calls = (script, list) => talk(script, list.map(([op, ...args]) => ({ op, args })));
    const check = (ok, text) => { if (!ok) throw new Error(text); };
    window.t = {
      check, calls,
      ask: (script, message) => talk(script, [message]),
      same: (a, b) => String(a) === String(b),
      newKey: () => crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']),
      // Uncut calls in one worker; gives the last one's answer.
      call: async (...list) => {
        const { value, error } = await calls('probe.js', list);
        check(!error, error);
        return value;
      },
    };
  });

  const save = await page.evaluate(async cuts => {
    const { call, calls, check, same, newKey } = window.t;
    const key = await newKey();
    const run = (...list) => call(['open', key], ...list);
    const [OLD, NEW, NEXT] = [1, 2, 3].map(fill => new Uint8Array(1000 + fill).fill(fill));
    let at = 1;
    for (; at <= cuts + 1; at++) {
      await run(['save', OLD]);
      const got = await calls(`cut-probe.js?at=${at}`, [['open', key], ['save', NEW]]);
      if (!got.cut) { check(!got.error, got.error); break; }
      const found = await run();
      check(found && same(found, at === cuts ? NEW : OLD), `save cut at step ${at}: the file is not the expected copy`);
      await run(['save', NEXT]);
      check(same(await run(), NEXT), `save cut at step ${at}: the next save did not work`);
    }
    return at - 1;
  }, SAVE_CUTS);
  assert.equal(save, SAVE_CUTS, 'cut-off points covered in a save');
  log(`OK a save cut off at each of ${save} points leaves the old or the new copy`);

  const restore = await page.evaluate(async cuts => {
    const { ask, call, check, same, newKey } = window.t;
    const key = await newKey();
    const empty = async () => {
      const dir = await navigator.storage.getDirectory();
      const names = [];
      for await (const name of dir.keys()) names.push(name);
      for (const name of names) await dir.removeEntry(name);
    };
    const DATA = new Uint8Array(1000).fill(7);
    const slot = { salt: 'demo', wrapped: 'demo', iterations: 1 };
    await empty();
    const text = await call(['open', key], ['backup', { version: 1, passphrase: slot }, DATA]);
    const { keys, db } = await call(['readBackup', text]);
    const uncut = async () => {
      const got = await ask('worker.js', { id: 1, keys, db });
      check(got.id === 1 && !got.error, got.error || 'the restore did not answer');
      check(await call(['readKeys']), 'no key file after a restore');
      check(same(await call(['open', key]), DATA), 'a restore did not give the backup back');
    };
    let at = 1;
    for (; at <= cuts + 1; at++) {
      await empty();
      const got = await ask(`cut-worker.js?at=${at}`, { id: 1, keys, db });
      if (!got.cut) { check(!got.error, got.error); break; }
      if (await call(['readKeys'])) {
        check(same(await call(['open', key]), DATA), `restore cut at step ${at}: keys saved but the data does not open`);
      } else {
        check(!await call(['exists']), `restore cut at step ${at}: data with no keys`);
        await uncut();
      }
    }
    // Over data whose key file is gone (the "can't be opened" screen).
    await empty();
    await call(['open', await newKey()], ['save', new Uint8Array([9])]);
    check(await call(['exists']) && !await call(['readKeys']), 'no unreadable data to restore over');
    await uncut();
    return at - 1;
  }, RESTORE_CUTS);
  assert.equal(restore, RESTORE_CUTS, 'cut-off points covered in a restore');
  log(`OK a restore cut off at each of ${restore} points opens or can be run again, and replaces unreadable data`);
}

/** Part C: which iPhones and Macs are asked for a newer browser. */
async function versions(url) {
  const browser = await chromium.launch();
  try {
    const shown = async userAgent => {
      const context = await browser.newContext({ userAgent });
      await context.addInitScript(() => { localStorage.lang = 'en'; });
      const page = await context.newPage();
      await page.goto(url);
      const got = await first({
        update: () => page.getByText(/Alloc needs iOS 17,/).isVisible(),
        'update, without iOS 17': () => page.getByText(/Alloc needs iOS (?!17,)/).isVisible(),
        home: () => page.frameLocator('#unlock').locator('#add-home').isVisible(),
      }, 30000);
      await context.close();
      return got;
    };
    const iphone = version => `Mozilla/5.0 (iPhone; CPU iPhone OS ${version} like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148`;
    assert.equal(await shown(iphone('16_7')), 'update');
    assert.equal(await shown('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Safari/605.1.15'), 'update');
    assert.equal(await shown(iphone('17_0')), 'home');
    console.log('[chromium] OK iOS 16.7 and Safari 16.6 are asked to update, iOS 17.0 is not');
  } finally {
    await browser.close();
  }
}

async function engine(type, site, bare) {
  const name = type.name(), contexts = [];
  const log = text => console.log(`[${name}] ${text}`);
  // A lasting profile: WebKit has no private storage in a private window.
  const profile = async () => {
    const context = await type.launchPersistentContext(temp(), { viewport: { width: 390, height: 844 } });
    contexts.push(context);
    return context;
  };
  try {
    // Both parts run even if one fails, so a failure in one doesn't hide the other.
    const results = [];
    for (const [part, url] of [[screens, site], [cutOffs, bare]]) {
      results.push(await part(profile, url, log).then(() => true, e => { log(`FAILED ${part.name}: ${e.message}`); return false; }));
    }
    return results.every(Boolean);
  } finally {
    for (const context of contexts) await context.close();
  }
}

let ok = false;
try {
  // A copy of the build, as in check.js. Part B has its own address, away from the app's service worker.
  const copy = temp();
  fs.cpSync(`${WEB}/dist`, copy, { recursive: true });
  const site = await serve(copy), bare = await serve(bareFolder());
  const results = await Promise.all([
    engine(webkit, site, bare),
    engine(chromium, site, bare),
    versions(site).then(() => true, e => { console.log(`[chromium] FAILED versions: ${e.message}`); return false; }),
  ]);
  ok = results.every(Boolean);
} finally {
  for (const server of servers) server.kill();
  for (const dir of temps) fs.rmSync(dir, { recursive: true, force: true });
}
process.exitCode = ok ? 0 : 1;
