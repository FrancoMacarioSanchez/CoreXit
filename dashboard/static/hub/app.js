/* Hub: interacciones comunes (sin dependencias). */
(function () {
  const d = document, raiz = d.documentElement;

  // ---------- tema ----------
  window.toggleTheme = function () {
    const oscuro = raiz.classList.toggle('dark');
    try { localStorage.setItem('corex_theme', oscuro ? 'dark' : 'light'); } catch (e) {}
    d.dispatchEvent(new CustomEvent('corex:tema', { detail: { oscuro } }));
  };

  // ---------- barra lateral ----------
  window.toggleSidebar = function (forzar) {
    const abierta = d.body.classList.toggle('menu-abierto', forzar);
    d.getElementById('sidebar')?.setAttribute('aria-hidden', String(!abierta && innerWidth < 1024));
  };
  window.toggleColapsar = function () {
    const c = d.body.classList.toggle('menu-colapsado');
    try { localStorage.setItem('corex_menu', c ? 'colapsado' : ''); } catch (e) {}
  };
  addEventListener('keydown', e => { if (e.key === 'Escape') { toggleSidebar(false); cerrarComandos(); } });

  // ---------- utilidades usadas por las páginas ----------
  window.copiar = function (texto, btn) {
    navigator.clipboard.writeText(texto).then(() => {
      if (!btn) return; const o = btn.innerText; btn.innerText = '¡Copiado!'; setTimeout(() => btn.innerText = o, 1400);
    });
  };
  window.filtrarTabla = function (input, idTabla) {
    const f = input.value.toLowerCase();
    d.querySelectorAll('#' + idTabla + ' tbody tr').forEach(tr => { tr.style.display = tr.innerText.toLowerCase().includes(f) ? '' : 'none'; });
  };
  window.PALETA = ['#6d6af2', '#10b981', '#f59e0b', '#ef4444', '#06b6d4', '#a855f7', '#ec4899', '#84cc16'];
  window.leerJSON = id => { const el = d.getElementById(id); return el ? JSON.parse(el.textContent) : null; };
  window.fmtNum = v => v == null ? '—' : Number(v).toLocaleString('es-AR', { maximumFractionDigits: 2 });
  if (window.Chart) {
    Chart.defaults.color = '#94a3b8';
    Chart.defaults.borderColor = 'rgba(148,163,184,0.14)';
    Chart.defaults.font.family = 'Inter, system-ui, sans-serif';
    Chart.defaults.plugins.legend.labels.boxWidth = 10;
    Chart.defaults.plugins.legend.labels.usePointStyle = true;
    Chart.defaults.elements.bar.borderRadius = 6;
    Chart.defaults.elements.line.tension = .35;
    Chart.defaults.maintainAspectRatio = false;
  }

  // ---------- avisos (toasts) ----------
  d.querySelectorAll('[data-toast]').forEach((t, i) => {
    const cerrar = () => { t.style.transition = 'opacity .25s, transform .25s'; t.style.opacity = '0'; t.style.transform = 'translateY(-6px)'; setTimeout(() => t.remove(), 260); };
    t.querySelector('button')?.addEventListener('click', cerrar);
    if (t.dataset.toast !== 'error') setTimeout(cerrar, 5000 + i * 600);
  });

  // ---------- paleta de comandos (Ctrl/⌘ + K) ----------
  const modal = d.getElementById('comandos'), entrada = d.getElementById('comandos-buscar'), lista = d.getElementById('comandos-lista');
  let items = [], sel = 0;
  function abrirComandos() {
    if (!modal) return;
    items = []; let grupo = '';
    d.querySelectorAll('#sidebar nav .nav-grupo, #sidebar nav a[href]').forEach(el => {
      if (el.classList.contains('nav-grupo')) { grupo = el.textContent.trim(); return; }
      const texto = (el.getAttribute('title') || el.innerText).replace(/\s+\d+$/, '').trim();
      if (texto) items.push({ href: el.getAttribute('href'), texto, grupo, externo: el.target === '_blank' });
    });
    modal.hidden = false; entrada.value = ''; pintar(''); setTimeout(() => entrada.focus(), 10);
  }
  window.abrirComandos = abrirComandos;
  function cerrarComandos() { if (modal) modal.hidden = true; }
  window.cerrarComandos = cerrarComandos;
  function normal(s) { return s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, ''); }
  function pintar(q) {
    const n = normal(q), res = items.filter(x => normal(x.texto + ' ' + x.grupo).includes(n)).slice(0, 12);
    sel = 0;
    lista.innerHTML = res.length ? res.map((x, i) => `<a href="${x.href}" ${x.externo ? 'target="_blank"' : ''} class="cmd-item" role="option" aria-selected="${i === 0}">
        <svg class="w-4 h-4 text-slate-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M9 5l7 7-7 7"/></svg>
        <span class="flex-1 truncate">${x.texto}</span><span class="text-[11px] text-slate-400">${x.grupo}</span></a>`).join('')
      : '<p class="px-3 py-6 text-center text-sm text-slate-400">Sin resultados</p>';
  }
  if (modal) {
    entrada.addEventListener('input', () => pintar(entrada.value));
    entrada.addEventListener('keydown', e => {
      const opts = [...lista.querySelectorAll('.cmd-item')];
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); if (!opts.length) return;
        sel = (sel + (e.key === 'ArrowDown' ? 1 : -1) + opts.length) % opts.length;
        opts.forEach((o, i) => o.setAttribute('aria-selected', String(i === sel))); opts[sel].scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter' && opts[sel]) { e.preventDefault(); opts[sel].click(); }
    });
    modal.addEventListener('click', e => { if (e.target === modal) cerrarComandos(); });
    addEventListener('keydown', e => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); modal.hidden ? abrirComandos() : cerrarComandos(); }
    });
  }

  // ---------- evitar doble envío de formularios ----------
  d.addEventListener('submit', e => {
    const f = e.target; if (f.dataset.multiple !== undefined) return;
    if (f.dataset.enviando) { e.preventDefault(); return; }
    f.dataset.enviando = '1'; setTimeout(() => delete f.dataset.enviando, 4000);
  }, true);
})();
