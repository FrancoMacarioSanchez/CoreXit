/*
 * CoreX Hub como PWA: registra el service worker y maneja las notificaciones push.
 * API: CorexPush.estado(), .activar(), .desactivar(), .probar(), .instalar()
 */
(function () {
    'use strict';
    const meta = n => (document.querySelector(`meta[name="${n}"]`) || {}).content || '';
    const VAPID = meta('corex-vapid');
    const soportaSW = 'serviceWorker' in navigator;
    const soportaPush = soportaSW && 'PushManager' in window && 'Notification' in window;
    const esIOS = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    const instalada = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
    let promptInstalar = null;
    let registro = null;

    function b64aBytes(b64) {
        const s = atob(b64.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - b64.length % 4) % 4));
        return Uint8Array.from(s, c => c.charCodeAt(0));
    }

    async function api(url, datos) {
        const r = await fetch(url, {
            method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': meta('corex-csrf') },
            body: JSON.stringify(datos || {}),
        });
        let cuerpo = {};
        try { cuerpo = await r.json(); } catch (e) { /* vacío */ }
        if (!r.ok) throw new Error(cuerpo.error || `Error ${r.status}`);
        return cuerpo;
    }

    function nombreDispositivo() {
        const ua = navigator.userAgent;
        const so = /iphone/i.test(ua) ? 'iPhone' : /ipad/i.test(ua) || esIOS ? 'iPad' : /android/i.test(ua) ? 'Android'
            : /windows/i.test(ua) ? 'Windows' : /mac os/i.test(ua) ? 'Mac' : /linux/i.test(ua) ? 'Linux' : 'Dispositivo';
        const nav = /edg\//i.test(ua) ? 'Edge' : /opr\//i.test(ua) ? 'Opera' : /firefox/i.test(ua) ? 'Firefox'
            : /chrome|crios/i.test(ua) ? 'Chrome' : /safari/i.test(ua) ? 'Safari' : 'Navegador';
        return `${so} · ${nav}${instalada ? ' (app)' : ''}`;
    }

    async function listo() {
        if (!soportaSW) return null;
        if (!registro) registro = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
        return navigator.serviceWorker.ready;
    }

    /** 'sin-soporte' | 'instalar-ios' | 'sin-configurar' | 'bloqueadas' | 'apagadas' | 'activas' */
    async function estado() {
        if (!soportaPush) return esIOS && !instalada ? 'instalar-ios' : 'sin-soporte';
        if (!VAPID) return 'sin-configurar';
        if (Notification.permission === 'denied') return 'bloqueadas';
        const reg = await listo();
        const sub = reg && await reg.pushManager.getSubscription();
        return sub && Notification.permission === 'granted' ? 'activas' : 'apagadas';
    }

    async function activar() {
        if (!soportaPush) throw new Error(esIOS ? 'En iPhone primero agregá CoreX a la pantalla de inicio.' : 'Este navegador no admite notificaciones.');
        if (!VAPID) throw new Error('Las notificaciones todavía no están configuradas en el servidor.');
        const permiso = await Notification.requestPermission();
        if (permiso !== 'granted') throw new Error('No diste permiso para mostrar notificaciones.');
        const reg = await listo();
        let sub = await reg.pushManager.getSubscription();
        if (sub) {
            // Si cambió la clave del servidor, hay que suscribirse de nuevo
            const actual = sub.options && sub.options.applicationServerKey;
            if (actual && btoa(String.fromCharCode(...new Uint8Array(actual))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '') !== VAPID) {
                await sub.unsubscribe();
                sub = null;
            }
        }
        if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64aBytes(VAPID) });
        await api('/notificaciones/suscribir/', { suscripcion: sub.toJSON(), dispositivo: nombreDispositivo() });
        refrescar();
        return true;
    }

    async function desactivar() {
        const reg = await listo();
        const sub = reg && await reg.pushManager.getSubscription();
        if (sub) {
            await api('/notificaciones/desuscribir/', { endpoint: sub.endpoint }).catch(() => {});
            await sub.unsubscribe();
        }
        refrescar();
    }

    async function endpointActual() {
        if (!soportaPush) return null;
        const reg = await listo();
        const sub = reg && await reg.pushManager.getSubscription();
        return sub ? sub.endpoint : null;
    }

    const probar = () => api('/notificaciones/probar/');

    async function instalar() {
        if (!promptInstalar) return false;
        promptInstalar.prompt();
        const r = await promptInstalar.userChoice;
        promptInstalar = null;
        refrescar();
        return r.outcome === 'accepted';
    }

    // Campana del encabezado: punto si las notificaciones no están activas en este dispositivo
    async function refrescar() {
        const e = await estado().catch(() => 'sin-soporte');
        document.querySelectorAll('[data-push-campana]').forEach(el => {
            el.dataset.estado = e;
            const punto = el.querySelector('[data-push-punto]');
            if (punto) punto.hidden = !(e === 'apagadas' || e === 'instalar-ios');
            el.title = { activas: 'Notificaciones activas', apagadas: 'Activá las notificaciones', bloqueadas: 'Notificaciones bloqueadas',
                'instalar-ios': 'Instalá la app para recibir notificaciones' }[e] || 'Notificaciones';
        });
        document.dispatchEvent(new CustomEvent('corex-push', { detail: { estado: e, puedeInstalar: !!promptInstalar, instalada, esIOS } }));
        return e;
    }

    window.addEventListener('beforeinstallprompt', ev => { ev.preventDefault(); promptInstalar = ev; refrescar(); });
    window.addEventListener('appinstalled', () => { promptInstalar = null; refrescar(); });

    // Al volver a la app se limpia el contador del ícono (el Correo lo maneja por su cuenta)
    function limpiarBadge() {
        if ('clearAppBadge' in navigator && document.visibilityState === 'visible' && !location.pathname.startsWith('/correo/')) {
            navigator.clearAppBadge().catch(() => {});
        }
    }
    document.addEventListener('visibilitychange', limpiarBadge);

    window.CorexPush = { estado, activar, desactivar, probar, instalar, endpointActual, refrescar,
        get puedeInstalar() { return !!promptInstalar; }, instalada, esIOS };

    if (soportaSW) {
        const iniciar = () => listo().then(refrescar).catch(err => console.warn('[CoreX] service worker:', err));
        document.readyState === 'complete' ? iniciar() : window.addEventListener('load', iniciar);
    }
    limpiarBadge();
})();
