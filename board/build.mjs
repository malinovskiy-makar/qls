// Сборка клиента доски в public/: app.js (один файл), index.html, app.css.
// Плюс standalone.html — всё в одном файле, без сервера: для проверки пера.
import * as esbuild from 'esbuild';
import fs from 'node:fs';
import { createHash } from 'node:crypto';

fs.mkdirSync('public', { recursive: true });
await esbuild.build({
  entryPoints: ['client/main.js'],
  bundle: true,
  minify: true,
  format: 'iife',
  target: ['safari15', 'chrome100', 'firefox100'],
  outfile: 'public/app.js',
  legalComments: 'none',
});
// pdf.js — отдельным файлом, чтобы не утяжелять доску для тех, кто не вставляет PDF.
await esbuild.build({
  entryPoints: ['client/pdf-entry.js'],
  bundle: true,
  minify: true,
  format: 'iife',
  target: ['safari15', 'chrome100', 'firefox100'],
  outfile: 'public/pdf.js',
  legalComments: 'none',
});
// Формулы (KaTeX, MIT): math.js и math.css со шрифтами внутри. Грузятся, когда нужны.
await esbuild.build({
  entryPoints: { math: 'client/math-entry.js' },
  bundle: true,
  minify: true,
  format: 'iife',
  target: ['safari15', 'chrome100', 'firefox100'],
  outdir: 'public',
  loader: { '.woff2': 'dataurl', '.woff': 'empty', '.ttf': 'empty' },
  legalComments: 'none',
});
fs.copyFileSync('node_modules/pdfjs-dist/legacy/build/pdf.worker.min.mjs', 'public/pdf.worker.min.mjs');
fs.copyFileSync('client/app.css', 'public/app.css');
// Сама страница не кэшируется, а код и стили — да. Метка содержимого в адресе
// нужна, чтобы после выкатки браузер сразу взял новую версию, а не старую из кэша.
const stamped = (name) => `${name}?v=${createHash('sha256').update(fs.readFileSync(`public/${name}`)).digest('hex').slice(0, 10)}`;
fs.writeFileSync('public/index.html', fs.readFileSync('client/index.html', 'utf8')
  .replace('href="app.css"', () => `href="${stamped('app.css')}"`)
  .replace('src="app.js"', () => `src="${stamped('app.js')}"`));

const js = fs.readFileSync('public/app.js', 'utf8').replace(/<\/script/gi, '<\\/script');
// Код внутри <script type="text/plain"> читается обратно через textContent как есть.
// Оборвать блок могут только «</script» и «<!--»: проверяем, что их нет.
const embed = (f) => {
  const src = fs.readFileSync(f, 'utf8');
  if (/<\/script|<!--/i.test(src)) throw new Error(`${f}: внутри есть </script или <!-- — встроить как есть нельзя`);
  return src;
};
// Шрифтов сайта рядом с одиночным файлом нет: объявления убираем, берётся системный.
const css = fs.readFileSync('client/app.css', 'utf8').replace(/@font-face\s*\{[^}]*\/static\/fonts\/[^}]*\}\n?/g, '');
const html = fs.readFileSync('client/index.html', 'utf8')
  .replace('<title>Доска. Weconomics</title>', '<title>Доска Weconomics: проверка пера</title>\n<meta name="claude:search" content="Прототип рукописной доски-тетради в клетку для занятий по экономике. Пишете стилусом, пером графического планшета или мышью: ручка с нажимом, карандаш, маркер, ластик части линии, лассо, фигуры и оси для графиков, текст, картинки и PDF, выгрузка в PDF. Похоже на GoodNotes или онлайн-доску для репетитора; эта версия работает только на одном устройстве.">')
  .replace('<link rel="stylesheet" href="app.css">', `<style>${css}</style>`)
  .replace('<script src="app.js"></script>', () =>
    `<script>window.BOARD_LOCAL_ONLY = true;</script>` +
    // pdf.js внутри страницы: без сервера его неоткуда догрузить.
    `<script type="text/plain" id="emb-pdf">${embed('public/pdf.js')}</script>` +
    `<script type="text/plain" id="emb-pdf-worker">${embed('public/pdf.worker.min.mjs')}</script>` +
    `<script type="text/plain" id="emb-math">${embed('public/math.js')}</script>` +
    `<script type="text/plain" id="emb-math-css">${embed('public/math.css')}</script>` +
    `<script>${js}</script>`);
fs.writeFileSync('public/standalone.html', html);
console.log('board: собрано', fs.statSync('public/app.js').size, 'байт');
