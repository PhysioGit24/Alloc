// Price relay: forwards encrypted bytes to the price sources and nothing else. It logs nothing.
import http from 'node:http';
import net from 'node:net';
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

// One home has a whole IPv6 /64, so that is one visitor. ::ffff:a.b.c.d is an IPv4 visitor.
const visitor = (ip) => {
  if (!net.isIPv6(ip) || /^::ffff:[\d.]+$/i.test(ip)) return ip;
  const [head, tail] = ip.split('::').map((part) => (part ? part.split(':') : []));
  const groups = tail ? [...head, ...Array(8 - head.length - tail.length).fill('0'), ...tail] : head;
  return groups.slice(0, 4).map((g) => parseInt(g, 16).toString(16)).join(':');
};

export function createRelay({
  origins = [], maxMs = 120_000, maxBytes = 30_000_000, maxSent = 1_000_000, perIp = 5, total = 200,
  perMinute = 30, maxUpstream = 60, ipHeader = '',
  lookup = async (host) => (await dns.lookup(host)).address,
} = {}) {
  // wisp-js resolves a name before checking it, so never look up any other name.
  // The answer is shared for a minute: one connection can open and close streams endlessly, each asking.
  const answers = new Map();
  wisp.options.dns_method = async (host) => {
    if (!HOSTS.includes(host)) return '0.0.0.0';
    if (!answers.has(host)) {
      const answer = lookup(host);
      answers.set(host, answer);
      answer.then(() => setTimeout(() => answers.delete(host), 60_000).unref(), () => answers.delete(host));
    }
    return answers.get(host);
  };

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
    const address = ipHeader ? req.headers[ipHeader.toLowerCase()]?.split(',').at(-1).trim() : socket.remoteAddress;
    if (!address) return refuse('403 Forbidden');
    const ip = visitor(address);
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
      // The phone sends little (handshakes and short requests), so its direction has a low cap of its own.
      if (socket.bytesRead > maxSent || socket.bytesRead + socket.bytesWritten > maxBytes) socket.destroy();
    };
    const write = socket.write;
    socket.write = function (...args) {
      const result = write.apply(this, args);
      check();
      return result;
    };
    // stream_limit_total only counts open streams; this also stops open/close churn.
    let upstream = 0, received = 0;
    class Limited extends NodeTCPSocket {
      connect(ip) {
        if (++upstream <= maxUpstream) {
          // Counted as it arrives too: what a slow reader hasn't taken yet isn't written, but is held here.
          // shortcut: so each connection can still hold maxBytes; lower it or pause the source if memory runs short.
          return super.connect(ip).then(() => this.socket?.on('data', (data) => {
            if ((received += data.length) > maxBytes) socket.destroy();
          }));
        }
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
