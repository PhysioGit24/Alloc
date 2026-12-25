// Loads Python and the app, then answers each tap: {id, method, url, body, type} in, the app's answer out.
// Also takes the data key and picked language {key, lang}, saves the key file {id, keys, db}, makes a backup file {id, backup}
// and finishes saving before a lock {id, lock}. Replies carry `unsaved`: why the last save failed, or ''.
import * as store from './store.js';

let request, changes, snapshot;
let savedChanges = 0;

let giveKey;
const keyGiven = new Promise(resolve => { giveKey = resolve; });  // Python loads while the unlock screen is up

async function start() {
  const file = async url => {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url}: ${r.status}`);
    return r.arrayBuffer();
  };
  const { loadPyodide } = await import('./pyodide.mjs');
  const here = new URL('./', self.location).href;
  const py = await loadPyodide({ indexURL: here, stdLibURL: `${here}stdlib.zip` });
  const site = py.runPython('import site; site.getsitepackages()[0]');
  py.unpackArchive(await file('site.zip'), 'zip', { extractDir: site });
  py.FS.mkdirTree('/srv');
  py.unpackArchive(await file('app.zip'), 'zip', { extractDir: '/srv' });
  await py.runPythonAsync(new TextDecoder().decode(await file('boot.py')));
  const { key, lang } = await keyGiven;
  py.globals.get('start')(await store.open(key), lang);
  [request, changes, snapshot] = ['request', 'changes', 'snapshot'].map(name => py.globals.get(name));
  postMessage({ ready: true });
}

const started = start();

let unsaved = '';
async function saveIfChanged() {
  if (!changes) return;  // the app never loaded, so there is nothing to save
  const now = changes();
  if (now === savedChanges) return;
  try {
    await store.save(snapshot());
    savedChanges = now;  // only after it worked, so a failed save is tried again
    unsaved = '';
  } catch (e) {
    unsaved = e.message || String(e);
  }
}

async function answerTo(data) {
  await started;
  try {
    const result = await request(data.method, data.url, new Uint8Array(data.body || 0), data.type);
    const answer = result.toJs({ dict_converter: Object.fromEntries });
    result.destroy();
    return answer;
  } finally {
    await saveIfChanged();  // before the reply: what the screen shows is on the device
  }
}

// One at a time, so two saves never write the file together.
let queue = Promise.resolve();
onmessage = ({ data }) => {
  const reply = extra => postMessage({ id: data.id, unsaved, ...extra });
  const failed = e => reply({ error: String(e) });
  if (data.key) return giveKey(data);
  // From a backup, the database is staged first, so being cut off at any point leaves nothing half-there.
  if (data.keys) return Promise.resolve(data.db && store.stageRestore(data.db))
    .then(() => store.saveKeys(data.keys)).then(() => data.db && store.finishRestore()).then(() => reply(), failed);
  // Answered once earlier taps are saved; a save that failed is tried once more.
  if (data.lock) return queue = queue.then(saveIfChanged).then(() => reply(unsaved ? { error: unsaved } : {}), failed);
  // From memory, not the saved file, so it has the changes even when saving fails.
  if (data.backup) return queue = queue.then(async () => {
    await started;
    return store.backup(data.backup, snapshot());
  }).then(backup => reply({ backup }), failed);
  queue = queue.then(() => answerTo(data)).then(answer => reply({ answer }), failed);
};
