// Перенос чужой доски из PDF: файл → фигуры → линии нашей доски.
// Настоящих досок здесь нет (в них чужой почерк и имена): PDF собираем сами —
// так же, как пишут iDroo (штрих одним контуром на огромном листе) и GoodNotes
// (штрих цепочкой «капсул» на листе тетради).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { getStroke } from 'perfect-freehand';
import * as Y from 'yjs';
import * as pdfjs from 'pdfjs-dist/legacy/build/pdf.mjs';
import { readShapes } from '../client/pdf-ink.js';
import { centerline, inkItem, parsePage, scaleFor, textItem } from '../client/import-ink.js';
import { importGaps, importPdf } from '../client/import-pdf.js';

const f = (v) => v.toFixed(3);

// Самый простой PDF: у каждого листа размер, поток команд и, если надо, ссылка.
const makePdf = (W, H, content) => makePages([[W, H, content]]);
function makePages(sheets) {
  const objs = [
    '<</Type/Catalog/Pages 2 0 R>>',
    `<</Type/Pages/Count ${sheets.length}/Kids[${sheets.map((_, i) => `${3 + i * 2} 0 R`).join(' ')}]>>`,
    ...sheets.flatMap(([W, H, content, link], i) => [
      `<</Type/Page/Parent 2 0 R/MediaBox[0 0 ${W} ${H}]/Contents ${4 + i * 2} 0 R${link ? `/Annots[<</Type/Annot/Subtype/Link/Rect[0 0 ${W} ${H}]/A<</S/URI/URI(${link})>>>>]` : ''}/Resources<</ExtGState<</M<</CA 0.5/ca 0.5>>>>/Font<</F<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>/Shading<</S<</ShadingType 2/ColorSpace/DeviceRGB/Coords[0 0 100 0]/Function<</FunctionType 2/Domain[0 1]/C0[1 0 0]/C1[0 0 1]/N 1>>>>>>>>>>`,
      `<</Length ${content.length}>>\nstream\n${content}\nendstream`,
    ]),
  ];
  let out = '%PDF-1.4\n';
  const at = objs.map((o, i) => {
    const pos = out.length;
    out += `${i + 1} 0 obj\n${o}\nendobj\n`;
    return pos;
  });
  const xref = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${at.map((p) => `${String(p).padStart(10, '0')} 00000 n \n`).join('')}trailer<</Size ${objs.length + 1}/Root 1 0 R>>\nstartxref\n${xref}\n%%EOF`;
  return new TextEncoder().encode(out);
}

async function read(W, H, content) {
  const pdf = await pdfjs.getDocument({ data: makePdf(W, H, content), verbosity: 0 }).promise;
  const page = await pdf.getPage(1);
  const list = await page.getOperatorList();
  const shapes = readShapes(list, pdfjs.OPS, page.getViewport({ scale: 1 }).transform);
  await pdf.destroy();
  return { list, shapes, page: await parsePage(shapes, W, H) };
}

// Ось пера → контур, каким его пишет iDroo.
const outline = (pts, size) => getStroke(pts, { size, thinning: 0, smoothing: 0.5, streamline: 0, simulatePressure: false, last: true });
const fillPath = (poly) => `${poly.map(([x, y], i) => `${f(x)} ${f(y)} ${i ? 'l' : 'm'}`).join(' ')} h f`;

// Капсула: отрезок с полукругами на концах. Как у GoodNotes, обход начинается
// у первого конца: эта точка лежит на контуре предыдущей капсулы.
function capsule(x0, y0, x1, y1, w) {
  const a = Math.atan2(y1 - y0, x1 - x0);
  const arc = (x, y, from) => Array.from({ length: 9 }, (_, i) => [x + (w / 2) * Math.cos(from + (Math.PI * i) / 8), y + (w / 2) * Math.sin(from + (Math.PI * i) / 8)]);
  return [...arc(x0, y0, a + Math.PI / 2), ...arc(x1, y1, a - Math.PI / 2)];
}

const wave = (x, y, n = 40) => Array.from({ length: n }, (_, i) => [x + i * 1.5, y + 10 * Math.sin(i / 6)]);
const farthest = (axis, line) => {
  let far = 0;
  for (let i = 0; i < axis.length; i += 3) {
    let d = Infinity;
    for (let j = 1; j < line.length; j++) {
      const [ax, ay] = line[j - 1];
      const [bx, by] = line[j];
      const t = Math.max(0, Math.min(1, ((axis[i] - ax) * (bx - ax) + (axis[i + 1] - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)));
      d = Math.min(d, Math.hypot(axis[i] - ax - (bx - ax) * t, axis[i + 1] - ay - (by - ay) * t));
    }
    far = Math.max(far, d);
  }
  return far;
};

test('контур штриха превращается обратно в ось с толщиной', () => {
  const line = wave(20, 50);
  const a = centerline(outline(line, 2).flat());
  assert.ok(a.length > 30);
  // У самых кончиков ось может вильнуть, но из штриха (полтолщины) не выходит.
  assert.ok(farthest(a, line) < 1, `ось ушла на ${farthest(a, line)}`);
  assert.ok(farthest(a.slice(18, -18), line) < 0.5, `середина оси ушла на ${farthest(a.slice(18, -18), line)}`);
  const ws = a.filter((_, i) => i % 3 === 2).sort((x, y) => x - y);
  assert.ok(Math.abs(ws[ws.length >> 1] - 2) < 0.3, `толщина ${ws[ws.length >> 1]}`);
  // Оба конца на месте: штрих не укоротился.
  const ends = [[a[0], a[1]], [a[a.length - 3], a[a.length - 2]]];
  for (const [x, y] of [line[0], line[line.length - 1]]) assert.ok(Math.min(...ends.map((e) => Math.hypot(e[0] - x, e[1] - y))) < 1.6);
});

test('GoodNotes: цепочка капсул — один штрих, а не десятки', async () => {
  const line = wave(60, 400, 60);
  const caps = line.slice(1).map((p, i) => fillPath(capsule(...line[i], ...p, 1.6)).replace(/ f$/, ''));
  const { page } = await read(455, 588, `0.96 0.96 0.9 rg 0 0 455 588 re f 0 0 0 rg ${caps.join(' ')} f`);
  assert.equal(page.inks.length, 1);
  assert.equal(page.rest.length, 0);
  assert.ok(Math.abs(page.inks[0].w - 1.6) < 0.2);
  assert.ok(farthest(page.inks[0].axis, line.map(([x, y]) => [x, 588 - y])) < 0.4);
});

test('путь на стыке порций pdf.js не теряет начало', async () => {
  // Штрихов столько, что команд больше тысячи: pdf.js режет их на порции, и
  // раньше штрих на стыке начинался в углу листа.
  const n = 900;
  const parts = [];
  for (let i = 0; i < n; i++) parts.push(`${i % 2 ? '0 0 0' : '1 0 0'} rg ${fillPath(outline(wave(300 + (i % 30) * 70, 300 + Math.floor(i / 30) * 60, 8), 1.2))}`);
  const { list, page } = await read(3000, 3000, parts.join('\n'));
  const { OPS } = pdfjs;
  assert.ok(list.fnArray.some((fn, i) => fn === OPS.constructPath && list.fnArray[i - 1] === OPS.constructPath), 'случай не воспроизвёлся: путь на стыке не разрезан');
  assert.equal(page.inks.length, n);
  for (const k of page.inks) for (let i = 0; i < k.axis.length; i += 3) assert.ok(k.axis[i] > 250 && k.axis[i + 1] > 250, 'штрих ушёл в угол листа');
});

test('огромное полотно: масштаб по толщине почерка, маркер и пунктир на месте', async () => {
  const pens = Array.from({ length: 20 }, (_, i) => fillPath(outline(wave(100 + i * 90, 5000), 0.8)));
  const { page } = await read(5000, 14000, `0 0 0 rg ${pens.join(' ')} q /M gs 6 w 1 J 1 0.9 0 RG 100 900 m 300 900 l S Q q [4 4] 0 d 1 w 0 0 1 RG 100 700 m 500 700 l S Q`);
  assert.equal(page.inks.length, 22);
  const z = scaleFor(page);
  assert.ok(z * 0.8 > 3 && z * 0.8 < 4.2, `ручка станет ${z * 0.8}`);
  const items = page.inks.map((k) => inkItem(k, z, 0, 0));
  assert.equal(items.filter((it) => it.tool === 'pen').length, 20);
  const marker = items.find((it) => it.tool === 'marker');
  assert.equal(marker.color, '#ffe600');
  assert.ok(items.some((it) => it.kind === 'shape' && it.dash));
  for (const it of items) for (const v of it.pts || []) assert.ok(Number.isFinite(v));
});

test('прямоугольник не выгибается: у концов длинных сторон есть точки', async () => {
  const { page } = await read(455, 588, '1 w 1 0 0 RG 100 100 200 80 re S');
  const { pts } = inkItem(page.inks[0], scaleFor(page), 0, 0);
  assert.ok(pts.length / 3 >= 13);
  const xs = pts.filter((_, i) => i % 3 === 0);
  assert.ok(Math.abs(Math.max(...xs) - Math.min(...xs) - 200 * (1000 / 455)) < 1);
});

test('печатный лист остаётся картинкой, пометки поверх него — линиями', async () => {
  const text = 'BT /F 14 Tf 60 780 Td (Problem 1. Find the equilibrium.) Tj ET';
  const bars = Array.from({ length: 30 }, (_, i) => `60 ${700 - i * 20} m 120 ${700 - i * 20} l S`).join(' ');
  const plain = (await read(595, 842, `${text} 0.7 w ${bars}`)).page;
  assert.ok(plain.asImage && !plain.backdrop);
  const notes = Array.from({ length: 15 }, (_, i) => fillPath(outline(wave(200, 100 + i * 40), 1.5))).join(' ');
  const noted = (await read(595, 842, `${text} 0.7 w ${bars} 1 0 0 rg ${notes}`)).page;
  assert.ok(noted.backdrop && !noted.asImage);
  assert.equal(noted.inks.length, 15);
});

test('цветная обложка уходит картинкой целиком', async () => {
  const { page } = await read(455, 588, `0.8 0.85 0.5 rg 0 0 455 588 re f 0 0.3 0.3 rg ${fillPath(outline(wave(100, 300), 30))}`);
  assert.ok(page.asImage);
});

test('набранный текст: строка собирается, скрытый текст распознавания не виден', async () => {
  const { page } = await read(4000, 9000, 'BT /F 20 Tf 100 800 Td (Supply ) Tj (and demand) Tj ET BT 3 Tr /F 20 Tf 100 600 Td (hidden) Tj ET');
  assert.deepEqual(page.texts.map((t) => t.text), ['Supply and demand']);
  const it = textItem(page.texts[0], 2, 0, 0);
  assert.equal(it.kind, 'text');
  assert.ok(Math.abs(it.fs - 40) < 0.5);
});

test('сотня клякс на полотне не превращается в сотню картинок', async () => {
  const pens = Array.from({ length: 200 }, (_, i) => fillPath(outline(wave(100 + (i % 50) * 90, 6000 - Math.floor(i / 50) * 100), 0.8)));
  // Клякса: квадратик чуть толще ручки. Крупная фигура — закрашенный треугольник.
  const blobs = Array.from({ length: 150 }, (_, i) => `${100 + i * 20} 4000 1.6 1.4 re f`);
  const { page } = await read(5000, 14000, `0 0 0 rg ${pens.join(' ')} ${blobs.join(' ')} 1000 2000 m 1400 2000 l 1200 2300 l h f`);
  assert.equal(page.rest.length, 1);
  assert.equal(page.inks.length, 350);
  const { axis: a, w } = page.inks.find((k) => k.axis[1] > 9000);
  const area = w * Math.hypot(a[0] - a[a.length - 3], a[1] - a[a.length - 2]) + (Math.PI * w * w) / 4;
  assert.ok(Math.abs(area - 1.6 * 1.4) < 0.5, `площадь кляксы стала ${area}`);
  assert.ok(page.inks.every((k, i, all) => !i || all[i - 1].order <= k.order));
});

// ---------- Ничего не пропадает молча ----------

const lib = { ...pdfjs, getDocument: (o) => pdfjs.getDocument({ ...o, verbosity: 0 }) };
async function bring(sheets) {
  const doc = new Y.Doc();
  const bytes = makePages(sheets);
  const got = await importPdf({ arrayBuffer: async () => bytes.buffer }, { lib, doc, origin: 'я', page: 'p', spot: () => ({ x: 0, y: 0 }), store: async () => 'x', pause: async () => {} });
  return { got, items: [...doc.getMap('strokes').values()] };
}
const scrawl = (n, y = 100) => `0 0 0 rg ${Array.from({ length: n }, (_, i) => fillPath(outline(wave(60 + i * 5, y + i * 20), 1.2))).join(' ')}`;

test('после полотна iDroo второй лист с записями переносится, а не пропадает', async () => {
  const { got, items } = await bring([[5000, 14000, scrawl(20)], [455, 588, scrawl(8)]]);
  assert.equal(items.length, 28);
  assert.equal(got.pages, 2);
  assert.equal(importGaps(got), '');
});

test('реклама iDroo после полотна не переносится, и об этом известно', async () => {
  const { got, items } = await bring([[5000, 14000, scrawl(20)], [600, 420, scrawl(8), 'https://idroo.com/']]);
  assert.equal(items.length, 20);
  assert.equal(got.ads, 1);
});

test('больше двухсот листов: перенеслись первые, человек узнаёт про остальные', async () => {
  const { got, items } = await bring(Array.from({ length: 203 }, () => [455, 588, scrawl(1)]));
  assert.equal(items.length, 200);
  assert.equal(got.over, 3);
  assert.match(importGaps(got), /первые 200 страниц из 203/);
});

test('градиент перенести нельзя — он попадает в счёт потерь', async () => {
  const { got } = await bring([[455, 588, `${scrawl(8)} q 300 300 80 80 re W n /S sh Q`]]);
  assert.equal(got.lost, 1);
  assert.match(importGaps(got), /Не перенеслось рисунков: 1/);
});

test('обрыв на середине помечен: часть доски уже на поле', async () => {
  const doc = new Y.Doc();
  const map = doc.getMap('strokes');
  // Связь с доской пропала, когда первая порция уже легла.
  const run = importPdf({ arrayBuffer: async () => makePages([[5000, 14000, scrawl(650)]]).buffer }, { lib, doc, origin: 'я', page: 'p', spot: () => ({ x: 0, y: 0 }), store: async () => 'x', pause: async () => {}, alive: () => !map.size });
  await assert.rejects(run, (err) => err.partial === true);
  assert.equal(map.size, 300);
});
