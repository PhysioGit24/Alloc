// Price relay: forwards encrypted bytes to the price sources and nothing else. It logs nothing.
import http from 'node:http';
import dns from 'node:dns/promises';
import { pathToFileURL } from 'node:url';
import { server as wisp, logging } from '@mercuryworkshop/wisp-js/server';
// Not exported by the package; the version is pinned.
import { NodeTCPSocket } from './node_modules/@mercuryworkshop/wisp-js/src/server/net.mjs';
import { HOSTS } from './hosts.mjs';

logging.set_level(logging.NONE); // wisp-js logs client addresses and hostnames by default
Object.assign(wisp.options, {
  hostname_whitelist: HOSTS.map((h) => new RegExp(`^${h.replaceAll('.', '\\.')}$`)),
  port_whitelist: [443],
  allow_udp_streams: false,
  allow_direct_ip: false,
  allow_private_ips: false,
  allow_loopback_ips: false,
  stream_limit_total: 13, // wisp-js counts the new stream too: 12 per connection
  parse_real_ip: false,
  dns_ttl: -1, // wisp-js also caches a failed lookup, by default for 120 s
});

export function createRelay({
  origins = [], maxMs = 120_000, maxBytes = 30_000_000, perIp = 5, total = 200,
  perMinute = 30, maxUpstream = 60, ipHeader = '',
  lookup = async (host) => (await dns.lookup(host)).address,
} = {}) {
  // wisp-js resolves a name before checking it, so never look up any other name.
  wisp.options.dns_method = async (host) => (HOSTS.includes(host) ? lookup(host) : '0.0.0.0');

  const open = new Map(); // client IP -> open connections
  let count = 0;
  const recent = new Map(); // client IP -> connections accepted this minute
  setInterval(() => recent.clear(), 60_000).unref();
  const server = http.createServer((req, res) => res.writeHead(404).end());

  server.on('upgrade', (req, socket, head) => {
    socket.on('error', () => {});
    const refuse = (status) => socket.end(`HTTP/1.1 ${status}\r\nConnection: close\r\n\r\n`, () => socket.destroy());
    if (!origins.includes(req.headers.origin)) return refuse('403 Forbidden');
    // A path not ending in "/" would switch wisp-js to its plain WebSocket proxy mode.
    if (!req.url.endsWith('/')) return refuse('404 Not Found');
    // Behind a proxy, only the last value is the proxy's own; anything before it came from the client.
    const ip = ipHeader ? req.headers[ipHeader.toLowerCase()]?.split(',').at(-1).trim() : socket.remoteAddress;
    if (!ip) return refuse('403 Forbidden');
    if (count >= total || (open.get(ip) ?? 0) >= perIp || (recent.get(ip) ?? 0) >= perMinute) {
      return refuse('429 Too Many Requests');
    }
    recent.set(ip, (recent.get(ip) ?? 0) + 1);

    count++;
    open.set(ip, (open.get(ip) ?? 0) + 1);
    const timer = setTimeout(() => socket.destroy(), maxMs);
    socket.once('close', () => {
      clearTimeout(timer);
      count--;
      if (open.get(ip) === 1) open.delete(ip);
      else open.set(ip, open.get(ip) - 1);
    });

    const check = () => {
      if (socket.bytesRead + socket.bytesWritten > maxBytes) socket.destroy();
    };
    const write = socket.write;
    socket.write = function (...args) {
      const result = write.apply(this, args);
      check();
      return result;
    };
    // stream_limit_total only counts open streams; this also stops open/close churn.
    let upstream = 0;
    class Limited extends NodeTCPSocket {
      connect(ip) {
        if (++upstream <= maxUpstream) return super.connect(ip);
        socket.destroy();
        return Promise.reject(new Error('too many connections'));
      }
    }
    wisp.routeRequest(req, socket, head, { TCPSocket: Limited });
    socket.on('data', check); // after wisp-js has attached its own reader
  });
  return server;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const origins = (process.env.RELAY_ORIGINS ?? '').split(',').map((o) => o.trim()).filter(Boolean);
  createRelay({ origins, ipHeader: process.env.RELAY_IP_HEADER }).listen(Number(process.env.PORT || 8787), process.env.HOST || '127.0.0.1');
}
