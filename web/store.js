// The database on the device: one encrypted file in the browser's private storage (OPFS).
// File layout: 1 format version byte, 12 byte nonce, AES-GCM ciphertext.
// Beside it, alloc.keys.json holds the data key, wrapped (keys.js).
const FILE = 'alloc.db.enc', TEMP = 'alloc.db.tmp', RESTORE = 'alloc.db.restore', KEYS = 'alloc.keys.json', VERSION = 1;
let key;

/** Takes the data key and returns the saved database, or undefined on a first start. */
export async function open(dataKey) {
  key = dataKey;
  // A restore cut off after its keys were saved: finish it.
  const staged = await read(RESTORE);
  if (staged && await unseal(key, staged).then(() => true, () => false)) await finishRestore();
  const data = await read(FILE);
  if (data) return unseal(key, data);
}

async function read(name) {
  const dir = await navigator.storage.getDirectory();
  const file = await dir.getFileHandle(name).catch(e => { if (e.name !== 'NotFoundError') throw e; });
  return file && new Uint8Array(await (await file.getFile()).arrayBuffer());
}

/** The database inside an encrypted file; throws if it was changed or the key is another one. */
export async function unseal(dataKey, data) {
  if (data[0] !== VERSION) throw new Error('the saved data has an unknown format');
  return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: data.subarray(1, 13) }, dataKey, data.subarray(13)));
}

export async function exists() {
  const dir = await navigator.storage.getDirectory();
  return dir.getFileHandle(FILE).then(() => true, e => { if (e.name === 'NotFoundError') return false; throw e; });
}

// A restore is staged, then its keys are saved, then it is renamed into place.
export const stageRestore = data => write(RESTORE, TEMP, data);
export async function finishRestore() {
  const dir = await navigator.storage.getDirectory();
  await (await dir.getFileHandle(RESTORE)).move(dir, FILE);
}

/** Deletes database files that have no keys left to open them. */
export async function discard() {
  const dir = await navigator.storage.getDirectory();
  for (const name of [FILE, TEMP, RESTORE]) await dir.removeEntry(name).catch(e => { if (e.name !== 'NotFoundError') throw e; });
}

/** The backup file: the encrypted database and the wrapped keys, so nothing in it is readable. */
export async function backup(keys, bytes) {
  // No passkey wrap: a passkey belongs to this site and device, so it could not open the file elsewhere.
  const { passkey, recovery, ...portable } = keys;  // recovery: left in older key files, unused
  const db = btoa(Array.from(await seal(bytes), byte => String.fromCharCode(byte)).join(''));
  return JSON.stringify({ format: 'alloc-backup', version: VERSION, keys: portable, db });
}

export function readBackup(text) {
  try {
    const { format, version, keys, db } = JSON.parse(text);
    const { passphrase } = keys;
    const strings = [passphrase.salt, passphrase.wrapped, db].every(value => typeof value === 'string');
    // The cap stops a doctored file from freezing the phone.
    if (format !== 'alloc-backup' || version !== VERSION || !strings || !(passphrase.iterations > 0 && passphrase.iterations <= 1e7)) throw new Error();
    return { keys: { version: keys.version, passphrase }, db: Uint8Array.from(atob(db), c => c.charCodeAt(0)) };
  } catch {
    throw new Error('This is not an Alloc backup file, or it is damaged.');
  }
}

export const save = async bytes => write(FILE, TEMP, await seal(bytes));

async function seal(bytes) {
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const sealed = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce }, key, bytes));
  const data = new Uint8Array(13 + sealed.length);
  data[0] = VERSION;
  data.set(nonce, 1);
  data.set(sealed, 13);
  return data;
}

export async function readKeys() {
  const data = await read(KEYS);
  return data && JSON.parse(new TextDecoder().decode(data));
}

export const saveKeys = keys => write(KEYS, 'alloc.keys.tmp', new TextEncoder().encode(JSON.stringify(keys)));

/** Writes beside the real file and renames over it, so a save cut off half-way keeps the last good copy. */
async function write(name, tempName, data) {
  const dir = await navigator.storage.getDirectory();
  const temp = await dir.getFileHandle(tempName, { create: true });
  const handle = await temp.createSyncAccessHandle();
  try {
    handle.truncate(0);
    if (handle.write(data, { at: 0 }) !== data.length) throw new Error('not enough space on the device');
    handle.flush();
  } finally {
    handle.close();
  }
  // Safari's engine needs the folder as well as the name; from iOS 17 it replaces the old file in one step.
  await temp.move(dir, name);
}
