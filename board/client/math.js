// Набранные формулы: в панелях — обычный KaTeX, на листе — он же, но на canvas.
//
// Лист рисует canvas (поверх формулы пишут пером, она уходит в PDF и двигается
// лассо), а KaTeX умеет только HTML. Поэтому формулу один раз верстает KaTeX в
// невидимом блоке, а мы снимаем с неё точные места: знаки, черту дроби, корни.
// Получается список «что где нарисовать» в долях кегля, без картинок.

import { richSegments, tableAt, texMath } from './problem.js';

const EM = 100; // кегль невидимого блока: чем крупнее, тем точнее места
const SCALE = 1.12; // формула чуть крупнее строки: у шрифта KaTeX низкие строчные

let lib = null;
let loading = null;
let host = null;
const boxes = new Map();

export const mathReady = () => !!lib;

function addScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = src;
    s.onload = resolve;
    s.onerror = () => reject(new Error('формулы не загрузились'));
    document.head.appendChild(s);
  });
}

// Загрузить KaTeX и его шрифты. Не вышло — остаёмся на простом тексте (texMath).
export function loadMath() {
  if (!loading) {
    loading = (async () => {
      const css = document.getElementById('emb-math-css');
      const js = document.getElementById('emb-math');
      if (css && js) {
        document.head.appendChild(Object.assign(document.createElement('style'), { textContent: css.textContent }));
        await addScript(URL.createObjectURL(new Blob([js.textContent], { type: 'text/javascript' })));
      } else {
        const link = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: 'math.css' });
        const styled = new Promise((resolve, reject) => {
          link.onload = resolve;
          link.onerror = () => reject(new Error('стили формул не загрузились'));
        });
        document.head.appendChild(link);
        await Promise.all([styled, addScript('math.js')]);
      }
      await Promise.all([
        '16px KaTeX_Main', 'bold 16px KaTeX_Main', 'italic 16px KaTeX_Math', '16px KaTeX_Size1', '16px KaTeX_Size2',
        '16px KaTeX_Size3', '16px KaTeX_Size4', '16px KaTeX_AMS',
      ].map((f) => document.fonts.load(f, 'x(')));
      lib = window.boardKatex;
      return true;
    })().catch(() => {
      loading = null; // связь вернётся — попробуем ещё раз
      return false;
    });
  }
  return loading;
}

const OPTIONS = { throwOnError: false, strict: 'ignore', trust: false, maxExpand: 200, errorColor: 'currentColor' };

// Формула на листе: [{ w, asc, desc, ops }] — куски, между которыми можно
// перенести строку. Размеры в кеглях. null — KaTeX ещё не готов.
export function mathPieces(tex, display) {
  if (!lib) return null;
  const key = `${display ? 'D' : 'I'}${tex}`;
  let rec = boxes.get(key);
  if (rec === undefined) {
    try {
      rec = measureMath(tex, display);
    } catch {
      rec = null;
    }
    boxes.set(key, rec);
    if (boxes.size > 3000) boxes.delete(boxes.keys().next().value);
  }
  return rec;
}

function measureMath(tex, display) {
  if (!host) {
    host = document.createElement('div');
    host.setAttribute('aria-hidden', 'true');
    host.style.cssText = `position:absolute;left:0;top:-10000px;visibility:hidden;white-space:nowrap;font-size:${EM}px;line-height:1.2;pointer-events:none`;
    document.body.appendChild(host);
  }
  // Пустой блок нулевой высоты стоит ровно на строке — от него и считаем.
  host.innerHTML = '<span style="display:inline-block;width:0;height:0"></span><span></span>';
  // Выносную формулу верстаем строчной с \displaystyle: блок KaTeX растянулся бы на всю ширину.
  lib.render(display ? `\\displaystyle{${tex}}` : tex, host.lastChild, { ...OPTIONS, output: 'html', macros: {} });
  const root = host.querySelector('.katex');
  if (!root) return null; // ошибка разбора: пусть останется простой текст
  root.style.fontSize = `${EM * SCALE}px`;
  const base = host.firstChild.getBoundingClientRect().bottom;
  const ctx = (measureMath.ctx ||= document.createElement('canvas').getContext('2d'));
  const out = [];
  for (const el of root.querySelectorAll('.katex-html > .base')) {
    const box = el.getBoundingClientRect();
    const piece = { w: box.width / EM, asc: (base - box.top) / EM, desc: (box.bottom - base) / EM, ops: [] };
    collect(el, piece.ops, ctx, box.left, base);
    out.push(piece);
  }
  host.textContent = '';
  return out.length ? out : null;
}

