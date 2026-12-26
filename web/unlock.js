// The screens before the app: first start, unlock, and changing the passphrase or passkey.
// Runs in a frame of index.html; router.js (parent.alloc) takes the key and saves the key file.
import * as keys from './keys.js';
import * as store from './store.js';

const { alloc } = parent;
const settings = location.hash === '#settings';
const $ = id => document.getElementById(id);
const WRONG_LIMIT = 5, FAILS = 'alloc-fails';
let file;  // the key file
let restoring;  // the database from a backup file, while that file is being unlocked

function show(id) {
  for (const el of document.querySelectorAll('main > [id]:not(#error)')) el.hidden = el.id !== id;
  // Only before there is an account: after that, the language saved in its Settings wins.
  $('language').hidden = !['add-home', 'new-passphrase', 'orphan', 'restore'].includes(id);
  // Leaving for the legal pages from a later setup step would restart setup. Gone when opened from Settings.
  document.querySelector('.legal')?.toggleAttribute('hidden', !['add-home', 'new-passphrase', 'orphan', 'open'].includes(id) || !!restoring);
  $('error').textContent = '';
}

/** Runs one step on submit or tap: no double taps, and failures shown in plain words. */
function on(element, step) {
  element.addEventListener(element.tagName === 'FORM' ? 'submit' : 'click', async event => {
    event.preventDefault();
    const buttons = [...document.querySelectorAll('button')];
    buttons.forEach(b => { b.disabled = true; });
    $('error').textContent = '';
    try {
      await step(element);
    } catch (e) {
      $('error').textContent = e.name === 'NotAllowedError' ? 'Face ID or fingerprint was not confirmed.' : e.message;
    } finally {
      buttons.forEach(b => { b.disabled = false; });
    }
  });
}

/** A passphrase typed twice, long enough. */
function chosen(form) {
  const { passphrase, again } = form.elements;
  if (passphrase.value.length < 10) throw new Error('Use at least 10 characters.');
  if (passphrase.value !== again.value) throw new Error('The two passphrases are not the same.');
  return passphrase.value;
}

/** Turns "the key didn't open" into a plain message. */
const refuse = message => e => { throw e.name === 'OperationError' ? new Error(message) : e; };

// shortcut: the count lives in browser storage, which someone with the phone can clear; the slow
// PBKDF2 is the real protection against guessing.
async function guess(attempt) {
  const fails = JSON.parse(localStorage.getItem(FAILS)) || { count: 0, until: 0 };
  const wait = Math.ceil((fails.until - Date.now()) / 1000);
  if (wait > 0) throw new Error(`Too many wrong tries. Wait ${wait} seconds.`);
  try {
    const key = await attempt();
    localStorage.removeItem(FAILS);
    return key;
  } catch (e) {
    if (e.name === 'OperationError') {
      fails.count++;
      if (fails.count >= WRONG_LIMIT) fails.until = Date.now() + Math.min(5 * 2 ** (fails.count - WRONG_LIMIT), 900) * 1000;
      localStorage.setItem(FAILS, JSON.stringify(fails));
    }
    throw e;
  }
}

/** open(extractable) gives the data key. */
async function opened(open) {
  if (restoring) return restore(open);
  const dataKey = await open(settings);
  if (!settings) return alloc.unlocked(dataKey);
  show('settings');
  $('replace-passkey').hidden = !await keys.passkeyPossible();
  let key = dataKey;  // extractable, only so it can be wrapped again; gone when this frame closes
  on($('change-passphrase'), async form => {
    await save({ ...file, passphrase: await keys.sealPassphrase(key, chosen(form)) });
    form.reset();
    note('Passphrase changed.');
  });
  on($('replace-passkey'), async () => {
    const passkey = await keys.createPasskey(key);
    if (!passkey) throw new Error("This device can't unlock Alloc with Face ID or fingerprint.");
    await save({ ...file, passkey });
    note('New passkey saved. The old one no longer opens Alloc.');
  });
  on($('download-backup'), async () => {
    const name = `alloc-${new Date().toLocaleDateString('sv')}.alloc`;  // sv writes YYYY-MM-DD
    const made = new File([await alloc.backup(file)], name, { type: 'application/octet-stream' });
    // The iPhone Home Screen app has a share sheet that says whether it went through; a download doesn't.
    if (navigator.standalone && navigator.canShare?.({ files: [made] })) {
      await navigator.share({ files: [made] })
        .catch(() => { throw new Error('The backup was not saved. Tap Download backup to try again.'); });
    } else {
      // The app page's link: in this frame, Safari's engine blocks the download and says nothing.
      const link = Object.assign(parent.document.createElement('a'), { href: URL.createObjectURL(made), download: name });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    }
    alloc.backedUp();
    note('Backup started. Check that the file arrived, and keep it somewhere other than this phone.');
  });
}

