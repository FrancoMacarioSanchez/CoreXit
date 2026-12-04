// Compila el CSS del Hub (Tailwind v4) a un archivo estático: sin Tailwind en el navegador.
//   node tools/css/build.mjs   (desde la raíz del repo; necesita el paquete npm "tailwindcss" v4 y esbuild)
import { readFileSync, writeFileSync, readdirSync, statSync, mkdirSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';

const RAIZ = process.cwd();
const require = createRequire(join(process.env.TAILWIND_DIR || RAIZ, 'noop.js'));
let tw;
try { tw = require('tailwindcss'); } catch { tw = createRequire('/opt/npm-tools/node_modules/noop.js')('tailwindcss'); }
const twDir = dirname(require.resolve ? (() => { try { return require.resolve('tailwindcss/package.json'); } catch { return '/opt/npm-tools/node_modules/tailwindcss/package.json'; } })() : '');

const ENTRADA = join(RAIZ, 'tools/css/app.css');
const SALIDA = join(RAIZ, 'dashboard/static/hub/app.css');
const IGNORAR = new Set(['node_modules', '.git', 'staticfiles', 'media', 'venv', '.venv', '__pycache__', 'landing', 'sdk', 'docs']);

function archivos(dir, out = []) {
  for (const n of readdirSync(dir)) {
    if (IGNORAR.has(n)) continue;
    const p = join(dir, n), s = statSync(p);
    if (s.isDirectory()) archivos(p, out);
    else if (/\.(html|py|js)$/.test(n) && !p.includes('/static/hub/') && !p.includes('/migrations/')) out.push(p);
  }
  return out;
}
const candidatos = new Set();
for (const f of archivos(RAIZ)) {
  for (const t of readFileSync(f, 'utf8').split(/[\s"'`<>{}\\;|]+/)) {
    const c = t.replace(/^[.:(]+|[)!?:.]+$/g, '');
    if (c && c.length < 120 && /[a-z]/.test(c)) candidatos.add(c);
  }
}

const compilador = await tw.compile(readFileSync(ENTRADA, 'utf8'), {
  base: dirname(ENTRADA),
  async loadStylesheet(id, base) {
    const ruta = id === 'tailwindcss' ? join(twDir, 'index.css')
      : id.startsWith('tailwindcss/') ? join(twDir, id.slice('tailwindcss/'.length))
      : join(base, id);
    return { path: ruta, base: dirname(ruta), content: readFileSync(ruta, 'utf8') };
  },
  async loadModule() { throw new Error('Sin módulos JS'); },
});
const css = compilador.build([...candidatos]);
mkdirSync(dirname(SALIDA), { recursive: true });
writeFileSync(SALIDA + '.tmp.css', css);
let esbuild = 'esbuild';
try { execFileSync(esbuild, ['--version']); } catch { esbuild = '/opt/npm-tools/node_modules/.bin/esbuild'; }
execFileSync(esbuild, [SALIDA + '.tmp.css', '--minify', '--loader:.css=css', `--outfile=${SALIDA}`]);
execFileSync('rm', [SALIDA + '.tmp.css']);
console.log(`OK ${relative(RAIZ, SALIDA)} · ${candidatos.size} candidatos · ${(statSync(SALIDA).size / 1024).toFixed(1)} KB`);
