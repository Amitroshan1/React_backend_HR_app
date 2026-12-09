const CACHE = 'hrms-shell-v2';
const scope = new URL(self.registration.scope);
const index = new URL('index.html', scope).href;
const freshPaths = new Set(['version.json', 'sw.js']);
const backendPath = /^(?:api|static|select_role)(?:\/|$)/;

async function remember(request, response) {
  try {
    const cache = await caches.open(CACHE);
    await cache.put(request, response.clone());
  } catch {
    // Storage limits must not prevent a network response from loading.
  }
}

async function cached(request) {
  try {
    return await caches.match(request, { cacheName: CACHE });
  } catch {
    return undefined;
  }
}

function isHtml(response) {
  return (response.headers.get('content-type') || '').toLowerCase().includes('text/html');
}

async function navigationResponse(request, isEntryPage) {
  try {
    const response = await fetch(request, { cache: 'no-store' });
    if (isEntryPage && response.ok && !response.redirected && isHtml(response)) {
      await remember(index, response);
    }
    return response;
  } catch {
    return (await cached(index)) || new Response('The app is offline. Reconnect and reload.', {
      status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }
}

async function assetResponse(request) {
  const existing = await cached(request);
  if (existing) return existing;

  const response = await fetch(request);
  if (response.status === 200 && !response.redirected && !isHtml(response)) {
    await remember(request, response);
  }
  return response;
}

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    try {
      const response = await fetch(index, { cache: 'no-store' });
      if (response.ok && !response.redirected && isHtml(response)) await remember(index, response);
    } catch {
      // The worker can still replace the old cache-first policy.
    }
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    await caches.delete('hrms-shell-v1').catch(() => {});
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== scope.origin || !url.pathname.startsWith(scope.pathname)) return;
  const path = url.pathname.slice(scope.pathname.length);
  if (backendPath.test(path)) return;

  if (freshPaths.has(path)) {
    event.respondWith(fetch(request, { cache: 'no-store' }));
  } else if (request.mode === 'navigate' || path === 'index.html') {
    event.respondWith(navigationResponse(request, path === '' || path === 'index.html'));
  } else if (/^assets\/[^/]+-[\w-]{8,}\.[\w.]+$/.test(path)) {
    event.respondWith(assetResponse(request));
  }
});
