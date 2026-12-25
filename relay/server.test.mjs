import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import tls from 'node:tls';
import dns from 'node:dns/promises';
import net from 'node:net';
import { once } from 'node:events';
import { Duplex } from 'node:stream';
import { server as wisp, packet } from '@mercuryworkshop/wisp-js/server';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import https from 'node:https';
import os from 'node:os';
import path from 'node:path';
import { createRelay } from './server.mjs';
import { HOSTS } from './hosts.mjs';
import { NodeTCPSocket } from './node_modules/@mercuryworkshop/wisp-js/src/server/net.mjs';

const ORIGIN = 'https://app.example';
const HOST = 'maya.tase.co.il';
const { WispPacket, WispBuffer, ConnectPayload, DataPayload, ClosePayload, stream_types } = packet;
const BLOCKED = 0x48; // wisp close reason "host blocked": policy, not a network error

async function start(t, options = {}) {
  const server = createRelay({ origins: [ORIGIN], lookup: async () => '93.184.216.34', ...options });
  const sockets = new Set();
  server.on('connection', (s) => sockets.add(s));
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => { sockets.forEach((s) => s.destroy()); server.close(); });
  return server.address().port;
}

// Raw upgrade request: resolves to the status code and, when accepted, the socket.
function upgrade(port, { origin = ORIGIN, path = '/', extra = {} } = {}) {
  const headers = {
    Connection: 'Upgrade', Upgrade: 'websocket', 'Sec-WebSocket-Version': '13',
    'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ==', 'X-Forwarded-For': String(Math.random()), ...extra,
  };
  if (origin) headers.Origin = origin;
  return new Promise((resolve, reject) => {
    const req = http.request({ port, path, headers });
    req.on('upgrade', (res, socket) => {
      socket.on('error', () => {});
      socket.resume();
      resolve({ status: 101, socket });
    });
    req.on('response', (res) => resolve({ status: res.statusCode }));
    req.on('error', reject);
    req.end();
  });
}

// Minimal Wisp v1 client. `seen` holds every message, i.e. what the relay sees unmasked.
async function stream(port, hostname, targetPort, type = stream_types.TCP) {
  const ws = new WebSocket(`ws://127.0.0.1:${port}/`, { headers: { origin: ORIGIN } });
  ws.binaryType = 'arraybuffer';
  const seen = [];
  const send = (kind, payload) => {
    const bytes = new WispPacket({ type: kind.type, stream_id: 1, payload }).serialize().bytes;
    seen.push(Buffer.from(bytes));
    ws.send(bytes);
  };
  const duplex = new Duplex({
    read() {},
    write(chunk, _, done) { send(DataPayload, new DataPayload({ data: new WispBuffer(new Uint8Array(chunk)) })); done(); },
  });
  const closed = new Promise((resolve) => {
    ws.onmessage = ({ data }) => {
      const bytes = Buffer.from(data);
      seen.push(bytes);
      if (bytes[0] === DataPayload.type) duplex.push(bytes.subarray(5));
      if (bytes[0] === ClosePayload.type) resolve(bytes[5]);
    };
  });
  await once(ws, 'open');
  send(ConnectPayload, new ConnectPayload({ stream_type: type, port: targetPort, hostname }));
  const open = (id) => ws.send(new WispPacket({ type: ConnectPayload.type, stream_id: id,
    payload: new ConnectPayload({ stream_type: type, port: targetPort, hostname }) }).serialize().bytes);
  return { ws, duplex, closed, seen, send, open };
}

