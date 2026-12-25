// (cd relay && npm ci) and (cd web && npm install) once, then: node web/check-net.mjs   (also needs openssl)
// LIVE=1 also calls the Bank of Israel through the relay. No build needed.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { chromium } from 'playwright';
import { createRelay } from '../relay/server.mjs';
import { NodeTCPSocket } from '../relay/node_modules/@mercuryworkshop/wisp-js/src/server/net.mjs';

const root = path.join(import.meta.dirname, '..');
const read = (name) => fs.readFileSync(path.join(root, name));

// 1. Vendored files match the hashes in the notices.
const notices = read('THIRD_PARTY_NOTICES.md').toString();
for (const name of ['libcurl.mjs', 'libcurl.wasm', 'LICENSE']) {
  const hash = createHash('sha256').update(read(`web/net/${name}`)).digest('hex');
  assert.ok(notices.includes(`${hash}  web/net/${name}`), `hash of ${name}`);
}
console.log('ok 1 vendored hashes');

const servers = [];
async function listen(server) {
  const sockets = new Set();
  server.on('connection', (s) => { sockets.add(s); s.on('error', () => {}); });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  servers.push({ server, sockets });
  return server.address().port;
}

// A throwaway authority for the fake sources, and a self-signed certificate that nothing trusts.
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'net-check-'));
const openssl = (...args) => execFileSync('openssl', args, { cwd: dir, stdio: 'ignore' });
const file = (name) => fs.readFileSync(path.join(dir, name));
const names = 'subjectAltName=DNS:maya.tase.co.il,DNS:data.gov.il,DNS:api.tase.co.il';
const newKey = ['-newkey', 'rsa:2048', '-nodes', '-days', '2'];
openssl('req', '-x509', ...newKey, '-keyout', 'ca.key', '-out', 'ca.pem', '-subj', '/CN=Test authority',
  '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign');
openssl('req', '-x509', ...newKey, '-keyout', 'leaf.key', '-out', 'leaf.pem', '-subj', '/CN=fake source',
  '-CA', 'ca.pem', '-CAkey', 'ca.key', '-addext', names, '-addext', 'basicConstraints=CA:FALSE');
openssl('req', '-x509', ...newKey, '-keyout', 'bad.key', '-out', 'bad.pem', '-subj', '/CN=boi.org.il',
  '-addext', 'subjectAltName=DNS:boi.org.il');
const testCa = file('ca.pem').toString();

const got = [];
const good = await listen(https.createServer({ key: file('leaf.key'), cert: file('leaf.pem') }, async (req, res) => {
  let body = '';
  for await (const chunk of req) body += chunk;
  got.push({ method: req.method, host: req.headers.host, url: req.url, headers: req.headers, body });
  if (req.url === '/moved') return res.writeHead(302, { location: '/followed' }).end();
  res.end(`answer to ${req.url}`);
}));
let badRequests = 0;
const bad = await listen(https.createServer({ key: file('bad.key'), cert: file('bad.pem') }, (req, res) => { badRequests++; res.end(); }));
const silent = await listen(net.createServer());
fs.rmSync(dir, { recursive: true });

// The relay is the real one; only where it connects to is swapped.
const ports = { 'boi.org.il': bad, 'edge.boi.gov.il': silent };
const connect = NodeTCPSocket.prototype.connect;
const live = process.env.LIVE === '1';
NodeTCPSocket.prototype.connect = function () {
  this.port = ports[this.hostname] ?? good;
  return connect.call(this, '127.0.0.1');
};

// Runs in a module worker, as the app will. Served as a file so the CSP really applies.
const runner = `
let timers = 0;
const [start, stop] = [setInterval, clearInterval];
self.setInterval = (...args) => { timers++; return start(...args); };
self.clearInterval = (id) => { if (id) timers--; stop(id); };
onmessage = async ({ data: { requests, relay } }) => {
  const { get } = await import('/web/net.js');
  const began = performance.now();
  const results = await get(requests, relay);
  const ms = Math.round(performance.now() - began);
  await new Promise((r) => setTimeout(r, 100));
  postMessage({ results, ms, timers });
};
`;

