/* 离线副本：「出门也能用」开着时，平板在页面地址（或出门地址）上登记的 Service Worker（2026-12-13 第四步第一批阶段 2a）。
 * 服务从 /sw.js 给出这个文件，下面两个占位换成版本号和要缓存的地址（server.py 的 shell_script）；static/ 下哪个文件一变，
 * 版本号跟着变，浏览器装上新的一版、删掉旧版的缓存。
 *
 * 取法（暂定）：页面（/，去掉地址里的 ?k= 这些）和 /static/ 下的文件先从缓存给，没有的再上网取。连不上电脑时不用等网络超时，
 * 打开就是缓存里那一版；连得上时，页面打开后会让浏览器查一次新版（app.js 的 syncShell 调 update()），新版装好就换掉旧缓存，
 * 所以上线新版后平板最迟第二次打开用上新的。/api/ 和别的地址、跨源的（换到出门地址后的接口请求）、不是 GET 的一律放过，不缓存、不改。
 *
 * 退路：每次从缓存打开页面，先记下「这一版在启动」（META 里的 pending）；页面走完启动发来 booted 就清掉，
 * 起不来（页面里报了没接住的错，或 20 秒还没走完启动，见 index.html 开头那段）发来 bootFailed 就标上 failed。
 * 下一次打开时看到这一版标着 failed：先试网络，取到了才清掉缓存、注销自己、把这一版记进 bad（同一版不再装，免得来回），
 * 给网上那一版；网络也不通就照旧给缓存（清了反而什么都打不开）。用户没等启动完就关掉的，不算起不来。
 */
'use strict';
const VERSION = '__INK_SHELL_VERSION__';
const FILES = '__INK_SHELL_FILES__';
const PREFIX = 'ink-shell-';
const CACHE = PREFIX + VERSION;
const META = 'ink-shell-meta'; // 不随版本换：启动状况（pending）、起不来过的版本（bad）
const META_KEY = '/__ink_shell_meta';
const NET_MS = 5000; // 判坏以后试网络最多等这么久（页面地址在外面的网络上可能一直挂着不回）

async function readMeta() {
  try {
    const r = await (await caches.open(META)).match(META_KEY);
    return r ? await r.json() : {};
  } catch (e) { return {}; }
}

async function writeMeta(m) {
  await (await caches.open(META)).put(META_KEY, new Response(JSON.stringify(m), { headers: { 'Content-Type': 'application/json' } }));
}

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const meta = await readMeta();
    if ((meta.bad || []).includes(VERSION)) throw new Error('this version failed to start from the offline copy before');
    const cache = await caches.open(CACHE);
    try {
      // no-cache：带着浏览器存着的版本记号去问，没变的回 304，不重下
      await Promise.all(FILES.map(async (u) => {
        const r = await fetch(new Request(u, { cache: 'no-cache' }));
        if (!r.ok) throw new Error(`${u}: ${r.status}`);
        await cache.put(u, r);
      }));
    } catch (e) {
      await caches.delete(CACHE); // 没取全：不留半份
      throw e;
    }
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith(PREFIX) && k !== CACHE && k !== META) await caches.delete(k);
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.mode === 'navigate') {
    if (url.pathname === '/' || url.pathname === '/index.html') event.respondWith(openPage(event));
    return;
  }
  if (url.pathname.startsWith('/static/')) event.respondWith(asset(req));
});

async function asset(req) {
  const hit = await (await caches.open(CACHE)).match(req, { ignoreVary: true });
  return hit || fetch(req);
}

function timed(p, ms) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error('timeout')), ms);
    p.then((v) => { clearTimeout(t); resolve(v); }, (e) => { clearTimeout(t); reject(e); });
  });
}

async function openPage(event) {
  const meta = await readMeta();
  // 页面按 / 存，地址里的 ?k=访问码、?lang= 这些不算（只对页面这样，别的文件照原样比）
  const cached = await (await caches.open(CACHE)).match('/', { ignoreVary: true });
  if (!cached) return fetch(event.request);
  const p = meta.pending;
  if (p && p.failed && p.v === VERSION) {
    try {
      const net = await timed(fetch(event.request), NET_MS);
      await giveUp(meta); // 先作废再给页面：页面一打开就会去登记，那时要已经记下这一版起不来过
      return net;
    } catch (e) { /* 网络也不通：照旧给缓存，等下次连得上再作废 */ }
  }
  meta.pending = { v: VERSION, t: Date.now(), client: event.resultingClientId || '' };
  event.waitUntil(writeMeta(meta));
  return cached;
}

// 缓存里这一版起不来：清掉缓存、注销，记下这一版（同一版不再装）。META 留着（bad 在里面）；服务那边的开关清离线副本时连它一起清
async function giveUp(meta) {
  meta.bad = (meta.bad || []).filter((v) => v !== VERSION).concat(VERSION).slice(-20);
  meta.pending = null;
  await writeMeta(meta);
  await self.registration.unregister();
  for (const k of await caches.keys()) if (k.startsWith(PREFIX) && k !== META) await caches.delete(k);
}

self.addEventListener('message', (event) => {
  const type = event.data && event.data.type;
  if (type !== 'booted' && type !== 'bootFailed') return;
  event.waitUntil((async () => {
    const meta = await readMeta();
    const p = meta.pending, from = event.source && event.source.id;
    if (!p || (p.client && from && p.client !== from)) return; // 别的标签页的启动，不是这一次
    if (type === 'booted') meta.pending = null;
    else p.failed = true;
    await writeMeta(meta);
  })());
});
