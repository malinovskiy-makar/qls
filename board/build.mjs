// Сборка клиента доски в public/: app.js (один файл), index.html, app.css.
// Плюс standalone.html — всё в одном файле, без сервера: для проверки пера.
import * as esbuild from 'esbuild';
import fs from 'node:fs';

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
fs.copyFileSync('client/index.html', 'public/index.html');
fs.copyFileSync('client/app.css', 'public/app.css');

const js = fs.readFileSync('public/app.js', 'utf8').replace(/<\/script/gi, '<\\/script');
const css = fs.readFileSync('client/app.css', 'utf8');
const html = fs.readFileSync('client/index.html', 'utf8')
  .replace('<link rel="stylesheet" href="app.css">', `<style>${css}</style>`)
  .replace('<script src="app.js"></script>', `<script>window.BOARD_LOCAL_ONLY = true;</script><script>${js}</script>`);
fs.writeFileSync('public/standalone.html', html);
console.log('board: собрано', fs.statSync('public/app.js').size, 'байт');
