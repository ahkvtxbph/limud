/* The TV board, also without internet: a copy of the board and what it reads from this site.
   Network first — so every change on the site reaches the screen as soon as it is online — and the
   last copy when the network fails or is too slow. Only this site's files are kept; the Google sheet
   is kept by the board itself (localStorage), and Hebcal / Rotter are left to the network. */
const CACHE = 'limood-tv-v1';
const CORE = ['/tv/', '/tv/common.js', '/shared.js', '/siddur.js', '/data-hebcal.json', '/data-parasha.json',
              '/data-zmanim.json', '/icon-192.png'];
const NETWORK_WAIT_MS = 6000;

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => Promise.all(CORE.map(u =>
    fetch(u, { cache: 'no-cache' }).then(r => r.ok ? c.put(u, r) : null).catch(() => null)))));
  self.skipWaiting();
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k.startsWith('limood-tv-') && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

// one copy per file: '?build=…' and '?t=…' change on every build / request
function keyOf(url){ return url.origin + url.pathname; }

self.addEventListener('fetch', e => {
  const req = e.request;
  if(req.method !== 'GET') return;
  const url = new URL(req.url);
  if(url.origin !== self.location.origin) return;             // other sites: the network only
  if(url.pathname.startsWith('/tv/admin')) return;            // the admin page works online only
  e.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const key = keyOf(url);
    // the page itself and unversioned files: ask the server whether they changed (a short 304 when not),
    // so a new version reaches the TV at once and not after the browser's 10-minute cache
    const fresh = req.mode === 'navigate' || !/[?&]build=/.test(url.search);
    const fromNet = (fresh ? fetch(url.href, { cache: 'no-cache', credentials: 'same-origin' }) : fetch(req)).then(r => {
      if(r && r.ok && r.type === 'basic') cache.put(key, r.clone()).catch(() => {});
      return r;
    });
    const timeout = new Promise(res => setTimeout(() => res(null), NETWORK_WAIT_MS));
    try{
      const r = await Promise.race([fromNet, timeout]);
      if(r && r.ok) return r;
    }catch(err){}
    const old = await cache.match(key) || (req.mode === 'navigate' ? await cache.match(self.location.origin + '/tv/') : null);
    if(old) return old;
    return fromNet;                                            // nothing kept: wait for the network after all
  })());
});