let csp;
// Test only: there is no public way to add an authority, so the served copy of libcurl.js writes
// ours over its built-in list once loaded. net.js and everything else are served as they are.
const libcurl = () => {
  const source = read('web/net/libcurl.mjs').toString();
  const spot = '_init_curl();';
  assert.equal(source.split(spot).length, 2, 'one place to add the test authority');
  return source.replace(spot, `${spot} HEAPU8.set(new TextEncoder().encode(${JSON.stringify(`${testCa}\0`)}), _get_cacert());`);
};
const types = { mjs: 'text/javascript', js: 'text/javascript', wasm: 'application/wasm' };
let trusting = true;
const site = await listen(http.createServer((req, res) => {
  const name = req.url.match(/^\/((web|relay)\/(net\/)?[\w.-]+)$/)?.[1];
  const type = req.url === '/runner.js' ? types.js : name ? types[name.split('.').pop()] : 'text/html';
  res.writeHead(200, { 'content-type': type, 'content-security-policy': csp, 'cache-control': 'no-store' });
  if (req.url === '/runner.js') return res.end(runner);
  if (name === 'web/net/libcurl.mjs' && trusting) return res.end(libcurl());
  if (name) return res.end(read(name));
  res.end('<!doctype html><link rel="icon" href="data:,">');
}));
const origin = `http://127.0.0.1:${site}`;

async function relay(options) {
  const server = createRelay({ origins: [origin], lookup: async () => '93.184.216.34', ...options });
  const seen = { connections: 0, chunks: [] };
  server.on('connection', () => seen.connections++);
  server.prependListener('upgrade', (req, socket) => {
    const chunks = [];
    seen.chunks.push(chunks);
    const emit = socket.emit;
    socket.emit = function (name, data) {
      if (name === 'data') chunks.push(Buffer.from(data));
      return emit.apply(this, arguments);
    };
  });
  seen.url = `ws://127.0.0.1:${await listen(server)}/`;
  return seen;
}

// What a WebSocket client sent, unmasked.
function unmask(buf) {
  const out = [];
  for (let i = buf.indexOf('\r\n\r\n') === -1 ? 0 : buf.indexOf('\r\n\r\n') + 4; i + 2 <= buf.length;) {
    let len = buf[i + 1] & 127, at = i + 2;
    if (len === 126) { len = buf.readUInt16BE(at); at += 2; } else if (len === 127) { len = Number(buf.readBigUInt64BE(at)); at += 8; }
    const masked = buf[i + 1] & 128, key = buf.subarray(at, at + 4);
    if (masked) at += 4;
    const data = Buffer.from(buf.subarray(at, at + len));
    if (masked) data.forEach((_, j) => { data[j] ^= key[j % 4]; });
    out.push(data);
    i = at + len;
  }
  return Buffer.concat(out).toString('latin1');
}

const browser = await chromium.launch();
const logs = [];
// A page whose worker stays, so that a second call meets what the first one left behind.
async function open(...connectTo) {
  csp = `default-src 'self'; img-src data:; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self' ${connectTo.join(' ')}`;
  const page = await browser.newPage();
  page.on('console', (m) => logs.push(m.text()));
  page.on('pageerror', (e) => logs.push(e.message));
  await page.goto(origin);
  await page.evaluate(() => { window.worker = new Worker('/runner.js', { type: 'module' }); });
  return (requests, relayUrl) => page.evaluate((job) => new Promise((resolve, reject) => {
    window.worker.onmessage = (e) => resolve(e.data);
    window.worker.onerror = () => reject(new Error('worker failed'));
    window.worker.postMessage(job);
  }), { requests, relay: relayUrl });
}
const ask = (url, more) => ({ url, headers: {}, body: null, ...more });
const MAYA = 'https://maya.tase.co.il/api/v1/funds/mutual';