async function save(next) {
  await alloc.saveKeys(next);
  file = next;
}

function note(text) {
  $('done').textContent = text;
  $('done').hidden = false;
}

async function unlockScreen() {
  show('open');
  if (settings) $('open-title').textContent = "Confirm it's you";
  $('open-passkey').hidden = !file.passkey;
  document.querySelector('#open .close').hidden = !settings;
  on($('open-passkey'), () => opened(x => keys.openPasskey(file.passkey, x)));
  on($('open-passphrase'), form => {
    const { value } = form.elements.passphrase;
    return opened(x => guess(() => keys.openPassphrase(file.passphrase, value, x)).catch(refuse('That passphrase is not right.')));
  });
}

/** Only reached with no key file, so there is no readable data here to overwrite. */
function startFromBackup() {
  let wired;
  show('restore');
  $('backup-file').value = '';
  $('backup-file').onchange = async event => {
    const picked = event.target.files[0];
    if (!picked) return;
    try {
      ({ keys: file, db: restoring } = store.readBackup(await picked.text()));
    } catch (e) {
      $('error').textContent = e.message;
      return;
    } finally {
      event.target.value = '';  // so the same file can be picked again
    }
    if (wired) return show('open');
    wired = true;
    await unlockScreen();
  };
}

async function restore(open) {
  const dataKey = await open(true);
  await store.unseal(dataKey, restoring).catch(e => {
    show('restore');
    refuse('This backup file is damaged and cannot be opened.')(e);
  });
  await alloc.saveKeys(file, restoring);
  const finish = async () => alloc.unlocked(await open(false));
  if (!await keys.passkeyPossible()) return finish();
  show('new-passkey');
  on($('add-passkey'), async () => {
    const passkey = await keys.createPasskey(dataKey);
    if (!passkey) throw new Error("This device can't unlock Alloc with Face ID or fingerprint.");
    await alloc.saveKeys({ ...file, passkey });
    await finish();
  });
  on($('skip-passkey'), finish);
}

/** On iPhone and iPad outside the Home Screen app, explains how to add it; resolves if they carry on anyway. */
function homeScreen() {
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  if (!ios || navigator.standalone || matchMedia('(display-mode: standalone)').matches) return;
  show('add-home');
  return new Promise(resolve => $('skip-home').addEventListener('click', () => {
    if (!$('home-warning').hidden) return resolve();
    $('home-warning').hidden = false;
    $('skip-home').textContent = 'I understand, continue in the browser';
  }));
}

/** Nothing is saved until the last step, so closing half-way just starts again. */
async function firstStart() {
  if (await store.exists()) {
    show('orphan');
    $('orphan-backup').addEventListener('click', startFromBackup);
    on($('orphan-fresh'), async () => {
      if (!confirm(words.t('Delete the unreadable data on this phone and start fresh? This cannot be undone.'))) return;
      await store.discard();
      location.reload();
    });
    return;
  }
  await homeScreen();
  const dataKey = await keys.newDataKey();
  const next = { version: 1 };

  show('new-passphrase');
  $('from-backup').addEventListener('click', startFromBackup);
  on($('new-passphrase'), async form => {
    const passphrase = chosen(form);
    next.passphrase = await keys.sealPassphrase(dataKey, passphrase);
    form.reset();
    const finish = async () => {
      await alloc.saveKeys(next);
      alloc.unlocked(await keys.openPassphrase(next.passphrase, passphrase));  // the worker's copy is not extractable
    };
    if (!await keys.passkeyPossible()) return finish();
    show('new-passkey');
    on($('add-passkey'), async () => {
      const passkey = await keys.createPasskey(dataKey);
      if (!passkey) throw new Error("This device can't unlock Alloc with Face ID or fingerprint.");
      next.passkey = passkey;
      await finish();
    });
    on($('skip-passkey'), finish);
  });
}

// Over the open app, leaving for the legal pages would lock it.
if (settings) document.querySelector('.legal').remove();
document.querySelectorAll('.close').forEach(button => button.addEventListener('click', () => alloc.close()));

try {
  file = await store.readKeys();
  await (file ? unlockScreen() : firstStart());
} catch (e) {
  $('error').textContent = e.message;
}
