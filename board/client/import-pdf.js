// Перенос чужой доски: PDF из iDroo, GoodNotes и похожих → линии нашего поля.
//
//   PDF → pdf-ink.js (что нарисовано) → import-ink.js (линии, текст) → сюда:
//   картинки, раскладка страниц, запись в документ порциями.
//
// Вызывает main.js, когда на поле без границ вставили PDF. Если линий в файле
// нет (скан, PDF с Android), возвращает null — тогда PDF кладут картинкой, как
// раньше.

import { nextT, PAGE_GAP, newStrokeId, strokesOf } from './model.js';
import { encodeImage } from './assets.js';
import { PAINT, readShapes } from './pdf-ink.js';
import { cornersOf, inkItem, isHuge, parsePage, scaleFor, textItem } from './import-ink.js';

const MAX_PAGES = 200; // больше не берём, но человеку об этом говорим (over)
const CHUNK = 300; // элементов за раз: одно сообщение серверу — десятки килобайт
const MIN_INKS = 5; // меньше линий на весь файл — это не рукопись

// Пауза между порциями: вкладка успевает перерисоваться, а сервер принять —
// больше 200 сообщений в секунду от одного человека он отбрасывает.
const frame = () => new Promise((r) => setTimeout(r, 10));

// Объект страницы pdf.js (картинка приходит позже списка команд).
const pdfObject = (page, id) =>
  new Promise((resolve) => {
    const from = String(id).startsWith('g_') ? page.commonObjs : page.objs;
    const timer = setTimeout(() => resolve(null), 15000);
    from.get(id, (v) => {
      clearTimeout(timer);
      resolve(v);
    });
  });

// Картинка pdf.js → то, что умеет рисовать canvas.
function drawable(img) {
  if (!img) return null;
  if (img.bitmap) return img.bitmap;
  if (!img.data || !img.width) return null;
  const { width: w, height: h, data, kind } = img;
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const g = c.getContext('2d');
  const out = g.createImageData(w, h);
  if (kind === 3) out.data.set(data.subarray(0, out.data.length));
  else if (kind === 2) {
    for (let i = 0, j = 0; j < out.data.length; i += 3, j += 4) {
      out.data[j] = data[i];
      out.data[j + 1] = data[i + 1];
      out.data[j + 2] = data[i + 2];
      out.data[j + 3] = 255;
    }
  } else {
    const row = (w + 7) >> 3;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const v = data[y * row + (x >> 3)] & (128 >> (x & 7)) ? 255 : 0;
        out.data.set([v, v, v, 255], (y * w + x) * 4);
      }
    }
  }
  g.putImageData(out, 0, 0);
  return c;
}

// Картинка на листе: повороты и обрезка уже учтены, в документ идёт готовый
// прямоугольник.
async function placeImage(page, k, OPS) {
  if (k.op === OPS.paintImageMaskXObject) return null;
  const raw = typeof k.arg === 'string' ? await pdfObject(page, k.arg) : k.arg;
  const src = drawable(raw);
  if (!src) return null;
  const all = cornersOf(k.m);
  const b = k.clip
    ? { x0: Math.max(all.x0, k.clip.x0), y0: Math.max(all.y0, k.clip.y0), x1: Math.min(all.x1, k.clip.x1), y1: Math.min(all.y1, k.clip.y1) }
    : all;
  const w = b.x1 - b.x0;
  const h = b.y1 - b.y0;
  if (!(w > 0.5 && h > 0.5)) return null;
  // Точек столько же, сколько в исходной картинке: чётче не станет.
  const s = Math.min(src.width / Math.hypot(k.m[0], k.m[1]), 4000 / Math.max(w, h));
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w * s));
  c.height = Math.max(1, Math.round(h * s));
  const g = c.getContext('2d');
  g.fillStyle = '#fff';
  g.fillRect(0, 0, c.width, c.height);
  g.setTransform(k.m[0] * s, k.m[1] * s, k.m[2] * s, k.m[3] * s, (k.m[4] - b.x0) * s, (k.m[5] - b.y0) * s);
  g.scale(1 / src.width, -1 / src.height);
  g.drawImage(src, 0, -src.height);
  return { source: c, box: { x: b.x0, y: b.y0, w, h } };
}

