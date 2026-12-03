/* CoreX · comportamiento compartido de las landings
   Tema claro/oscuro, parallax, animaciones de scroll, tilt, contadores,
   botones magnéticos, planes mensual/anual y preguntas frecuentes. */
(function () {
    'use strict';
    const root = document.documentElement;
    const quieto = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const fino = window.matchMedia('(pointer: fine)').matches;

    /* ---------------- tema ---------------- */
    function guardarTema(t) { try { localStorage.setItem('corex-theme', t); } catch (e) { /* modo privado */ } }
    function aplicarTema(t) {
        root.dataset.theme = t;
        document.querySelectorAll('.theme-toggle').forEach(b => b.setAttribute('aria-label', t === 'dark' ? 'Pasar a modo claro' : 'Pasar a modo oscuro'));
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.content = t === 'dark' ? '#050507' : '#f7f7f8';
    }
    function cambiarTema(ev) {
        const nuevo = root.dataset.theme === 'dark' ? 'light' : 'dark';
        guardarTema(nuevo);
        if (document.startViewTransition && !quieto) {
            // Círculo que se expande desde el botón
            const r = ev.currentTarget.getBoundingClientRect();
            const x = r.left + r.width / 2, y = r.top + r.height / 2;
            const fin = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
            const t = document.startViewTransition(() => aplicarTema(nuevo));
            t.ready.then(() => root.animate(
                { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${fin}px at ${x}px ${y}px)`] },
                { duration: 650, easing: 'cubic-bezier(.65,0,.35,1)', pseudoElement: '::view-transition-new(root)' }
            )).catch(() => {});
        } else {
            root.classList.add('theme-anim');
            aplicarTema(nuevo);
            setTimeout(() => root.classList.remove('theme-anim'), 500);
        }
    }
    aplicarTema(root.dataset.theme || 'dark');
    document.querySelectorAll('.theme-toggle').forEach(b => b.addEventListener('click', cambiarTema));
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', e => {
        let elegido = null;
        try { elegido = localStorage.getItem('corex-theme'); } catch (err) { /* */ }
        if (!elegido) aplicarTema(e.matches ? 'dark' : 'light');
    });

    /* ---------------- menú y navegación ---------------- */
    const menuBtn = document.querySelector('[data-menu]');
    if (menuBtn) menuBtn.addEventListener('click', () => {
        const abierto = document.body.classList.toggle('menu-open');
        menuBtn.setAttribute('aria-expanded', abierto);
    });
    document.querySelectorAll('.mobile-menu a').forEach(a => a.addEventListener('click', () => document.body.classList.remove('menu-open')));

    /* ---------------- títulos palabra por palabra ---------------- */
    document.querySelectorAll('[data-split]').forEach(el => {
        let i = 0;
        const partir = nodo => {
            [...nodo.childNodes].forEach(n => {
                if (n.nodeType === 3) {
                    const frag = document.createDocumentFragment();
                    n.textContent.split(/(\s+)/).forEach(p => {
                        if (!p) return;
                        if (/^\s+$/.test(p)) { frag.appendChild(document.createTextNode(' ')); return; }
                        const w = document.createElement('span'); w.className = 'w';
                        const s = document.createElement('span'); s.textContent = p; s.style.setProperty('--i', i++);
                        w.appendChild(s); frag.appendChild(w);
                    });
                    n.replaceWith(frag);
                } else if (n.nodeType === 1 && n.tagName !== 'BR') {
                    // Conserva el elemento (p. ej. el texto con degradé) y parte su contenido
                    const w = document.createElement('span'); w.className = 'w';
                    const s = document.createElement('span'); s.style.setProperty('--i', i++);
                    n.replaceWith(w); s.appendChild(n); w.appendChild(s);
                }
            });
        };
        partir(el);
        el.classList.add('split');
    });

    /* ---------------- aparición al hacer scroll ---------------- */
    document.querySelectorAll('[data-stagger]').forEach(g => {
        [...g.children].forEach((c, i) => { if (!c.style.getPropertyValue('--i')) c.style.setProperty('--i', i); });
    });
    const alVer = new IntersectionObserver(entradas => entradas.forEach(e => {
        if (!e.isIntersecting) return;
        e.target.classList.add('in');
        if (e.target.dataset.count !== undefined) contar(e.target);
        alVer.unobserve(e.target);
    }), { threshold: .15, rootMargin: '0px 0px -6% 0px' });
    document.querySelectorAll('[data-rv], .split, [data-count], [data-step]').forEach(n => alVer.observe(n));

    /* ---------------- contadores ---------------- */
    function contar(el) {
        const fin = parseFloat(el.dataset.count), dec = +(el.dataset.dec || 0);
        const pre = el.dataset.prefix || '', suf = el.dataset.suffix || '';
        const fmt = v => pre + v.toLocaleString('es-AR', { minimumFractionDigits: dec, maximumFractionDigits: dec }) + suf;
        if (quieto) { el.textContent = fmt(fin); return; }
        const t0 = performance.now(), dur = 1800;
        const paso = t => {
            const k = Math.min((t - t0) / dur, 1), e = 1 - Math.pow(1 - k, 4);
            el.textContent = fmt(fin * e);
            if (k < 1) requestAnimationFrame(paso);
        };
        requestAnimationFrame(paso);
    }

    /* ---------------- parallax por scroll ---------------- */
    const capas = [...document.querySelectorAll('[data-speed]')];
    const progreso = document.querySelector('.fx-progress');
    const lineas = [...document.querySelectorAll('[data-steps]')];
    let pend = false;
    function alScroll() {
        pend = false;
        const y = scrollY, h = innerHeight;
        document.body.classList.toggle('scrolled', y > 24);
        if (progreso) progreso.style.transform = `scaleX(${y / Math.max(document.documentElement.scrollHeight - h, 1)})`;
        if (quieto) return;
        capas.forEach(el => {
            const v = parseFloat(el.dataset.speed);
            if (el.dataset.fixed !== undefined) { el.style.transform = `translate3d(0, ${y * v}px, 0)`; return; }
            const r = el.getBoundingClientRect();
            const centro = r.top + r.height / 2 - h / 2;
            el.style.transform = `translate3d(0, ${-centro * v}px, 0)`;
        });
        lineas.forEach(l => {
            const r = l.getBoundingClientRect();
            const p = Math.min(Math.max((h * .75 - r.top) / (r.height + h * .3), 0), 1);
            l.style.setProperty('--p', p.toFixed(3));
            l.querySelectorAll('[data-at]').forEach(s => s.classList.toggle('on', p >= parseFloat(s.dataset.at)));
        });
    }
    addEventListener('scroll', () => { if (!pend) { pend = true; requestAnimationFrame(alScroll); } }, { passive: true });
    addEventListener('resize', alScroll);
    alScroll();

    if (!quieto && fino) {
        /* luz que sigue al mouse + parallax del mouse */
        const luz = document.querySelector('.fx-cursor');
        const porMouse = [...document.querySelectorAll('[data-mouse]')];
        let mx = innerWidth / 2, my = innerHeight / 2, lx = mx, ly = my;
        addEventListener('pointermove', e => { mx = e.clientX; my = e.clientY; luz && luz.classList.add('on'); }, { passive: true });
        (function loop() {
            lx += (mx - lx) * .12; ly += (my - ly) * .12;
            if (luz) luz.style.transform = `translate3d(${lx}px, ${ly}px, 0)`;
            const dx = (lx / innerWidth - .5), dy = (ly / innerHeight - .5);
            porMouse.forEach(el => {
                const k = parseFloat(el.dataset.mouse);
                el.style.translate = `${dx * k}px ${dy * k}px`;
            });
            requestAnimationFrame(loop);
        })();

        /* inclinación 3D */
        document.querySelectorAll('[data-tilt]').forEach(el => {
            const max = parseFloat(el.dataset.tilt || 8);
            el.addEventListener('pointermove', e => {
                const r = el.getBoundingClientRect();
                const x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
                el.style.transform = `perspective(1100px) rotateY(${x * max}deg) rotateX(${-y * max}deg) scale(1.015)`;
            });
            el.addEventListener('pointerleave', () => { el.style.transform = ''; });
        });

        /* botones magnéticos */
        document.querySelectorAll('[data-magnetic]').forEach(el => {
            el.addEventListener('pointermove', e => {
                const r = el.getBoundingClientRect();
                el.style.translate = `${(e.clientX - r.left - r.width / 2) * .25}px ${(e.clientY - r.top - r.height / 2) * .35}px`;
            });
            el.addEventListener('pointerleave', () => { el.style.translate = ''; });
        });
    }

    /* borde iluminado de las tarjetas */
    document.addEventListener('pointermove', e => {
        const c = e.target.closest && e.target.closest('.card');
        if (!c) return;
        const r = c.getBoundingClientRect();
        c.style.setProperty('--mx', `${e.clientX - r.left}px`);
        c.style.setProperty('--my', `${e.clientY - r.top}px`);
    }, { passive: true });

    /* ---------------- marquesina: duplica el contenido ---------------- */
    document.querySelectorAll('.marquee-track').forEach(t => { t.innerHTML += t.innerHTML; });

    /* ---------------- preguntas frecuentes ---------------- */
    document.querySelectorAll('.faq > button').forEach(b => b.addEventListener('click', () => {
        const item = b.parentElement, abierta = item.classList.contains('open');
        item.parentElement.querySelectorAll('.faq.open').forEach(f => { f.classList.remove('open'); f.querySelector('button').setAttribute('aria-expanded', 'false'); });
        if (!abierta) { item.classList.add('open'); b.setAttribute('aria-expanded', 'true'); }
    }));

    /* ---------------- planes mensual / anual ---------------- */
    const billing = document.querySelector('.billing');
    if (billing) {
        const pill = billing.querySelector('.pill');
        const mover = btn => { pill.style.left = btn.offsetLeft + 'px'; pill.style.width = btn.offsetWidth + 'px'; };
        const elegir = modo => {
            billing.querySelectorAll('button').forEach(b => { const on = b.dataset.billing === modo; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); if (on) mover(b); });
            /* Un plan sin precio anual sigue mostrando (y cobrando) el mensual */
            document.querySelectorAll('.btn-registro-plan').forEach(a => {
                const m = modo === 'anual' && a.hasAttribute('data-anual-ok') ? 'anual' : 'mensual';
                a.href = `/registro/${a.dataset.planId}/${m}/`;
            });
            document.querySelectorAll('.price').forEach(p => {
                p.style.opacity = '0'; p.style.transform = 'translateY(8px)';
                setTimeout(() => {
                    const v = Number(p.dataset[modo]) || Number(p.dataset.mensual);
                    p.textContent = v ? '$' + v.toLocaleString('es-AR') : 'Consultar';
                    p.style.opacity = '1'; p.style.transform = 'none';
                }, 180);
            });
            document.querySelectorAll('.label-periodo').forEach(l => {
                l.textContent = modo === 'anual' && !l.hasAttribute('data-solo-mensual') ? 'por año' : (modo === 'anual' ? 'por mes · solo pago mensual' : 'por mes');
            });
            document.querySelectorAll('.ahorro').forEach(a => a.classList.toggle('hidden', modo !== 'anual'));
        };
        billing.querySelectorAll('button').forEach(b => b.addEventListener('click', () => elegir(b.dataset.billing)));
        requestAnimationFrame(() => elegir('mensual'));
        addEventListener('resize', () => { const on = billing.querySelector('button.on'); on && mover(on); });
    }
})();