// Sends the relay's upstream connections to a local server instead of a price source.
async function upstream(t, onConnection) {
  const got = { connections: 0 };
  const sockets = new Set();
  const server = net.createServer((s) => { got.connections++; sockets.add(s); s.on('error', () => {}); onConnection?.(s); });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const connect = NodeTCPSocket.prototype.connect;
  t.mock.method(NodeTCPSocket.prototype, 'connect', function () {
    this.port = server.address().port;
    return connect.call(this, '127.0.0.1');
  });
  t.after(() => { sockets.forEach((s) => s.destroy()); server.close(); });
  return got;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

test('only the listed hosts on port 443 over TCP, and nothing is logged', { timeout: 5000 }, async (t) => {
  const logged = [];
  for (const name of ['log', 'info', 'warn', 'error', 'debug', 'trace']) {
    t.mock.method(console, name, (...args) => logged.push(args));
  }
  await upstream(t, (s) => s.end());
  const looked = [];
  const port = await start(t, { lookup: async (h) => { looked.push(h); return '93.184.216.34'; }, perIp: 50 });
  for (const host of HOSTS) {
    const s = await stream(port, host, 443);
    assert.notEqual(await s.closed, BLOCKED, host);
    s.ws.close();
  }
  for (const [host, p, type] of [
    ['example.com', 443], ['www.tase.co.il', 443], [`evil.${HOST}`, 443], [`${HOST}.evil.example`, 443],
    ['api.twelvedata.com', 443], ['mayaxtase.co.il', 443], ['127.0.0.1', 443], ['192.168.1.1', 443],
    [HOST, 80], [HOST, 443, stream_types.UDP],
  ]) {
    const s = await stream(port, host, p, type);
    assert.equal(await s.closed, BLOCKED, `${host}:${p}`);
    s.ws.close();
  }
  assert.deepEqual([...new Set(looked)], HOSTS);
  assert.deepEqual(logged, []);
});

test('a DNS answer that is a private or loopback address is refused', async (t) => {
  for (const ip of ['192.168.1.182', '10.0.0.1', '127.0.0.1', '::1', '::ffff:127.0.0.1', '169.254.169.254']) {
    const port = await start(t, { lookup: async () => ip });
    const s = await stream(port, HOST, 443);
    assert.equal(await s.closed, BLOCKED, ip);
    s.ws.close();
  }
});

test('Origin must match exactly; no list refuses everything', async (t) => {
  const port = await start(t);
  for (const origin of [null, 'https://evil.example', `${ORIGIN}.evil.example`, `${ORIGIN}/`]) {
    assert.equal((await upgrade(port, { origin })).status, 403, String(origin));
  }
  assert.equal((await upgrade(port, { path: `/${HOST}:443` })).status, 404);
  assert.equal((await upgrade(await start(t, { origins: [] }))).status, 403);
});

test('plain HTTP gets 404 with no body', async (t) => {
  const res = await fetch(`http://127.0.0.1:${await start(t)}/`);
  assert.deepEqual([res.status, await res.text()], [404, '']);
});

test('per-IP and total connection caps, freed on close', async (t) => {
  const port = await start(t);
  const held = [];
  for (let i = 0; i < 5; i++) held.push(await upgrade(port));
  assert.deepEqual(held.map((c) => c.status), [101, 101, 101, 101, 101]);
  assert.equal((await upgrade(port)).status, 429); // the random X-Forwarded-For is ignored
  held[0].socket.destroy();
  await new Promise((r) => setTimeout(r, 100));
  assert.equal((await upgrade(port)).status, 101);

  const small = await start(t, { total: 1 });
  assert.equal((await upgrade(small)).status, 101);
  assert.equal((await upgrade(small)).status, 429);
});

test('with an IP header, the visitor is its last value, and no header is refused', async (t) => {
  const port = await start(t, { ipHeader: 'X-Real-Client', perIp: 1 });
  const from = (value) => upgrade(port, { extra: value === undefined ? {} : { 'X-Real-Client': value } });
  assert.equal((await from(undefined)).status, 403);
  assert.equal((await from('203.0.113.1, ')).status, 403);
  assert.equal((await from('203.0.113.1')).status, 101);
  assert.equal((await from('198.51.100.7, 203.0.113.1')).status, 429); // a forged first value changes nothing
  assert.equal((await from(['198.51.100.8', '203.0.113.1'])).status, 429); // nor does a second header line
  assert.equal((await from('203.0.113.1, 203.0.113.2')).status, 101);
});

test('the byte cap counts uploads', { timeout: 5000 }, async (t) => {
  await upstream(t, (s) => s.resume());
  const s = await stream(await start(t, { maxBytes: 10_000 }), HOST, 443);
  const gone = once(s.ws, 'close');
  s.duplex.write(Buffer.alloc(50_000)); // valid frames, so only the cap can close it
  await gone;
});

test('the byte cap counts downloads too', { timeout: 5000 }, async (t) => {
  await upstream(t, (s) => s.write(Buffer.alloc(50_000)));
  const s = await stream(await start(t, { maxBytes: 10_000 }), HOST, 443);
  await once(s.ws, 'close');
});

test('a thirteenth open stream is refused', { timeout: 5000 }, async (t) => {
  const got = await upstream(t);
  const s = await stream(await start(t), HOST, 443); // stream 1
  const refused = [];
  s.ws.addEventListener('message', ({ data }) => {
    const bytes = Buffer.from(data);
    if (bytes[0] === ClosePayload.type) refused.push(bytes.readUInt32LE(1));
  });
  // one at a time: wisp-js counts streams still connecting, so a burst can refuse an earlier one
  for (let id = 2; id <= 13; id++) { s.open(id); await sleep(20); }
  await sleep(200);
  assert.deepEqual([refused, got.connections], [[13], 12]);
  s.ws.close();
});

test('open/close churn stops after 60 upstream connections', { timeout: 10_000 }, async (t) => {
  const got = await upstream(t);
  const s = await stream(await start(t), HOST, 443);
  const gone = once(s.ws, 'close');
  for (let id = 2; id <= 200; id++) {
    await sleep(10);
    if (s.ws.readyState !== WebSocket.OPEN) break;
    s.send(ClosePayload, new ClosePayload({ reason: 2 })); // closes stream 1
    s.open(1);
  }
  await gone;
  assert.equal(got.connections, 60);
});

test('per-IP limit on new connections per minute, even after they close', async (t) => {
  const port = await start(t, { perMinute: 3 });
  for (let i = 0; i < 3; i++) {
    const c = await upgrade(port);
    assert.equal(c.status, 101);
    c.socket.destroy();
  }
  assert.equal((await upgrade(port)).status, 429);
});

test('a failed DNS lookup is not cached', { timeout: 5000 }, async (t) => {
  await upstream(t);
  let looked = 0;
  const port = await start(t, { lookup: async () => { looked++; throw new Error('no dns'); } });
  for (let i = 0; i < 2; i++) {
    const s = await stream(port, HOST, 443);
    await s.closed;
    s.ws.close();
  }
  assert.equal(looked, 2);
});

test('many streams opened and closed at once cause one lookup', { timeout: 5000 }, async (t) => {
  await upstream(t);
  let looked = 0;
  const port = await start(t, { lookup: async () => { looked++; await sleep(100); return '93.184.216.34'; } });
  const s = await stream(port, HOST, 443);
  for (let id = 2; id <= 500; id++) {
    s.open(id);
    s.ws.send(new WispPacket({ type: ClosePayload.type, stream_id: id, payload: new ClosePayload({ reason: 2 }) }).serialize().bytes);
  }
  await sleep(300);
  assert.equal(looked, 1);
  s.ws.close();
});

test('an IPv6 /64 is one visitor, an IPv4-mapped address its own', async (t) => {
  const port = await start(t, { ipHeader: 'x-ip', perIp: 1 });
  const from = async (ip) => (await upgrade(port, { extra: { 'x-ip': ip } })).status;
  assert.equal(await from('2001:db8:1:2::1'), 101);
  assert.equal(await from('2001:0db8:0001:0002:ffff:ffff:ffff:ffff'), 429);
  assert.equal(await from('2001:db8:1:3::1'), 101);
  assert.equal(await from('2001:db8::1'), 101);
  assert.equal(await from('2001:db8:0:0:9::'), 429);
  assert.equal(await from('::ffff:203.0.113.1'), 101);
  assert.equal(await from('::ffff:203.0.113.2'), 101);
  assert.equal(await from('::ffff:203.0.113.2'), 429);
});

test('what the client sends has a low cap of its own', { timeout: 5000 }, async (t) => {
  await upstream(t, (s) => s.resume());
  const s = await stream(await start(t, { maxSent: 10_000 }), HOST, 443);
  const gone = once(s.ws, 'close');
  s.duplex.write(Buffer.alloc(50_000));
  await gone;
});

test('a client that stops reading cannot make the relay hold more than the byte cap', { timeout: 10_000 }, async (t) => {
  let done;
  const ended = new Promise((resolve) => { done = resolve; });
  await upstream(t, (s) => {
    const chunk = Buffer.alloc(65_536);
    const more = () => { while (!s.destroyed && s.writable && s.write(chunk)); };
    s.on('drain', more).on('end', done).on('close', done);
    more();
  });
  const { socket } = await upgrade(await start(t, { maxBytes: 40_000_000 }));
  socket.pause();
  const connect = new WispPacket({ type: ConnectPayload.type, stream_id: 1,
    payload: new ConnectPayload({ stream_type: stream_types.TCP, port: 443, hostname: HOST }) }).serialize().bytes;
  socket.write(Buffer.from([0x82, 0x80 | connect.length, 0, 0, 0, 0, ...connect])); // one masked frame, zero mask
  await ended;
  socket.destroy();
});

test('the time cap closes the connection', { timeout: 5000 }, async (t) => {
  const { socket } = await upgrade(await start(t, { maxMs: 100 }));
  await once(socket, 'close');
});

test('a real TLS request: the relay never sees the fund number', { timeout: 10_000 }, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'relay-test-'));
  const [key, cert] = ['key.pem', 'cert.pem'].map((f) => path.join(dir, f));
  execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-keyout', key,
    '-out', cert, '-subj', `/CN=${HOST}`, '-addext', `subjectAltName=DNS:${HOST}`], { stdio: 'ignore' });
  const tlsFiles = { key: fs.readFileSync(key), cert: fs.readFileSync(cert) };
  fs.rmSync(dir, { recursive: true });
  const asked = [];
  const fake = https.createServer(tlsFiles, (req, res) => { asked.push(req.url); res.end('ok'); });
  fake.listen(0, '127.0.0.1');
  await once(fake, 'listening');
  t.after(() => { fake.closeAllConnections(); fake.close(); });
  const connect = NodeTCPSocket.prototype.connect;
  t.mock.method(NodeTCPSocket.prototype, 'connect', function () {
    this.port = fake.address().port;
    return connect.call(this, '127.0.0.1');
  });

  const s = await stream(await start(t), HOST, 443);
  const secure = tls.connect({ socket: s.duplex, servername: HOST, ca: tlsFiles.cert });
  await once(secure, 'secureConnect');
  secure.write(`GET /api/v1/funds/mutual/5112345 HTTP/1.1\r\nHost: ${HOST}\r\nConnection: close\r\n\r\n`);
  await once(secure, 'data');
  assert.deepEqual(asked, ['/api/v1/funds/mutual/5112345']);
  const relay = Buffer.concat(s.seen).toString('latin1');
  assert.ok(relay.includes(HOST));
  assert.doesNotMatch(relay, /5112345|funds\/mutual/);
  secure.destroy();
  s.ws.close();
});

test('live: the Bank of Israel answers through the relay',
  { skip: process.env.LIVE !== '1', timeout: 30_000 }, async (t) => {
    const port = await start(t, { lookup: async (h) => (await dns.lookup(h)).address });
    const s = await stream(port, 'boi.org.il', 443);
    const secure = tls.connect({ socket: s.duplex, servername: 'boi.org.il' });
    await once(secure, 'secureConnect'); // Node checks the certificate against the name
    secure.write('GET /PublicApi/GetExchangeRates HTTP/1.1\r\nHost: boi.org.il\r\nUser-Agent: Mozilla/5.0\r\nConnection: close\r\n\r\n');
    const [first] = await once(secure, 'data');
    assert.match(first.toString('latin1'), /^HTTP\/1\.1 200/);
    secure.destroy();
    s.ws.close();
  });