function collect(el, ops, ctx, left, base) {
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const s = n.nodeValue.replace(/[\u200b\u2060]/g, '');
    if (!s.trim()) continue;
    const st = getComputedStyle(n.parentElement);
    const px = parseFloat(st.fontSize);
    range.selectNodeContents(n);
    const r = range.getBoundingClientRect();
    ctx.font = `${st.fontStyle} ${st.fontWeight} ${px}px ${st.fontFamily}`;
    const m = ctx.measureText(s);
    const up = m.fontBoundingBoxAscent;
    const down = m.fontBoundingBoxDescent;
    ops.push({
      t: 's', s, font: [`${st.fontStyle} ${st.fontWeight} `, `px ${st.fontFamily}`], k: px / EM,
      x: (r.left - left) / EM, y: (r.top + (r.height - up - down) / 2 + up - base) / EM,
      ...(st.color !== getComputedStyle(host).color ? { color: st.color } : {}),
    });
  }
  // Черта дроби, подчёркивания, \rule — рамки элементов.
  for (const n of el.querySelectorAll('.frac-line, .overline-line, .underline-line, .hline, .hdashline, .rule')) {
    const st = getComputedStyle(n);
    const r = n.getBoundingClientRect();
    const bottom = parseFloat(st.borderBottomWidth) || 0;
    const h = n.classList.contains('rule') ? r.height : bottom;
    if (h > 0 && r.width > 0) ops.push({ t: 'r', x: (r.left - left) / EM, y: (r.bottom - h - base) / EM, w: r.width / EM, h: h / EM });
  }
  for (const n of el.querySelectorAll('.vertical-separator')) {
    const r = n.getBoundingClientRect();
    ops.push({ t: 'r', x: (r.left - left) / EM, y: (r.top - base) / EM, w: 0.05, h: r.height / EM });
  }
  // Корень, широкие скобки и стрелки — svg с одним контуром, обрезанный рамкой.
  for (const svg of el.querySelectorAll('svg')) {
    const vb = (svg.getAttribute('viewBox') || '').split(/[ ,]+/).map(Number);
    if (vb.length !== 4 || !vb[3]) continue;
    const r = svg.getBoundingClientRect();
    const clip = (svg.closest('.hide-tail') || svg.parentElement).getBoundingClientRect();
    const par = svg.getAttribute('preserveAspectRatio') || 'xMidYMid meet';
    const kx = r.width / vb[2];
    const ky = r.height / vb[3];
    const k = par === 'none' ? 0 : par.includes('slice') ? Math.max(kx, ky) : Math.min(kx, ky);
    const sx = k || kx;
    const sy = k || ky;
    const shift = par.startsWith('xMax') ? r.width - vb[2] * sx : par.startsWith('xMid') ? (r.width - vb[2] * sx) / 2 : 0;
    for (const p of svg.querySelectorAll('path')) {
      ops.push({
        t: 'p', d: p.getAttribute('d'), kx: sx / EM, ky: sy / EM,
        x: (r.left + shift - left) / EM - (vb[0] * sx) / EM, y: (r.top - base) / EM - (vb[1] * sy) / EM,
        clip: [(clip.left - left) / EM, (clip.top - base) / EM, clip.width / EM, clip.height / EM],
      });
    }
    for (const q of svg.querySelectorAll('line')) {
      const at = (name, size) => { // \cancel: координаты в процентах
        const v = q.getAttribute(name) || '0';
        return v.endsWith('%') ? (parseFloat(v) / 100) * size : parseFloat(v);
      };
      ops.push({
        t: 'l', x0: (r.left + at('x1', r.width) - left) / EM, y0: (r.top + at('y1', r.height) - base) / EM,
        x1: (r.left + at('x2', r.width) - left) / EM, y1: (r.top + at('y2', r.height) - base) / EM,
      });
    }
  }
}

// Нарисовать кусок формулы: x — левый край, y — базовая линия строки.
export function paintMath(ctx, piece, x, y, fs, color) {
  ctx.save();
  ctx.translate(x, y);
  ctx.fillStyle = color;
  ctx.strokeStyle = color;
  ctx.textBaseline = 'alphabetic';
  for (const op of piece.ops) {
    if (op.t === 's') {
      ctx.font = `${op.font[0]}${op.k * fs}${op.font[1]}`;
      if (op.color) ctx.fillStyle = op.color;
      ctx.fillText(op.s, op.x * fs, op.y * fs);
      if (op.color) ctx.fillStyle = color;
    } else if (op.t === 'r') {
      ctx.fillRect(op.x * fs, op.y * fs, op.w * fs, op.h * fs);
    } else if (op.t === 'l') {
      ctx.lineWidth = 0.046 * fs;
      ctx.beginPath();
      ctx.moveTo(op.x0 * fs, op.y0 * fs);
      ctx.lineTo(op.x1 * fs, op.y1 * fs);
      ctx.stroke();
    } else {
      ctx.save();
      ctx.beginPath();
      ctx.rect(...op.clip.map((v) => v * fs));
      ctx.clip();
      ctx.translate(op.x * fs, op.y * fs);
      ctx.scale(op.kx * fs, op.ky * fs);
      ctx.fill((op.path ||= new Path2D(op.d)));
      ctx.restore();
    }
  }
  ctx.restore();
}