try {
  const main = await relay({ maxMs: 60_000 });
  let call = await open(main.url);

  // 2. Refused before anything reaches the relay.
  const refused = ['http://maya.tase.co.il/x', 'https://evil.example/x', 'https://www.tase.co.il/x',
    'https://maya.tase.co.il.evil.example/x', 'https://maya.tase.co.il:8443/x', 'https://maya.tase.co.il@evil.example/x', 'not a url'];
  let out = await call(refused.map((url) => ask(url)), main.url);
  assert.deepEqual(out.results.map((r) => Object.keys(r)), refused.map(() => ['error']));
  assert.equal(main.connections, 0);
  console.log('ok 2 other hosts, ports and plain HTTP refused, nothing reached the relay');

  // 3. GET and POST arrive whole, answers keep their order, redirects are not followed.
  const post = { pageNumber: 1, name: 'קרן' };
  out = await call([
    ask(`${MAYA}/5112345/history`, { body: post, headers: { referer: 'https://maya.tase.co.il/' } }),
    ask('https://data.gov.il/moved'),
    ask('https://api.tase.co.il/own', { headers: { 'user-agent': 'mine', accept: '*/*' } }),
  ], main.url);
  assert.deepEqual(out.results, [
    { status: 200, body: 'answer to /api/v1/funds/mutual/5112345/history' },
    { status: 302, body: '' },
    { status: 200, body: 'answer to /own' },
  ]);
  const seenBy = (url) => got.find((g) => g.url.endsWith(url));
  const posted = seenBy('/history');
  assert.deepEqual([posted.method, posted.body], ['POST', JSON.stringify(post)]);
  assert.deepEqual(['content-type', 'accept', 'user-agent', 'referer'].map((h) => posted.headers[h]),
    ['application/json', 'application/json', 'Mozilla/5.0 (alloc daily job)', 'https://maya.tase.co.il/']);
  assert.deepEqual(['user-agent', 'accept', 'content-type'].map((h) => seenBy('/own').headers[h]), ['mine', '*/*', undefined]);
  assert.equal(seenBy('/moved').method, 'GET');
  assert.equal(seenBy('/followed'), undefined);
  console.log(`ok 3 GET, POST body and headers arrive, redirect not followed (${out.ms} ms)`);

  // 4. More requests than the relay has room for, to several hosts.
  const many = Array.from({ length: 40 }, (_, i) => ask(`https://${['maya.tase.co.il', 'data.gov.il', 'api.tase.co.il'][i % 3]}/n/${i}`));
  out = await call(many, main.url);
  assert.deepEqual(out.results, many.map((_, i) => ({ status: 200, body: `answer to /n/${i}` })));
  console.log(`ok 4 40 requests, all answered in order (${out.ms} ms)`);

  // 5. The relay never sees what was asked for.
  const bytes = main.chunks.map((c) => unmask(Buffer.concat(c))).join('');
  assert.ok(bytes.includes('maya.tase.co.il'), 'the relay bytes were captured');
  assert.doesNotMatch(bytes, /5112345|funds\/mutual|alloc daily job/);
  console.log(`ok 5 relay saw ${bytes.length} bytes, no fund number or path`);

  // 6. A certificate nothing trusts: no request is sent.
  out = await call([ask('https://boi.org.il/x')], main.url);
  assert.deepEqual(out.results, [{ error: 'request failed' }]);
  assert.equal(badRequests, 0);
  console.log('ok 6 wrong certificate refused');

  // 7. A source that never answers is given up on after 20 s, without holding up the others or spinning on.
  out = await call([ask('https://edge.boi.gov.il/x'), ...many.slice(0, 12)], main.url);
  assert.deepEqual(out.results[0], { error: 'timed out' });
  assert.ok(out.results.slice(1).every((r) => r.status === 200), JSON.stringify(out.results));
  assert.ok(out.ms >= 19_000 && out.ms < 25_000, `time limit: ${out.ms}`);
  assert.equal(out.timers, 0, 'libcurl.js left a timer running');
  out = await call([ask(`${MAYA}/after`)], main.url);
  assert.equal(out.results[0].status, 200);
  console.log('ok 7 silent source times out alone');

  // 8. After the relay closes the connection, the next call still works.
  const short = await relay({ maxMs: 1500 });
  call = await open(short.url);
  for (const n of [1, 2, 3]) {
    out = await call([ask(`${MAYA}/${n}`), ask('https://data.gov.il/a', { body: {} })], short.url);
    assert.deepEqual(out.results.map((r) => r.status), [200, 200], JSON.stringify(out));
    assert.ok(out.ms < 10_000, `call ${n}: ${out.ms}`);
    await new Promise((r) => setTimeout(r, 2500));
  }
  assert.equal(short.connections, 3);
  console.log('ok 8 works again after the relay closed the connection');

  // 9. A dead relay: an error for each, nothing hangs.
  const gone = net.createServer();
  gone.listen(0, '127.0.0.1');
  await once(gone, 'listening');
  const dead = `ws://127.0.0.1:${gone.address().port}/`;
  gone.close();
  call = await open(dead);
  out = await call([ask(`${MAYA}/1`), ask(`${MAYA}/2`)], dead);
  assert.ok(out.results.every((r) => r.error), JSON.stringify(out));
  assert.ok(out.ms < 25_000, `dead relay: ${out.ms}`);
  console.log(`ok 9 dead relay gives errors (${out.ms} ms)`);

  // 10. The real Bank of Israel, with the real certificate list.
  if (live) {
    NodeTCPSocket.prototype.connect = connect;
    trusting = false;
    const real = await relay({ lookup: undefined });
    call = await open(real.url);
    out = await call([ask('https://boi.org.il/PublicApi/GetExchangeRates')], real.url);
    assert.equal(out.results[0].status, 200, JSON.stringify(out));
    console.log(`ok 10 live 200 (${out.ms} ms)`);
  } else {
    console.log('skip 10 live (set LIVE=1)');
  }

  assert.ok(!logs.some((l) => /5112345|funds\/mutual|Content Security Policy/.test(l)), `console: ${logs.join('\n')}`);
  console.log('ok console has no fund number and no CSP violation');
} finally {
  await browser.close();
  for (const { server, sockets } of servers) {
    sockets.forEach((s) => s.destroy());
    server.close();
  }
}
process.exit(0);
