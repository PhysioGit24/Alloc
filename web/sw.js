// Keeps the whole app on the phone, so it opens with no network. build.py puts VERSION and FILES above this.
// A new version waits until every Alloc screen is closed (no skipWaiting), so nothing changes mid-session.
// It only touches its own caches, never the saved data.
const CACHE = 'alloc-' + VERSION;

self.addEventListener('install', e => e.waitUntil(caches.open(CACHE)
  .then(cache => cache.addAll(FILES.map(file => new Request(file, { cache: 'reload' }))))));

self.addEventListener('activate', e => e.waitUntil(caches.keys().then(names => Promise.all(
  names.filter(name => name.startsWith('alloc-') && name !== CACHE).map(name => caches.delete(name))))));

// A page that isn't part of the app (and the host must not see its address): router.js goes home from it.
const lost = () => new Response(`<!doctype html><meta charset="utf-8"><meta name="alloc-lost"><title>Alloc</title><a href="${self.registration.scope}">Open Alloc</a>`,
  { headers: { 'content-type': 'text/html' } });

self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  const key = url.pathname.endsWith('/') ? url.pathname + 'index.html' : e.request;
  e.respondWith(caches.open(CACHE).then(cache => cache.match(key, { ignoreSearch: true })).then(hit => hit || (e.request.mode === 'navigate' ? lost() : fetch(e.request))));
});