// Закрашенные фигуры, которые линией не стали, — одной картинкой на пятно.
function paintRest(r, z) {
  const pad = 1;
  const b = r.box;
  const w = b.x1 - b.x0 + pad * 2;
  const h = b.y1 - b.y0 + pad * 2;
  const s = Math.min(z * 2, 2000 / Math.max(w, h));
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w * s));
  c.height = Math.max(1, Math.round(h * s));
  const g = c.getContext('2d');
  g.scale(s, s);
  g.translate(pad - b.x0, pad - b.y0);
  g.globalAlpha = r.alpha;
  g.fillStyle = r.color;
  g.beginPath();
  for (const sub of r.subs) {
    g.moveTo(sub[0], sub[1]);
    for (let i = 2; i < sub.length; i += 2) g.lineTo(sub[i], sub[i + 1]);
    g.closePath();
  }
  g.fill();
  return { source: c, box: { x: b.x0 - pad, y: b.y0 - pad, w, h } };
}

// Страница картинкой. hide — номера закрасок (at) с перенесёнными линиями:
// на подложке их быть не должно, иначе они задвоятся. Если pdf.js не дал их
// спрятать (сменилась версия), возвращает null.
async function paintSheet(page, vp, OPS, hide = null) {
  const s = 2000 / Math.max(vp.width, vp.height);
  const big = page.getViewport({ scale: s });
  const c = document.createElement('canvas');
  c.width = Math.round(big.width);
  c.height = Math.round(big.height);
  const g = c.getContext('2d');
  g.fillStyle = '#fff';
  g.fillRect(0, 0, c.width, c.height);
  const task = page.render({ canvasContext: g, viewport: big });
  let hidden = 0;
  if (hide) {
    const paint = new Set(PAINT.map((name) => OPS[name]));
    let ready = false;
    let n = 0;
    task.onContinue = async (go) => {
      const list = [...(page._intentStates?.values() || [])].find((st) => st.renderTasks?.size)?.operatorList;
      if (!ready && list) {
        while (!list.lastChunk) await frame(); // прятать надо до начала рисования
        ready = true;
        list.fnArray.forEach((fn, i, fns) => {
          if (!paint.has(fn)) return;
          if (hide.has(n++)) {
            fns[i] = OPS.endPath;
            hidden += 1;
          }
        });
      }
      go();
    };
  }
  await task.promise;
  if (hide && hidden < hide.size) return null;
  return { source: c, box: { x: 0, y: 0, w: vp.width, h: vp.height } };
}

// Лист с рекламой, который бесплатный iDroo кладёт после доски. Текст на нём
// нарисован кривыми, узнать его можно только по ссылке на iDroo (так на всех
// четырёх досках из восьми, где он есть). Любой другой небольшой лист после
// полотна — часть урока.
async function isAd(page) {
  return (await page.getAnnotations()).some((a) => /^https?:\/\/([^/]*\.)?idroo\./i.test(a.url || ''));
}

// Что перенеслось не целиком — словами для человека. Пусто — перенеслось всё.
export function importGaps({ pages = 0, over = 0, ads = 0, lost = 0 }) {
  const out = [];
  if (over) out.push(`Перенеслись первые ${pages + ads} страниц из ${pages + ads + over}. Остальные вставьте отдельным файлом.`);
  if (lost) out.push(`Не перенеслось рисунков: ${lost}. Сверьте доску с исходным файлом.`);
  return out.join(' ');
}

