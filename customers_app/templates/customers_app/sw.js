{% load static %}{% load static_version %}
/* ==========================================================================
   BARKOL PWA SERVICE WORKER (2026 UI)
   Версия: barkol-pwa-v2.0.1
   ========================================================================== */

const CACHE_NAME = 'barkol-pwa-v2.0.1';
const OFFLINE_URL = '/offline/';

// Критические статические ресурсы для офлайн-старта и быстрого отклика
const PRECACHE_ASSETS = [
    OFFLINE_URL,
    '{% static "admin_templates/img/logo.png" %}',
    '{% static "favicon.png" %}',
    '{% static_version "customers_app/css/portal_tokens.css" %}',
    '{% static_version "customers_app/css/portal_ui.css" %}',
    '{% static_version "customers_app/js/theme_boot.js" %}',
    '{% static "customers_app/css/mobile_app.css" %}',
    '{% static "manifest.json" %}'
];

// УСТАНОВКА (INSTALL): Устойчивое кэширование базовой статики
self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then((cache) => Promise.allSettled(PRECACHE_ASSETS.map((asset) => cache.add(asset))))
            .then(() => self.skipWaiting())
    );
});

// АКТИВАЦИЯ (ACTIVATE): Очистка устаревших версий кэша
self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys()
            .then((cacheNames) => Promise.all(
                cacheNames
                    .filter((cacheName) => cacheName !== CACHE_NAME)
                    .map((cacheName) => caches.delete(cacheName))
            ))
            .then(() => self.clients.claim())
    );
});

// ОБРАБОТКА СЕТЕВЫХ ЗАПРОСОВ (FETCH)
self.addEventListener('fetch', (event) => {
    const { request } = event;

    // 1. Перехватываем только GET-запросы
    if (request.method !== 'GET') {
        return;
    }

    const url = new URL(request.url);

    // 2. Сторонние/кросс-доменные запросы не кэшируем
    if (url.origin !== self.location.origin) {
        return;
    }

    // 3. WebSocket (/ws/, /wss/), SSE и защищённые медиа-файлы (/media/) не перехватываем
    if (
        url.pathname.startsWith('/ws/') ||
        url.pathname.startsWith('/wss/') ||
        url.pathname.startsWith('/media/')
    ) {
        return;
    }

    // 4. API-эндпоинты и /admin/: строго Network Only (без отдачи устаревшего кэша)
    if (url.pathname.includes('/api/') || url.pathname.startsWith('/admin/')) {
        event.respondWith(
            fetch(request).catch(() => new Response(
                JSON.stringify({ error: 'offline' }),
                {
                    status: 503,
                    statusText: 'Service Unavailable',
                    headers: { 'Content-Type': 'application/json; charset=utf-8' }
                }
            ))
        );
        return;
    }

    // 5. Навигационные запросы (HTML): Network First -> Fallback Offline
    if (request.mode === 'navigate') {
        event.respondWith(
            fetch(request).catch(async () => {
                const cache = await caches.open(CACHE_NAME);
                const cachedResponse = await cache.match(request);
                if (cachedResponse) {
                    return cachedResponse;
                }
                const offlineResponse = await cache.match(OFFLINE_URL);
                return offlineResponse || new Response(
                    '<html><body><h2>Офлайн режим</h2><p>Соединение с сервером отсутствует.</p></body></html>',
                    {
                        status: 503,
                        statusText: 'Service Unavailable',
                        headers: { 'Content-Type': 'text/html; charset=utf-8' }
                    }
                );
            })
        );
        return;
    }

    // 6. Статические ресурсы (/static/): Stale-While-Revalidate
    if (url.pathname.startsWith('/static/')) {
        event.respondWith(
            caches.match(request).then((cachedResponse) => {
                const fetchPromise = fetch(request)
                    .then((networkResponse) => {
                        if (networkResponse && networkResponse.status === 200) {
                            const responseClone = networkResponse.clone();
                            caches.open(CACHE_NAME).then((cache) => cache.put(request, responseClone));
                        }
                        return networkResponse;
                    })
                    .catch(() => cachedResponse);

                return cachedResponse || fetchPromise;
            })
        );
        return;
    }

    // 7. Прочие запросы того же origin: Network with Cache Fallback
    event.respondWith(
        fetch(request).catch(async () => {
            const cached = await caches.match(request);
            return cached || new Response(null, { status: 504, statusText: 'Gateway Timeout' });
        })
    );
});

// ОБРАБОТКА WEB PUSH УВЕДОМЛЕНИЙ
self.addEventListener('push', (event) => {
    let data = {
        title: 'Портал БАРКОЛ',
        body: 'Новое системное уведомление',
        url: '/',
        icon: '{% static "android/mipmap-xxhdpi/ic_launcher.png" %}',
        badge: '{% static "android/mipmap-mdpi/ic_launcher.png" %}'
    };

    if (event.data) {
        try {
            data = Object.assign(data, event.data.json());
        } catch {
            data.body = event.data.text();
        }
    }

    const options = {
        body: data.body,
        icon: data.icon,
        badge: data.badge,
        data: { url: data.url },
        vibrate: [100, 50, 100],
        actions: data.actions || []
    };

    event.waitUntil(
        self.registration.showNotification(data.title, options)
    );
});

// КЛИК ПО УВЕДОМЛЕНИЮ
self.addEventListener('notificationclick', (event) => {
    event.notification.close();
    const targetUrl = event.notification.data?.url || '/';

    event.waitUntil(
        clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
            for (const client of clientList) {
                if (client.url === targetUrl && 'focus' in client) {
                    return client.focus();
                }
            }
            if (clients.openWindow) {
                return clients.openWindow(targetUrl);
            }
            return undefined;
        })
    );
});
