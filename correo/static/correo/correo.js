/* Correo CoreX — app de una sola página (estilo Mail de iOS + funciones de Gmail) */
(function () {
    'use strict';
    const CFG = JSON.parse(document.getElementById('correo-config').textContent);
    const CSRF = document.getElementById('csrf').value;
    const $ = (s, el = document) => el.querySelector(s);
    const $$ = (s, el = document) => [...el.querySelectorAll(s)];
    const app = $('#app');
    const ICONOS = { inbox: 'i-inbox', starred: 'i-star', sent: 'i-sent', drafts: 'i-drafts', archive: 'i-archive', junk: 'i-junk', trash: 'i-trash', otra: 'i-folder' };

    const S = {
        carpetas: [], carpeta: 'inbox', pagina: 1, q: '', soloNoLeidos: false,
        mensajes: [], hayMas: false, abierto: null, actual: null,
        editando: false, elegidos: new Set(), noLeidos: null, ultimaActualizacion: Date.now(),
    };

    /* ------------------------------------------------------------ utilidades */
    function esc(t) { return String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
    function ico(id) { return `<svg><use href="#${id}"/></svg>`; }
    function colorDe(texto) {
        const paletas = [['#5ac8fa', '#007aff'], ['#ff9f0a', '#ff6b00'], ['#34c759', '#248a3d'], ['#bf5af2', '#8944ab'], ['#ff375f', '#d70015'], ['#64d2ff', '#0071a4'], ['#ffd60a', '#c79200'], ['#8e8e93', '#48484a']];
        let h = 0;
        for (const c of texto || '?') h = (h * 31 + c.charCodeAt(0)) >>> 0;
        const [a, b] = paletas[h % paletas.length];
        return `linear-gradient(180deg, ${a}, ${b})`;
    }
    function iniciales(nombre, email) {
        const base = (nombre || email || '?').replace(/["']/g, '').trim();
        const partes = base.split(/[\s.@_-]+/).filter(Boolean);
        return ((partes[0] || '?')[0] + (partes.length > 1 && nombre ? partes[1][0] : '')).toUpperCase();
    }
    function avatar(p) {
        return `<span class="avatar" style="background:${colorDe(p.email || p.nombre)}">${esc(iniciales(p.nombre, p.email))}</span>`;
    }
    function quien(p) { return p ? (p.nombre || p.email || '(sin remitente)') : ''; }
    function fechaCorta(iso) {
        if (!iso) return '';
        const d = new Date(iso), hoy = new Date();
        const dias = Math.floor((new Date(hoy.toDateString()) - new Date(d.toDateString())) / 864e5);
        if (dias === 0) return d.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' });
        if (dias === 1) return 'Ayer';
        if (dias < 7) return d.toLocaleDateString('es-AR', { weekday: 'long' }).replace(/^\w/, c => c.toUpperCase());
        return d.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: '2-digit' });
    }
    function fechaLarga(iso) {
        if (!iso) return '';
        return new Date(iso).toLocaleString('es-AR', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
    }
    function tamano(b) { return b < 1024 ? b + ' B' : b < 1048576 ? (b / 1024).toFixed(0) + ' KB' : (b / 1048576).toFixed(1) + ' MB'; }
    function nombreCarpeta(id) { const c = S.carpetas.find(x => x.id === id); return c ? c.nombre : 'Recibidos'; }

    async function pedir(url, opciones = {}) {
        const o = { credentials: 'same-origin', headers: { 'X-CSRFToken': CSRF, ...(opciones.headers || {}) }, ...opciones };
        if (o.json) { o.body = JSON.stringify(o.json); o.headers['Content-Type'] = 'application/json'; delete o.json; }
        let r;
        try { r = await fetch(url, o); } catch (e) { throw new Error('Sin conexión. Revisá internet.'); }
        let datos = {};
        try { datos = await r.json(); } catch (e) { /* respuesta vacía */ }
        if (r.status === 401) { location.href = '/login/?next=/correo/'; throw new Error(datos.error || 'Sesión vencida'); }
        if (!r.ok) throw new Error(datos.error || 'Algo salió mal.');
        return datos;
    }

    let toastTimer;
    function aviso(texto, { cargando = false, deshacer = null, ms = 2800 } = {}) {
        const t = $('#toast');
        t.innerHTML = (cargando ? '<span class="spinner"></span>' : '') + `<span>${esc(texto)}</span>` + (deshacer ? '<button type="button">Deshacer</button>' : '');
        if (deshacer) t.querySelector('button').onclick = () => { t.classList.remove('visible'); deshacer(); };
        t.classList.add('visible');
        clearTimeout(toastTimer);
        if (!cargando) toastTimer = setTimeout(() => t.classList.remove('visible'), ms);
    }

    /* ------------------------------------------------------------ tema */
    const mqOscuro = matchMedia('(prefers-color-scheme: dark)');
    function aplicarTema(t) {
        document.documentElement.dataset.tema = t;
        document.documentElement.dataset.sistema = mqOscuro.matches ? 'dark' : 'light';
        try { localStorage.setItem('correo-tema', t); } catch (e) { /* */ }
    }
    mqOscuro.addEventListener('change', () => aplicarTema(document.documentElement.dataset.tema));
    aplicarTema(document.documentElement.dataset.tema || 'auto');

    /* ------------------------------------------------------------ hojas */
    function abrirHoja(hoja, velo) {
        velo.hidden = false; hoja.hidden = false;
        requestAnimationFrame(() => requestAnimationFrame(() => { velo.classList.add('abierto'); hoja.classList.add('abierta'); }));
    }
    function cerrarHoja(hoja, velo) {
        velo.classList.remove('abierto'); hoja.classList.remove('abierta');
        setTimeout(() => { hoja.hidden = true; velo.hidden = true; }, 450);
    }
    function hojaAcciones(titulo, opciones) {
        return new Promise(resolver => {
            const h = $('#acciones'), v = $('#velo-acciones');
            h.innerHTML = `<div class="bloque">${titulo ? `<p>${esc(titulo)}</p>` : ''}${opciones.map((o, i) =>
                `<button type="button" data-i="${i}" class="${o.rojo ? 'rojo' : ''}">${esc(o.texto)}</button>`).join('')}</div>
                <button type="button" class="cancelar" data-i="-1">Cancelar</button>`;
            const cerrar = valor => { cerrarHoja(h, v); resolver(valor); };
            h.onclick = e => { const b = e.target.closest('button'); if (b) cerrar(+b.dataset.i >= 0 ? opciones[+b.dataset.i].valor : null); };
            v.onclick = () => cerrar(null);
            abrirHoja(h, v);
        });
    }

    /* ------------------------------------------------------------ navegación */
    function irA(vista) { app.dataset.vista = vista; }
    function actualizarHash() {
        const h = '#/' + S.carpeta + (S.abierto ? '/' + S.abierto : '');
        if (location.hash !== h) history.replaceState(null, '', h);
    }
    // botón «atrás» del celular: vuelve de mensaje a lista y de lista a buzones
    addEventListener('popstate', () => {
        if (app.dataset.vista === 'lector') cerrarMensaje();
        else if (app.dataset.vista === 'lista' && innerWidth < 760) irA('buzones');
    });
    function empujarHistoria() { history.pushState({ correo: 1 }, '', location.hash); }

    /* ------------------------------------------------------------ buzones */
    async function cargarCarpetas() {
        const { carpetas } = await pedir('/correo/api/carpetas/');
        S.carpetas = carpetas;
        const fila = c => `<button class="fila-buzon ${c.id === S.carpeta ? 'activa' : ''}" data-carpeta="${esc(c.id)}">
            <svg class="ico azul"><use href="#${ICONOS[c.tipo] || 'i-folder'}"/></svg><span>${esc(c.nombre)}</span>
            <em>${c.no_leidos || (c.tipo === 'drafts' && c.total) || ''}</em><svg class="chev"><use href="#i-back"/></svg></button>`;
        $('#lista-buzones').innerHTML = carpetas.filter(c => c.tipo !== 'otra').map(fila).join('');
        const otras = carpetas.filter(c => c.tipo === 'otra');
        $('#lista-otras').hidden = !otras.length;
        $('#lista-otras').innerHTML = otras.map(fila).join('');
        const inbox = carpetas.find(c => c.id === 'inbox');
        const n = inbox ? inbox.no_leidos : 0;
        if (S.noLeidos !== null && n > S.noLeidos && S.carpeta === 'inbox' && !S.q && S.pagina === 1) nuevosMensajes();
        S.noLeidos = n;
        document.title = (n ? `(${n}) ` : '') + 'Correo · CoreX';
        if ('setAppBadge' in navigator) (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => {});
        estadoInferior();
    }
    $('#app').addEventListener('click', e => {
        const b = e.target.closest('[data-carpeta]');
        if (!b) return;
        cambiarCarpeta(b.dataset.carpeta);
    });
    function cambiarCarpeta(id) {
        S.carpeta = id; S.pagina = 1; S.q = ''; $('#buscar').value = ''; S.abierto = null;
        salirEdicion();
        $$('.fila-buzon').forEach(b => b.classList.toggle('activa', b.dataset.carpeta === id));
        $('#titulo-carpeta').textContent = $('#titulo-chico').textContent = nombreCarpeta(id);
        $('#volver-a').textContent = nombreCarpeta(id);
        mostrarVacioLector();
        irA('lista');
        cargarLista();
        actualizarHash();
    }

    /* ------------------------------------------------------------ lista */
    function esqueleto() { $('#filas').innerHTML = Array.from({ length: 8 }, () => '<div class="esqueleto"></div>').join(''); }

    async function cargarLista({ silencioso = false, agregar = false } = {}) {
        if (!silencioso && !agregar) esqueleto();
        const params = new URLSearchParams({ carpeta: S.carpeta, pagina: S.pagina });
        if (S.q) params.set('q', S.q);
        try {
            const d = await pedir('/correo/api/mensajes/?' + params);
            S.mensajes = agregar ? S.mensajes.concat(d.mensajes) : d.mensajes;
            S.hayMas = d.hay_mas;
            S.total = d.total;
            S.ultimaActualizacion = Date.now();
            pintarLista(!silencioso);
        } catch (e) {
            $('#filas').innerHTML = '';
            const v = $('#vacio');
            v.hidden = false;
            v.innerHTML = `${ico('i-junk')}<p>${esc(e.message)}</p>`;
        }
        estadoInferior();
    }

    function filaHTML(m, i) {
        const enviados = S.carpeta === 'sent' || S.carpeta === 'drafts';
        const persona = enviados ? (m.para[0] || { nombre: '', email: '' }) : m.de;
        const nombre = enviados ? 'Para: ' + (m.para.map(quien).join(', ') || '—') : quien(m.de);
        const marcas = (m.adjuntos ? ico('i-clip') : '') + (m.destacado ? `<svg class="estrella"><use href="#i-star-f"/></svg>` : '');
        const der = S.carpeta === 'trash' || S.carpeta === 'junk'
            ? `<span class="rojo">${ico('i-trash')}</span>`
            : `<span class="naranja">${ico('i-star')}</span><span class="violeta">${ico('i-archive')}</span>`;
        return `<div class="fila entrando ${m.leido ? '' : 'no-leido'} ${S.abierto === m.uid ? 'activa' : ''} ${S.elegidos.has(m.uid) ? 'elegida' : ''}" data-uid="${m.uid}" role="listitem" style="--i:${i}">
            <div class="fila-fondo"><div class="izq">${ico(m.leido ? 'i-envelope' : 'i-envelope-open')}</div><div class="der">${der}</div></div>
            <div class="fila-frente">
                <div><div class="punto"></div><div class="sel">${ico('i-check')}</div></div>
                ${avatar(persona)}
                <div class="fila-info">
                    <div class="fila-l1"><span class="fila-de">${esc(nombre)}</span><span class="fila-fecha">${esc(fechaCorta(m.fecha))}<svg class="chev" style="transform:rotate(180deg)"><use href="#i-back"/></svg></span></div>
                    <div class="fila-asunto">${esc(m.asunto || '(sin asunto)')}</div>
                    <div class="fila-snippet">${esc(m.snippet || ' ')}</div>
                </div>
                <div class="fila-marcas">${marcas}</div>
                <div class="fila-rapidas">
                    <button type="button" data-rapida="archivar" title="Archivar">${ico('i-archive')}</button>
                    <button type="button" data-rapida="papelera" title="Papelera">${ico('i-trash')}</button>
                    <button type="button" data-rapida="leido" title="${m.leido ? 'Marcar como no leído' : 'Marcar como leído'}">${ico(m.leido ? 'i-envelope' : 'i-envelope-open')}</button>
                    <button type="button" data-rapida="destacar" title="Destacar">${ico(m.destacado ? 'i-star-f' : 'i-star')}</button>
                </div>
            </div>
        </div>`;
    }

    function pintarLista(animar = true) {
        const lista = S.soloNoLeidos ? S.mensajes.filter(m => !m.leido) : S.mensajes;
        const cont = $('#filas');
        cont.innerHTML = lista.map(filaHTML).join('');
        if (!animar) $$('.fila', cont).forEach(f => f.classList.remove('entrando'));
        const v = $('#vacio');
        v.hidden = lista.length > 0;
        if (!lista.length) v.innerHTML = `${ico(S.q ? 'i-search' : 'i-inbox')}<p>${S.q ? 'No hay resultados para «' + esc(S.q) + '».' : S.soloNoLeidos ? 'No hay mensajes sin leer.' : 'No hay mensajes.'}</p>`;
        $('#cargar-mas').hidden = !S.hayMas;
        $$('.fila', cont).forEach(prepararGestos);
    }

    function estadoInferior() {
        const seg = Math.round((Date.now() - S.ultimaActualizacion) / 1000);
        $('#estado-1').textContent = seg < 50 ? 'Actualizado recién' : `Actualizado hace ${Math.round(seg / 60)} min`;
        const n = S.carpeta === 'inbox' ? S.noLeidos : S.mensajes.filter(m => !m.leido).length;
        $('#estado-2').textContent = S.soloNoLeidos ? 'Solo no leídos' : n ? `${n} sin leer` : '';
    }
    setInterval(estadoInferior, 30000);

    $('#filas').addEventListener('click', e => {
        const fila = e.target.closest('.fila');
        if (!fila || fila.dataset.arrastrado) { if (fila) delete fila.dataset.arrastrado; return; }
        const uid = +fila.dataset.uid;
        const rapida = e.target.closest('[data-rapida]');
        if (rapida) { e.stopPropagation(); accionRapida(uid, rapida.dataset.rapida); return; }
        if (S.editando) { alternarElegido(uid); return; }
        if (S.carpeta === 'drafts') { editarBorrador(uid); return; }
        abrirMensaje(uid);
    });
    $('#cargar-mas').onclick = () => { S.pagina += 1; cargarLista({ agregar: true }); };

    let buscarTimer;
    $('#buscar').addEventListener('input', e => {
        clearTimeout(buscarTimer);
        buscarTimer = setTimeout(() => { S.q = e.target.value.trim(); S.pagina = 1; cargarLista(); }, 350);
    });

    // título grande -> título chico al scrollear (como iOS)
    $$('.scroll').forEach(sc => sc.addEventListener('scroll', () => {
        sc.parentElement.querySelector('.barra').classList.toggle('borde', sc.scrollTop > 40);
        if (sc.id === 'scroll-lista' && S.hayMas && sc.scrollTop + sc.clientHeight > sc.scrollHeight - 300 && !S.cargandoMas) {
            S.cargandoMas = true; S.pagina += 1;
            cargarLista({ agregar: true }).finally(() => { S.cargandoMas = false; });
        }
    }, { passive: true }));

    /* ------------------------------------------------------------ gestos (deslizar filas) */
    function prepararGestos(fila) {
        const frente = fila.querySelector('.fila-frente');
        let x0 = 0, y0 = 0, dx = 0, activo = false, horizontal = null;
        frente.addEventListener('pointerdown', e => {
            if (e.pointerType === 'mouse' || S.editando) return;
            x0 = e.clientX; y0 = e.clientY; dx = 0; activo = true; horizontal = null;
            frente.style.transition = 'none';
        });
        frente.addEventListener('pointermove', e => {
            if (!activo) return;
            const mx = e.clientX - x0, my = e.clientY - y0;
            if (horizontal === null && (Math.abs(mx) > 8 || Math.abs(my) > 8)) {
                horizontal = Math.abs(mx) > Math.abs(my);
                if (horizontal) { frente.setPointerCapture(e.pointerId); fila.classList.add('arrastrando'); }
            }
            if (!horizontal) return;
            dx = mx;
            const ancho = fila.offsetWidth;
            const res = Math.abs(dx) > ancho * .6 ? (Math.abs(dx) - ancho * .6) * .3 + ancho * .6 : Math.abs(dx);
            frente.style.transform = `translateX(${Math.sign(dx) * res}px)`;
        });
        const soltar = () => {
            if (!activo) return;
            activo = false;
            frente.style.transition = '';
            setTimeout(() => fila.classList.remove('arrastrando'), 320);
            if (!horizontal) return;
            fila.dataset.arrastrado = '1';
            const ancho = fila.offsetWidth, uid = +fila.dataset.uid;
            if (dx > ancho * .35) { frente.style.transform = ''; accionRapida(uid, 'leido'); }
            else if (dx < -ancho * .55) { accionRapida(uid, S.carpeta === 'trash' || S.carpeta === 'junk' ? 'eliminar' : 'archivar'); }
            else if (dx < -ancho * .25 && !(S.carpeta === 'trash' || S.carpeta === 'junk')) {
                frente.style.transform = ''; accionRapida(uid, 'destacar');
            } else frente.style.transform = '';
            setTimeout(() => delete fila.dataset.arrastrado, 50);
        };
        frente.addEventListener('pointerup', soltar);
        frente.addEventListener('pointercancel', soltar);
    }

    /* ------------------------------------------------------------ tirar para actualizar */
    (function () {
        const sc = $('#scroll-lista'), ptr = $('#ptr');
        let y0 = null;
        sc.addEventListener('touchstart', e => { y0 = sc.scrollTop <= 0 ? e.touches[0].clientY : null; }, { passive: true });
        sc.addEventListener('touchmove', e => {
            if (y0 === null) return;
            const d = e.touches[0].clientY - y0;
            if (d > 0) ptr.style.height = Math.min(d * .45, 70) + 'px';
        }, { passive: true });
        sc.addEventListener('touchend', async () => {
            if (y0 === null) return;
            const h = parseFloat(ptr.style.height || 0);
            ptr.style.height = '';
            y0 = null;
            if (h >= 55) { ptr.classList.add('activo'); await refrescar(); ptr.classList.remove('activo'); }
        });
    })();

    async function refrescar() {
        await Promise.all([cargarCarpetas().catch(() => {}), cargarLista({ silencioso: true })]);
    }

    /* ------------------------------------------------------------ acciones */
    function buscarMensaje(uid) { return S.mensajes.find(m => m.uid === uid); }

    async function accion(uids, nombre, extra = {}) {
        return pedir('/correo/api/accion/', { method: 'POST', json: { carpeta: S.carpeta, uids, accion: nombre, ...extra } });
    }

    function sacarDeLista(uids) {
        uids.forEach(uid => {
            const f = $(`.fila[data-uid="${uid}"]`);
            if (f) { f.style.height = f.offsetHeight + 'px'; requestAnimationFrame(() => f.classList.add('saliendo')); }
        });
        setTimeout(() => { S.mensajes = S.mensajes.filter(m => !uids.includes(m.uid)); pintarLista(false); }, 380);
        if (uids.includes(S.abierto)) {
            const idx = S.mensajes.findIndex(m => m.uid === S.abierto);
            const sig = S.mensajes.slice(idx + 1).find(m => !uids.includes(m.uid)) || S.mensajes.slice(0, idx).reverse().find(m => !uids.includes(m.uid));
            if (sig && innerWidth >= 760) abrirMensaje(sig.uid); else cerrarMensaje();
        }
    }

    async function accionRapida(uid, nombre) {
        const m = buscarMensaje(uid);
        if (!m) return;
        try {
            if (nombre === 'leido') {
                const valor = !m.leido;
                m.leido = valor; pintarLista(false);
                await accion([uid], valor ? 'leido' : 'no_leido');
            } else if (nombre === 'destacar') {
                m.destacado = !m.destacado; pintarLista(false);
                if (S.actual && S.actual.uid === uid) { S.actual.destacado = m.destacado; pintarEstrella(); }
                await accion([uid], m.destacado ? 'destacar' : 'quitar_destacado');
                if (S.carpeta === 'starred' && !m.destacado) sacarDeLista([uid]);
            } else {
                const destino = { archivar: 'archive', papelera: 'trash', spam: 'junk' }[nombre];
                const textos = { archivar: 'Archivado', papelera: 'Movido a la papelera', spam: 'Marcado como spam', eliminar: 'Eliminado' };
                sacarDeLista([uid]);
                await accion([uid], nombre === 'eliminar' ? 'eliminar' : nombre);
                aviso(textos[nombre], destino ? {
                    deshacer: async () => {
                        await pedir('/correo/api/accion/', { method: 'POST', json: { carpeta: destino, uids: [uid], accion: 'mover', destino: S.carpeta === 'starred' ? 'inbox' : S.carpeta } }).catch(() => {});
                        cargarLista({ silencioso: true });
                    },
                } : {});
            }
            cargarCarpetas().catch(() => {});
        } catch (e) { aviso(e.message); cargarLista({ silencioso: true }); }
    }

    /* edición (selección múltiple) */
    function alternarElegido(uid) {
        S.elegidos.has(uid) ? S.elegidos.delete(uid) : S.elegidos.add(uid);
        const f = $(`.fila[data-uid="${uid}"]`);
        if (f) f.classList.toggle('elegida', S.elegidos.has(uid));
        $('#titulo-chico').textContent = S.elegidos.size ? `${S.elegidos.size} seleccionados` : nombreCarpeta(S.carpeta);
    }
    function entrarEdicion() {
        S.editando = true; S.elegidos.clear();
        $('.lista').classList.add('editando');
        $('#btn-editar').textContent = 'OK';
        $('#barra-lista').hidden = true; $('#barra-edicion').hidden = false;
    }
    function salirEdicion() {
        S.editando = false; S.elegidos.clear();
        $('.lista').classList.remove('editando');
        $('#btn-editar').textContent = 'Editar';
        $('#barra-lista').hidden = false; $('#barra-edicion').hidden = true;
        $$('.fila.elegida').forEach(f => f.classList.remove('elegida'));
        $('#titulo-chico').textContent = nombreCarpeta(S.carpeta);
    }
    async function accionSeleccion(nombre) {
        const uids = [...S.elegidos];
        if (!uids.length) { aviso('Elegí uno o más mensajes'); return; }
        try {
            if (nombre === 'marcar') {
                const valor = await hojaAcciones(null, [
                    { texto: 'Marcar como leídos', valor: 'leido' }, { texto: 'Marcar como no leídos', valor: 'no_leido' },
                    { texto: 'Destacar', valor: 'destacar' }, { texto: 'Mover a spam', valor: 'spam' }]);
                if (!valor) return;
                await accion(uids, valor);
                if (valor === 'spam') sacarDeLista(uids);
                else cargarLista({ silencioso: true });
            } else {
                sacarDeLista(uids);
                await accion(uids, S.carpeta === 'trash' && nombre === 'papelera' ? 'eliminar' : nombre);
                aviso(nombre === 'archivar' ? `${uids.length} archivados` : `${uids.length} en la papelera`);
            }
            salirEdicion();
            cargarCarpetas().catch(() => {});
        } catch (e) { aviso(e.message); }
    }

    /* ------------------------------------------------------------ lector */
    function mostrarVacioLector() {
        S.abierto = null; S.actual = null;
        $('#mensaje').hidden = true; $('#sin-mensaje').hidden = false;
        $$('#barra-lector button').forEach(b => { if (b.dataset.accion !== 'redactar') b.disabled = true; });
        $$('.fila.activa').forEach(f => f.classList.remove('activa'));
    }
    function cerrarMensaje() {
        irA('lista');
        setTimeout(mostrarVacioLector, innerWidth < 760 ? 450 : 0);
        S.abierto = null;
        actualizarHash();
    }

    function pintarEstrella() {
        const b = $('.m-asunto button');
        if (b) { b.classList.toggle('on', !!S.actual.destacado); b.innerHTML = ico(S.actual.destacado ? 'i-star-f' : 'i-star'); }
        const t = $('[data-accion="m-destacar"]');
        if (t) t.innerHTML = ico(S.actual && S.actual.destacado ? 'i-star-f' : 'i-star');
    }

    async function abrirMensaje(uid, { imagenes = false } = {}) {
        const yaAbierto = app.dataset.vista === 'lector';
        S.abierto = uid;
        $$('.fila').forEach(f => f.classList.toggle('activa', +f.dataset.uid === uid));
        if (innerWidth < 760 && !yaAbierto) empujarHistoria();
        irA('lector');
        actualizarHash();
        const art = $('#mensaje');
        $('#sin-mensaje').hidden = true;
        art.hidden = false;
        if (!imagenes) art.innerHTML = '<div class="esqueleto" style="margin:20px 0;height:60px"></div><div class="esqueleto" style="margin:0;height:300px"></div>';
        try {
            const m = await pedir(`/correo/api/mensaje/${encodeURIComponent(S.carpeta)}/${uid}/${imagenes ? '?imagenes=1' : ''}`);
            if (S.abierto !== uid) return;
            if (imagenes) { m.imagenes_remotas_cargadas = true; m.imagenes_remotas = false; }
            S.actual = m;
            const fila = buscarMensaje(uid);
            if (fila && !fila.leido) { fila.leido = true; pintarLista(false); cargarCarpetas().catch(() => {}); }
            pintarMensaje(m);
        } catch (e) { art.innerHTML = `<div class="vacio">${ico('i-junk')}<p>${esc(e.message)}</p></div>`; }
    }

    function pintarMensaje(m) {
        const art = $('#mensaje');
        const para = [...m.para, ...m.cc];
        const paraTxt = para.map(p => quien(p)).join(', ') || '—';
        const adj = m.adjuntos.map(a => {
            const ext = (a.nombre.split('.').pop() || '').slice(0, 4);
            const clase = a.tipo === 'application/pdf' ? 'pdf' : a.tipo.startsWith('image/') ? 'img' : '';
            const base = `/correo/api/adjunto/${encodeURIComponent(S.carpeta)}/${m.uid}/${a.idx}/`;
            const ver = clase ? base + '?ver=1' : base;
            return `<a class="adj" href="${ver}" ${clase ? 'target="_blank" rel="noopener"' : 'download'}><span class="tipo ${clase}">${esc(ext)}</span>
                <span style="min-width:0"><b>${esc(a.nombre)}</b><small>${tamano(a.tamano)}</small></span></a>`;
        }).join('');
        art.innerHTML = `
            <div class="m-asunto"><span>${esc(m.asunto || '(sin asunto)')}</span><button type="button" title="Destacar" data-accion="m-destacar"></button></div>
            <div class="m-cab">
                ${avatar(m.de)}
                <div style="min-width:0">
                    <div class="m-de">${esc(quien(m.de))}${m.de.nombre ? `<small>${esc(m.de.email)}</small>` : ''}</div>
                    <div class="m-para" title="${esc(para.map(p => p.email).join(', '))}">Para: ${esc(paraTxt)}</div>
                </div>
                <div class="m-fecha">${esc(fechaLarga(m.fecha))}</div>
            </div>
            ${m.imagenes_remotas ? `<div class="banner"><span>Las imágenes de este mensaje están bloqueadas para proteger tu privacidad.</span><button type="button" class="txt-btn" data-accion="cargar-imagenes">Mostrar</button></div>` : ''}
            <div class="cuerpo-mail ${m.html.startsWith('<div class="plano">') ? 'plano-c' : 'html'}"><iframe title="Contenido del mensaje" sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox" scrolling="no"></iframe></div>
            ${adj ? `<div class="m-adjuntos">${adj}</div>` : ''}
            <div class="m-acciones">
                <button type="button" data-accion="responder">${ico('i-reply')}Responder</button>
                ${para.length + (m.cc.length) > 1 ? `<button type="button" data-accion="responder-todos">${ico('i-reply')}Responder a todos</button>` : ''}
                <button type="button" class="reenviar" data-accion="reenviar">${ico('i-reply')}Reenviar</button>
            </div>`;
        pintarEstrella();
        $$('#barra-lector button').forEach(b => { b.disabled = false; });
        $('#scroll-lector').scrollTop = 0;
        montarCuerpo(art.querySelector('iframe'), m);
    }

    function montarCuerpo(iframe, m) {
        const plano = m.html.startsWith('<div class="plano">');
        const oscuro = getComputedStyle(document.documentElement).colorScheme === 'dark';
        const csp = `default-src 'none'; img-src data: ${m.imagenes_remotas_cargadas ? 'https: http:' : ''}; style-src 'unsafe-inline' https:; font-src https: data:`;
        const estilo = plano
            ? `body{margin:0;font:16px/1.5 -apple-system,BlinkMacSystemFont,"Inter",Arial,sans-serif;color:${oscuro ? '#fff' : '#000'};background:transparent;word-wrap:break-word}
               a{color:${oscuro ? '#0a84ff' : '#007aff'}} .q{color:${oscuro ? 'rgba(235,235,245,.6)' : 'rgba(60,60,67,.6)'}} .plano{white-space:normal}`
            : `body{margin:0;padding:16px;font:15px/1.45 -apple-system,BlinkMacSystemFont,Arial,sans-serif;color:#111;background:#fff;word-wrap:break-word}
               img{max-width:100%;height:auto} table{max-width:100%!important} a{color:#007aff}`;
        iframe.srcdoc = `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${csp}">
            <base target="_blank"><style>${estilo}</style></head><body>${m.html}</body></html>`;
        const ajustar = () => {
            try { iframe.style.height = Math.max(iframe.contentDocument.documentElement.scrollHeight, 60) + 'px'; } catch (e) { iframe.style.height = '70vh'; }
        };
        iframe.onload = () => {
            ajustar();
            try {
                new ResizeObserver(ajustar).observe(iframe.contentDocument.body);
                iframe.contentDocument.querySelectorAll('img').forEach(i => i.addEventListener('load', ajustar));
            } catch (e) { /* */ }
        };
    }

    /* ------------------------------------------------------------ redactar */
    const form = $('#redactar');
    let adjuntos = [], contexto = {}, cambios = false;

    function abrirRedactar(datos = {}) {
        contexto = datos.contexto || {};
        adjuntos = [];
        form.para.value = datos.para || '';
        form.cc.value = datos.cc || '';
        form.cco.value = datos.cco || '';
        form.asunto.value = datos.asunto || '';
        form.cuerpo.value = datos.cuerpo ?? (CFG.firma ? '\n\n-- \n' + CFG.firma : '');
        $('#campo-cco').hidden = !datos.cco;
        $('#campo-cc span').textContent = datos.cco ? 'Cc:' : 'Cc/Cco:';
        $('#redactar-titulo').textContent = datos.titulo || 'Mensaje nuevo';
        $('#redactar-de').textContent = `${CFG.nombre} <${CFG.direccion}>`;
        $('#redactar-nota').textContent = contexto.reenviar_uid ? 'Se incluyen los adjuntos del original' : '';
        pintarAdjuntos();
        cambios = false;
        abrirHoja(form, $('#velo-redactar'));
        setTimeout(() => (datos.para ? form.cuerpo : form.para).focus({ preventScroll: true }), 420);
        if (datos.para) setTimeout(() => form.cuerpo.setSelectionRange(0, 0), 430);
    }
    form.addEventListener('input', () => { cambios = true; });
    form.cc.addEventListener('focus', () => { $('#campo-cco').hidden = false; $('#campo-cc span').textContent = 'Cc:'; });

    function pintarAdjuntos() {
        $('#adjuntos-redactar').innerHTML = adjuntos.map((f, i) =>
            `<span class="chip-adj"><span>${esc(f.name)} · ${tamano(f.size)}</span><button type="button" data-quitar="${i}" aria-label="Quitar">${ico('i-x')}</button></span>`).join('');
    }
    $('#archivos').addEventListener('change', e => {
        const total = adjuntos.concat([...e.target.files]).reduce((s, f) => s + f.size, 0);
        if (total > CFG.max_adjuntos) aviso('Los adjuntos no pueden superar los 20 MB.');
        else { adjuntos = adjuntos.concat([...e.target.files]); cambios = true; pintarAdjuntos(); }
        e.target.value = '';
    });
    $('#adjuntos-redactar').addEventListener('click', e => {
        const b = e.target.closest('[data-quitar]');
        if (b) { adjuntos.splice(+b.dataset.quitar, 1); pintarAdjuntos(); }
    });

    function datosFormulario() {
        const fd = new FormData();
        ['para', 'cc', 'cco', 'asunto', 'cuerpo'].forEach(k => fd.append(k, form[k].value));
        Object.entries(contexto).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') fd.append(k, v); });
        adjuntos.forEach(f => fd.append('adjuntos', f));
        fd.append('sin_firma', '1');  // la firma ya va escrita en el cuerpo
        return fd;
    }

    form.addEventListener('submit', async e => {
        e.preventDefault();
        if (!form.para.value.trim() && !form.cc.value.trim() && !form.cco.value.trim()) { aviso('Agregá un destinatario'); form.para.focus(); return; }
        if (!form.asunto.value.trim()) {
            const seguir = await hojaAcciones('Este mensaje no tiene asunto.', [{ texto: 'Enviar igual', valor: true }]);
            if (!seguir) return;
        }
        const boton = form.querySelector('.enviar');
        boton.disabled = true;
        const fd = datosFormulario();
        cerrarHoja(form, $('#velo-redactar'));
        aviso('Enviando…', { cargando: true });
        try {
            await pedir('/correo/api/enviar/', { method: 'POST', body: fd });
            aviso('Mensaje enviado');
            if (S.carpeta === 'sent' || S.carpeta === 'drafts') cargarLista({ silencioso: true });
            if (contexto.responde_uid) { const m = buscarMensaje(+contexto.responde_uid); if (m) m.respondido = true; }
            cargarCarpetas().catch(() => {});
        } catch (err) {
            aviso(err.message, { ms: 5000 });
            abrirHoja(form, $('#velo-redactar'));
        } finally { boton.disabled = false; }
    });

    async function cancelarRedactar() {
        if (!cambios && !contexto.borrador_uid) { cerrarHoja(form, $('#velo-redactar')); return; }
        const op = await hojaAcciones(null, [
            { texto: contexto.borrador_uid ? 'Eliminar borrador' : 'Descartar', valor: 'descartar', rojo: true },
            { texto: 'Guardar borrador', valor: 'guardar' }]);
        if (!op) return;
        cerrarHoja(form, $('#velo-redactar'));
        if (op === 'guardar') {
            try { await pedir('/correo/api/borrador/', { method: 'POST', body: datosFormulario() }); aviso('Borrador guardado'); }
            catch (e) { aviso(e.message); }
        } else if (contexto.borrador_uid) {
            await pedir('/correo/api/accion/', { method: 'POST', json: { carpeta: 'drafts', uids: [+contexto.borrador_uid], accion: 'eliminar' } }).catch(() => {});
        }
        if (S.carpeta === 'drafts') cargarLista({ silencioso: true });
        cargarCarpetas().catch(() => {});
    }

    function citar(m) {
        const cuerpo = (m.texto || '').split('\n').map(l => '> ' + l).join('\n');
        return `\n\n${CFG.firma ? '-- \n' + CFG.firma + '\n\n' : ''}El ${fechaLarga(m.fecha)}, ${quien(m.de)} <${m.de.email}> escribió:\n${cuerpo}`;
    }
    function prefijo(p, asunto) { return new RegExp('^' + p + ':', 'i').test(asunto || '') ? asunto : `${p}: ${asunto || ''}`; }

    function responder(todos = false) {
        const m = S.actual;
        if (!m) return;
        const destino = (m.responder_a.length ? m.responder_a : [m.de]).map(p => p.email);
        let cc = [];
        if (todos) {
            const yo = CFG.direccion.toLowerCase();
            cc = [...m.para, ...m.cc].map(p => p.email).filter(e => e && e.toLowerCase() !== yo && !destino.includes(e));
        }
        abrirRedactar({
            titulo: todos ? 'Responder a todos' : 'Responder', para: destino.join(', '), cc: cc.join(', '),
            asunto: prefijo('Re', m.asunto), cuerpo: citar(m),
            contexto: { en_respuesta_a: m.message_id, referencias: m.references, responde_carpeta: S.carpeta, responde_uid: m.uid },
        });
    }
    function reenviar() {
        const m = S.actual;
        if (!m) return;
        const cab = `\n\n${CFG.firma ? '-- \n' + CFG.firma + '\n\n' : ''}---------- Mensaje reenviado ----------\nDe: ${quien(m.de)} <${m.de.email}>\nFecha: ${fechaLarga(m.fecha)}\nAsunto: ${m.asunto}\nPara: ${m.para.map(p => p.email).join(', ')}\n\n`;
        abrirRedactar({ titulo: 'Reenviar', asunto: prefijo('Fwd', m.asunto), cuerpo: cab + (m.texto || ''),
            contexto: m.adjuntos.length ? { reenviar_carpeta: S.carpeta, reenviar_uid: m.uid } : {} });
    }
    async function editarBorrador(uid) {
        try {
            const m = await pedir(`/correo/api/mensaje/drafts/${uid}/`);
            abrirRedactar({ titulo: 'Borrador', para: m.para.map(p => p.email).join(', '), cc: m.cc.map(p => p.email).join(', '),
                asunto: m.asunto === '(sin asunto)' ? '' : m.asunto, cuerpo: m.texto,
                contexto: { borrador_uid: uid, ...(m.adjuntos.length ? { reenviar_carpeta: 'drafts', reenviar_uid: uid } : {}) } });
        } catch (e) { aviso(e.message); }
    }

    /* ------------------------------------------------------------ ajustes */
    const formAj = $('#ajustes');
    function abrirAjustes() {
        formAj.nombre.value = CFG.nombre;
        formAj.firma.value = CFG.firma || '';
        formAj.password.value = '';
        $$('input[name="tema"]', formAj).forEach(r => { r.checked = r.value === document.documentElement.dataset.tema; });
        $('#aj-direccion').textContent = CFG.direccion;
        $('#aj-imap').textContent = `${CFG.host} · 993 · SSL`;
        $('#aj-smtp').textContent = `${CFG.host} · 587 · STARTTLS`;
        $('#aj-usuario').textContent = CFG.direccion;
        abrirHoja(formAj, $('#velo-ajustes'));
    }
    formAj.addEventListener('change', e => { if (e.target.name === 'tema') aplicarTema(e.target.value); });
    formAj.addEventListener('submit', async e => {
        e.preventDefault();
        const datos = { nombre: formAj.nombre.value, firma: formAj.firma.value };
        if (formAj.password.value) datos.password = formAj.password.value;
        try {
            const r = await pedir('/correo/api/ajustes/', { method: 'POST', json: datos });
            CFG.nombre = r.nombre; CFG.firma = r.firma;
            pintarCuenta();
            cerrarHoja(formAj, $('#velo-ajustes'));
            aviso(datos.password ? 'Cambios y contraseña guardados' : 'Cambios guardados');
        } catch (err) { aviso(err.message, { ms: 4500 }); }
    });

    function pintarCuenta() {
        $('#mi-nombre').textContent = CFG.nombre;
        $('#mi-direccion').textContent = CFG.direccion;
        const a = $('#mi-avatar');
        a.textContent = iniciales(CFG.nombre, CFG.direccion);
        a.style.background = colorDe(CFG.direccion);
    }

    /* ------------------------------------------------------------ botones con data-accion */
    document.addEventListener('click', e => {
        const b = e.target.closest('[data-accion]');
        if (b) {
            const a = b.dataset.accion;
            const lista = {
                ajustes: abrirAjustes, 'cerrar-ajustes': () => cerrarHoja(formAj, $('#velo-ajustes')),
                redactar: () => abrirRedactar(), 'cancelar-redactar': cancelarRedactar,
                editar: () => (S.editando ? salirEdicion() : entrarEdicion()),
                filtro: () => { S.soloNoLeidos = !S.soloNoLeidos; b.setAttribute('aria-pressed', S.soloNoLeidos); pintarLista(); estadoInferior(); },
                'sel-marcar': () => accionSeleccion('marcar'), 'sel-archivar': () => accionSeleccion('archivar'), 'sel-papelera': () => accionSeleccion('papelera'),
                'm-destacar': () => S.actual && accionRapida(S.actual.uid, 'destacar'),
                'm-archivar': () => S.actual && accionRapida(S.actual.uid, S.carpeta === 'trash' ? 'eliminar' : 'archivar'),
                'm-papelera': () => S.actual && accionRapida(S.actual.uid, S.carpeta === 'trash' ? 'eliminar' : 'papelera'),
                'm-responder': async () => {
                    const op = await hojaAcciones(null, [{ texto: 'Responder', valor: 'r' }, { texto: 'Responder a todos', valor: 'a' }, { texto: 'Reenviar', valor: 'f' }, { texto: 'Mover a spam', valor: 's', rojo: true }]);
                    if (op === 'r') responder(); else if (op === 'a') responder(true); else if (op === 'f') reenviar(); else if (op === 's') accionRapida(S.actual.uid, 'spam');
                },
                responder: () => responder(), 'responder-todos': () => responder(true), reenviar,
                'cargar-imagenes': () => abrirMensaje(S.abierto, { imagenes: true }),
                anterior: () => moverSeleccion(-1), siguiente: () => moverSeleccion(1),
            };
            if (lista[a]) { e.preventDefault(); lista[a](); }
            return;
        }
        const ir = e.target.closest('[data-ir]');
        if (ir) {
            if (ir.dataset.ir === 'lista') { if (history.state && history.state.correo) history.back(); else cerrarMensaje(); }
            else irA(ir.dataset.ir);
        }
    });
    $('#velo-redactar').onclick = cancelarRedactar;
    $('#velo-ajustes').onclick = () => cerrarHoja(formAj, $('#velo-ajustes'));
    // en tablet, tocar fuera de los buzones los cierra
    $('.lista').addEventListener('click', e => { if (app.dataset.vista === 'buzones' && innerWidth >= 760 && !e.target.closest('[data-ir]')) irA('lista'); }, true);

    function moverSeleccion(paso) {
        const lista = S.soloNoLeidos ? S.mensajes.filter(m => !m.leido) : S.mensajes;
        if (!lista.length) return;
        const i = lista.findIndex(m => m.uid === S.abierto);
        const sig = lista[Math.min(Math.max(i + paso, 0), lista.length - 1)] || lista[0];
        if (sig) { abrirMensaje(sig.uid); const f = $(`.fila[data-uid="${sig.uid}"]`); if (f) f.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }
    }

    /* ------------------------------------------------------------ atajos (como Gmail) */
    document.addEventListener('keydown', e => {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !form.hidden) { e.preventDefault(); form.requestSubmit(); return; }
        if (e.key === 'Escape') {
            if (!$('#acciones').hidden) { $('#velo-acciones').click(); return; }
            if (!form.hidden) { cancelarRedactar(); return; }
            if (!formAj.hidden) { cerrarHoja(formAj, $('#velo-ajustes')); return; }
            if (S.editando) { salirEdicion(); return; }
            if (S.abierto) cerrarMensaje();
            return;
        }
        if (e.target.closest('input, textarea') || e.ctrlKey || e.metaKey || e.altKey || !form.hidden || !formAj.hidden) return;
        const mapa = {
            c: () => abrirRedactar(), '/': () => $('#buscar').focus(), j: () => moverSeleccion(1), k: () => moverSeleccion(-1),
            e: () => S.actual && accionRapida(S.actual.uid, 'archivar'), '#': () => S.actual && accionRapida(S.actual.uid, 'papelera'),
            r: () => responder(), a: () => responder(true), f: () => reenviar(), s: () => S.actual && accionRapida(S.actual.uid, 'destacar'),
            u: () => cerrarMensaje(), 'I': () => S.actual && accionRapida(S.actual.uid, 'leido'),
        };
        const fn = mapa[e.key];
        if (fn) { e.preventDefault(); fn(); }
    });

    /* ------------------------------------------------------------ actualización automática */
    function nuevosMensajes() {
        const antes = new Set(S.mensajes.map(m => m.uid));
        cargarLista({ silencioso: true }).then(() => {
            const nuevos = S.mensajes.filter(m => !antes.has(m.uid) && !m.leido);
            if (nuevos.length) aviso(nuevos.length === 1 ? `Nuevo mensaje de ${quien(nuevos[0].de)}` : `${nuevos.length} mensajes nuevos`);
        });
    }
    setInterval(() => { if (!document.hidden) cargarCarpetas().catch(() => {}); }, 45000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - S.ultimaActualizacion > 60000) refrescar(); });

    /* ------------------------------------------------------------ inicio */
    pintarCuenta();
    const [, carpetaHash, uidHash] = (location.hash.match(/^#\/([^/]+)(?:\/(\d+))?/) || []);
    if (carpetaHash) S.carpeta = decodeURIComponent(carpetaHash);
    mostrarVacioLector();
    cargarCarpetas().then(() => {
        $('#titulo-carpeta').textContent = $('#titulo-chico').textContent = $('#volver-a').textContent = nombreCarpeta(S.carpeta);
    }).catch(e => aviso(e.message, { ms: 6000 }));
    cargarLista().then(() => { if (uidHash) abrirMensaje(+uidHash); });
})();