// lib — pdf.js, spot(w, h) — где на поле начинать, store(blob) — положить
// картинку и вернуть адрес, step(текст) — строка для человека, alive() — доска
// ещё та же, pause() — дождаться, пока сервер примет отправленное,
// put(fn) — выполнить запись на доску (там её собирают в один шаг отмены).
export async function importPdf(file, { lib, doc, origin, page: field, spot, store, step = () => {}, alive = () => true, pause = frame, put = (fn) => fn(), local = false }) {
  const { OPS } = lib;
  const data = new Uint8Array(await file.arrayBuffer());
  const pdf = await lib.getDocument({ data, isEvalSupported: false }).promise;
  const check = () => {
    if (!alive()) throw new Error('вы открыли другую доску');
  };
  let done = 0; // элементов уже на доске
  try {
    // Сначала весь файл разбираем, потом кладём: если линий нет, на доске не
    // останется половины страниц.
    const parsed = [];
    let inks = 0;
    let huge = false;
    let ads = 0;
    const total = Math.min(pdf.numPages, MAX_PAGES);
    for (let n = 1; n <= total; n++) {
      const page = await pdf.getPage(n);
      const vp = page.getViewport({ scale: 1 });
      if (n === 1) huge = isHuge(vp.width, vp.height);
      else if (huge && !isHuge(vp.width, vp.height) && (await isAd(page))) {
        ads += 1;
        continue;
      }
      const read = (part) => {
        check();
        step(huge && n === 1 ? `Читаю доску: ${Math.round(part * 100)} %` : `Читаю доску: страница ${n} из ${total}`);
        return pause();
      };
      await read(0);
      const list = await page.getOperatorList();
      check();
      // Точность кривых — от размера листа: у полотна iDroo почерк мельче точки.
      const got = await parsePage(readShapes(list, OPS, vp.transform, { tol: huge ? 0.01 : 0.02 }), vp.width, vp.height, read);
      if (!got.asImage) inks += got.inks.length;
      parsed.push({ page, vp, got });
    }
    if (inks < MIN_INKS) return null;

    const z0 = scaleFor(parsed[0].got);
    const at = spot(parsed[0].got.W * z0, parsed[0].got.H * z0);
    const map = strokesOf(doc);
    const started = nextT(doc);
    let order = 0;
    let y = at.y;
    let lost = 0;
    let images = 0;
    let moved = 0; // линий перенесено на самом деле
    let width = 0;
    let queue = [];
    const flush = async () => {
      if (!queue.length) return;
      check();
      const part = queue;
      queue = [];
      put(() => doc.transact(() => {
        for (const it of part) map.set(it.id, it);
      }, origin));
      done += part.length;
      step(`Переношу: ${Math.min(99, Math.round((done / Math.max(1, inks)) * 100))} %`);
      await pause();
    };
    const add = async (item) => {
      order += 1;
      queue.push({ ...item, id: newStrokeId(doc), page: field, author: doc.clientID, t: started + order / 1000 });
      if (queue.length >= CHUNK) await flush();
    };
    const addInk = (k, z) => {
      moved += 1;
      return add(inkItem(k, z, at.x, y));
    };
    const addImage = async (pic, z, extra = {}, png = false) => {
      const enc = await encodeImage(pic.source, pic.source.width, pic.source.height, { local, png });
      let src;
      try {
        src = await store(enc.blob);
      } catch (err) {
        // Целый лист потерять нельзя, а одна вложенная картинка не дошла (сервер
        // берёт их не больше 120 за десять минут) — не повод бросать доску на
        // середине: их число вернётся в lost.
        if (extra.pdf) throw err;
        lost += 1;
        return;
      }
      check();
      images += 1;
      const b = pic.box;
      await add({ kind: 'image', x: at.x + b.x * z, y: y + b.y * z, w: b.w * z, h: b.h * z, src, ...extra });
    };

    for (const { page, vp, got } of parsed) {
      const z = scaleFor(got);
      // Одна команда могла и закрасить фигуру, и обвести: такая обводка остаётся
      // на подложке вместе с фигурой.
      const solid = new Set(got.rest.map((k) => k.at));
      const lines = got.inks.filter((k) => !solid.has(k.at));
      const under = got.backdrop ? await paintSheet(page, vp, OPS, new Set(lines.map((k) => k.at))) : null;
      if (under) {
        await addImage(under, z, { pdf: true });
        for (const k of lines) await addInk(k, z);
      } else if (got.asImage || got.backdrop) await addImage(await paintSheet(page, vp, OPS), z, { pdf: true });
      else {
        const all = [
          ...got.inks.map((k) => ['ink', k]),
          ...got.texts.map((k) => ['text', k]),
          ...got.images.map((k) => ['image', k]),
          ...got.rest.map((k) => ['rest', k]),
        ].sort((a, b) => a[1].order - b[1].order);
        for (const [kind, k] of all) {
          if (kind === 'ink') await addInk(k, z);
          else if (kind === 'text') await add(textItem(k, z, at.x, y));
          else if (kind === 'rest') await addImage(paintRest(k, z), z, {}, true);
          else {
            const pic = await placeImage(page, k, OPS);
            if (pic) await addImage(pic, z);
            else lost += 1;
          }
        }
        lost += got.skipped;
      }
      width = Math.max(width, vp.width * z);
      y += vp.height * z + PAGE_GAP;
      page.cleanup();
    }
    await flush();
    const got = { inks: moved, images, lost, pages: parsed.length, over: pdf.numPages - total, ads };
    // Полотно iDroo в левом верхнем углу часто пустое: показываем место, где
    // писали последним.
    const last = huge && parsed[0].got.inks.filter((k) => k.axis.length > 15).pop();
    if (last) {
      return { ...got, box: { x: at.x + last.axis[0] * z0 - 500, y: at.y + last.axis[1] * z0 - 250, w: 1000, h: 500 } };
    }
    return { ...got, box: { x: at.x, y: at.y, w: width, h: y - at.y - PAGE_GAP } };
  } catch (err) {
    err.partial = done > 0; // часть доски уже лежит на поле
    throw err;
  } finally {
    await pdf.destroy();
  }
}