// Текст с формулами в обычный DOM: ответ помощника, предпросмотр задачи,
// строки поиска. Текст идёт только через textContent, формулы — через KaTeX.
export function fillText(el, src, { inline = false, sources = null, onDraw = null } = {}) {
  const draw = () => {
    el.textContent = '';
    let list = null;
    const lines = String(src).split('\n');
    for (let at = 0; at < lines.length; at++) {
      const line = lines[at].trim();
      if (!line) continue;
      const grid = inline ? null : tableAt(lines, at);
      if (grid) {
        list = null;
        at = grid.next - 1;
        const box = document.createElement('div');
        box.className = 'tablebox';
        const table = box.appendChild(document.createElement('table'));
        grid.rows.forEach((row, n) => {
          const tr = table.appendChild(document.createElement('tr'));
          for (const cell of row) fillLine(tr.appendChild(document.createElement(n ? 'td' : 'th')), cell, true, sources);
        });
        el.appendChild(box);
        continue;
      }
      const bullet = /^(?:•|\d{1,2}[.)])\s+/.exec(line);
      let box = el;
      if (!inline) {
        box = document.createElement(bullet ? 'li' : 'p');
        if (bullet) {
          if (!list) {
            list = document.createElement('ul');
            el.appendChild(list);
          }
          list.appendChild(box);
          const mark = document.createElement('span');
          mark.className = 'lead';
          mark.textContent = bullet[0].trim();
          box.appendChild(mark);
          const body = document.createElement('div');
          box.appendChild(body);
          box = body;
        } else {
          list = null;
          el.appendChild(box);
        }
      } else if (el.childNodes.length) el.appendChild(document.createTextNode(' '));
      fillLine(box, bullet && !inline ? line.slice(bullet[0].length) : line, inline, sources);
    }
  };
  draw();
  if (!lib && String(src).includes('$')) loadMath().then((ok) => ok && el.isConnected && (draw(), onDraw?.()));
}

// Одна строка: слова, жирное, формулы. Знак препинания сразу после формулы
// кладём внутрь её последнего куска: иначе браузер переносит точку на новую строку.
function fillLine(box, line, inline, sources) {
  let last = null; // последний кусок формулы в строке
  for (const seg of richSegments(line)) {
    if (seg.t === 'math') {
      const disp = seg.disp && !inline;
      const span = document.createElement(disp ? 'div' : 'span');
      if (disp) span.className = 'dispmath';
      if (lib) lib.render(seg.s, span, { ...OPTIONS, displayMode: disp, macros: {} });
      else span.textContent = texMath(seg.s);
      box.appendChild(span);
      last = disp ? null : [...span.querySelectorAll('.katex-html > .base')].pop();
      continue;
    }
    let words = seg.s;
    const tail = last && /^[.,;:!?)»%]+/.exec(words)?.[0];
    if (tail) {
      const mark = document.createElement('span');
      mark.className = 'mtail';
      mark.textContent = tail;
      last.appendChild(mark);
      words = words.slice(tail.length);
    }
    last = null;
    const node = seg.b ? document.createElement('b') : null;
    addWords(node || box, words, sources);
    if (node) box.appendChild(node);
  }
}

// Слова со сносками: [1] — ссылка на источник ответа.
function addWords(box, text, sources) {
  for (const part of sources?.length ? text.split(/(\s*\[\d+(?:\s*,\s*\d+)*\])/) : [text]) {
    const ref = sources?.length && /^\s*\[([\d\s,]+)\]$/.exec(part);
    if (!ref) {
      if (part) box.appendChild(document.createTextNode(part));
      continue;
    }
    for (const n of ref[1].split(',').map(Number)) {
      const src = sources.find((s, i) => (s.n || i + 1) === n);
      if (!src) continue;
      const a = document.createElement('a');
      a.className = 'ref';
      a.textContent = String(n);
      a.href = src.url;
      a.target = '_blank';
      a.rel = 'noopener nofollow';
      a.title = src.title || src.host || '';
      box.appendChild(a);
    }
  }
}
