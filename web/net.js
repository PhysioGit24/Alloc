// Price requests from the phone. TLS ends here, so the relay only sees encrypted bytes.
import { HOSTS } from '../relay/hosts.mjs';

const USER_AGENT = 'Mozilla/5.0 (alloc daily job)';  // as in app/sources.py
const AT_ONCE = 8;
const LIMIT_MS = 20_000;
let loading;

async function load(relayUrl) {
  const { libcurl } = await import('./net/libcurl.mjs');
  // libcurl.js logs failed request URLs to the console by default.
  libcurl.logger = libcurl.stdout = libcurl.stderr = () => {};
  await libcurl.load_wasm(new URL('./net/libcurl.wasm', import.meta.url).href);
  libcurl.set_websocket(relayUrl);
  const session = new libcurl.HTTPSession();
  // Idle connections stay open as streams on the relay, which allows 12: keep fewer than that.
  session.set_connections(AT_ONCE, AT_ONCE, AT_ONCE);
  return { libcurl, session };
}

async function one({ url, headers, body }, relayUrl) {
  const target = new URL(url);
  if (target.protocol !== 'https:' || !HOSTS.includes(target.hostname) || target.port) return { error: 'refused: address' };
  // shortcut: a failed load stays failed until the page reloads (the wasm runtime can't restart).
  const { libcurl, session } = await (loading ??= load(relayUrl));
  libcurl.set_websocket(relayUrl);
  const post = body != null;
  const sent = new Headers({ 'User-Agent': USER_AGENT, Accept: 'application/json', ...(post && { 'Content-Type': 'application/json' }) });
  for (const [name, value] of Object.entries(headers ?? {})) sent.set(name, value);

  const abort = new AbortController();
  const timer = setTimeout(() => {
    abort.abort();
    // libcurl.js 0.7.5 forgets to count an aborted request out, and its setInterval(0) loop then never ends.
    session.active_requests--;
  }, LIMIT_MS);
  try {
    // Certificate checking is curl's default and libcurl.js never turns it off (see check-net.mjs).
    const response = await session.fetch(target.href, {
      method: post ? 'POST' : 'GET', headers: sent, body: post ? JSON.stringify(body) : undefined,
      redirect: 'manual',  // libcurl.js follows redirects unless told not to
      signal: abort.signal,
    });
    return { status: response.status, body: await response.text() };
  } catch {
    // Nothing from the request goes into the message.
    return { error: abort.signal.aborted ? 'timed out' : 'request failed' };
  } finally {
    clearTimeout(timer);
  }
}

/** [{url, headers, body}] -> in the same order, {status, body} or {error}. Never rejects. */
export async function get(requests, relayUrl) {
  const results = [];
  let next = 0;
  const worker = async () => {
    while (next < requests.length) {
      const i = next++;
      results[i] = await one(requests[i], relayUrl).catch(() => ({ error: 'request failed' }));
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, worker));
  return results;
}
