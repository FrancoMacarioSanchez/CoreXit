/* Service worker del Hub de CoreX: notificaciones push y pantalla sin conexión. Versión {{ version }} */
const CACHE = 'corex-hub-{{ version }}';
const PRECARGA = ['/offline/', '/static/notificaciones/icono-192.png', '/static/notificaciones/badge-96.png'];

self.addEventListener('install', e => {
    e.waitUntil(caches.open(CACHE).then(c => c.addAll(PRECARGA)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
    e.waitUntil(
        caches.keys()
            .then(claves => Promise.all(claves.filter(k => k.startsWith('corex-hub-') && k !== CACHE).map(k => caches.delete(k))))
            .then(() => self.clients.claim())
    );
});

// Páginas: siempre de la red (datos frescos). Si no hay conexión, la pantalla «sin conexión».
self.addEventListener('fetch', e => {
    const r = e.request;
    if (r.method !== 'GET') return;
    if (r.mode === 'navigate') {
        e.respondWith(fetch(r).catch(() => caches.match('/offline/')));
        return;
    }
    const url = new URL(r.url);
    if (url.origin === location.origin && url.pathname.startsWith('/static/notificaciones/')) {
        e.respondWith(caches.match(r).then(c => c || fetch(r)));
    }
});

self.addEventListener('push', e => {
    let d = {};
    try { d = e.data ? e.data.json() : {}; } catch (err) { d = { titulo: 'CoreX', cuerpo: e.data ? e.data.text() : '' }; }
    const tareas = [
        self.registration.showNotification(d.titulo || 'CoreX', {
            body: d.cuerpo || '',
            icon: d.icono || '/static/notificaciones/icono-192.png',
            badge: d.badge || '/static/notificaciones/badge-96.png',
            tag: d.tag || undefined,
            renotify: !!d.tag,
            timestamp: Date.now(),
            data: { url: d.url || '/' },
        }),
    ];
    if (typeof d.contador === 'number' && self.navigator && 'setAppBadge' in self.navigator) {
        tareas.push(d.contador > 0 ? self.navigator.setAppBadge(d.contador) : self.navigator.clearAppBadge());
    }
    e.waitUntil(Promise.all(tareas).catch(() => {}));
});

// Tocar la notificación: abre (o enfoca) el Hub en la página del evento
self.addEventListener('notificationclick', e => {
    e.notification.close();
    const destino = new URL((e.notification.data && e.notification.data.url) || '/', location.origin).href;
    e.waitUntil((async () => {
        const ventanas = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
        for (const v of ventanas) {
            if (new URL(v.url).origin === location.origin && 'focus' in v) {
                await v.focus();
                if ('navigate' in v) return v.navigate(destino);
                return;
            }
        }
        return self.clients.openWindow(destino);
    })());
});

// Si el navegador renueva la suscripción, la volvemos a registrar en el Hub
self.addEventListener('pushsubscriptionchange', e => {
    e.waitUntil((async () => {
        const clave = '{{ vapid_publica }}';
        if (!clave) return;
        const raw = atob(clave.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - clave.length % 4) % 4));
        const sub = await self.registration.pushManager.subscribe({
            userVisibleOnly: true, applicationServerKey: Uint8Array.from(raw, c => c.charCodeAt(0)),
        });
        await fetch('/notificaciones/renovar/', {
            method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ anterior: e.oldSubscription ? e.oldSubscription.endpoint : null, nueva: sub.toJSON() }),
        });
    })());
});
