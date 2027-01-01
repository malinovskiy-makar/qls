// PDF → что на нём нарисовано: линии, заливки, картинки, набранный текст.
//
// Доски iDroo и тетради GoodNotes отдают в PDF не картинку, а сами линии.
// Здесь список команд страницы pdf.js превращается в простой список фигур
// в координатах страницы (пункты, y вниз). Без DOM и без знания о нашей
// доске: проверяется тестами в node. Дальше фигуры разбирает import-ink.js.
//
// Фигура:
//   { t: 'fill'|'stroke', subs: [[x, y, x, y, …], …], color: '#rrggbb', alpha, w?, at }
//   { t: 'image', id, m: [a, b, c, d, e, f], clip: {x0,y0,x1,y1}|null, alpha }
//   { t: 'text', x, y, fs, text, color, alpha }   (y — базовая линия)
// at — которой по счёту командой закраски (PAINT) фигура нарисована: по этому
// номеру import-pdf.js прячет перенесённые линии на подложке.

export const PAINT = ['fill', 'eoFill', 'stroke', 'closeStroke', 'fillStroke', 'eoFillStroke', 'closeFillStroke', 'closeEOFillStroke'];

const mul = (m, n) => [
  m[0] * n[0] + m[2] * n[1],
  m[1] * n[0] + m[3] * n[1],
  m[0] * n[2] + m[2] * n[3],
  m[1] * n[2] + m[3] * n[3],
  m[0] * n[4] + m[2] * n[5] + m[4],
  m[1] * n[4] + m[3] * n[5] + m[5],
];
const scaleOf = (m) => Math.sqrt(Math.abs(m[0] * m[3] - m[1] * m[2]));
const hex = (a) => (typeof a[0] === 'string' ? a[0] : `#${[a[0], a[1], a[2]].map((v) => Math.round(v).toString(16).padStart(2, '0')).join('')}`);

// Кривая Безье → точки. Шаг по длине: мелким дужкам хватает двух-трёх отрезков,
// длинной кривой нужно больше.
function curve(out, x0, y0, x1, y1, x2, y2, x3, y3, tol) {
  const bend = Math.max(Math.hypot(x0 - 2 * x1 + x2, y0 - 2 * y1 + y2), Math.hypot(x1 - 2 * x2 + x3, y1 - 2 * y2 + y3));
  const n = Math.max(1, Math.min(40, Math.ceil(Math.sqrt((bend * 0.75) / tol))));
  for (let i = 1; i <= n; i++) {
    const t = i / n;
    const u = 1 - t;
    out.push(
      u * u * u * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t * t * t * x3,
      u * u * u * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t * t * t * y3,
    );
  }
}

function buildPath(OPS, ops, args, m, tol) {
  const subs = [];
  let cur = null;
  let x = 0;
  let y = 0;
  let sx = 0;
  let sy = 0;
  let k = 0;
  const X = (a, b) => m[0] * a + m[2] * b + m[4];
  const Y = (a, b) => m[1] * a + m[3] * b + m[5];
  const start = () => {
    if (!cur) {
      cur = [x, y];
      subs.push(cur);
    }
  };
  const bez = (a, b, c, d, e, f) => {
    start();
    curve(cur, x, y, a, b, c, d, e, f, tol);
    x = e;
    y = f;
  };
  for (const op of ops) {
    if (op === OPS.moveTo) {
      x = sx = X(args[k], args[k + 1]);
      y = sy = Y(args[k], args[k + 1]);
      k += 2;
      cur = null;
    } else if (op === OPS.lineTo) {
      start();
      x = X(args[k], args[k + 1]);
      y = Y(args[k], args[k + 1]);
      k += 2;
      cur.push(x, y);
    } else if (op === OPS.curveTo) {
      const p = args.slice(k, k + 6);
      k += 6;
      bez(X(p[0], p[1]), Y(p[0], p[1]), X(p[2], p[3]), Y(p[2], p[3]), X(p[4], p[5]), Y(p[4], p[5]));
    } else if (op === OPS.curveTo2) {
      const p = args.slice(k, k + 4);
      k += 4;
      bez(x, y, X(p[0], p[1]), Y(p[0], p[1]), X(p[2], p[3]), Y(p[2], p[3]));
    } else if (op === OPS.curveTo3) {
      const p = args.slice(k, k + 4);
      k += 4;
      const e = X(p[2], p[3]);
      const f = Y(p[2], p[3]);
      bez(X(p[0], p[1]), Y(p[0], p[1]), e, f, e, f);
    } else if (op === OPS.rectangle) {
      const [a, b, w, h] = args.slice(k, k + 4);
      k += 4;
      const s = [X(a, b), Y(a, b), X(a + w, b), Y(a + w, b), X(a + w, b + h), Y(a + w, b + h), X(a, b + h), Y(a, b + h), X(a, b), Y(a, b)];
      subs.push(s);
      x = sx = s[0];
      y = sy = s[1];
      cur = null;
    } else if (op === OPS.closePath) {
      if (cur) {
        if (x !== sx || y !== sy) cur.push(sx, sy);
        cur.closed = true;
      }
      x = sx;
      y = sy;
      cur = null;
    }
  }
  return subs;
}

export function boundsOf(subs) {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const s of subs) {
    for (let i = 0; i < s.length; i += 2) {
      if (s[i] < x0) x0 = s[i];
      if (s[i] > x1) x1 = s[i];
      if (s[i + 1] < y0) y0 = s[i + 1];
      if (s[i + 1] > y1) y1 = s[i + 1];
    }
  }
  return { x0, y0, x1, y1 };
}

const meet = (a, b) =>
  a ? { x0: Math.max(a.x0, b.x0), y0: Math.max(a.y0, b.y0), x1: Math.min(a.x1, b.x1), y1: Math.min(a.y1, b.y1) } : b;

// list — ответ page.getOperatorList(), base — page.getViewport({scale:1}).transform.
export function readShapes(list, OPS, base, { tol = 0.02 } = {}) {
  const out = [];
  let g = { m: base, fill: '#000000', stroke: '#000000', fa: 1, sa: 1, w: 1, dash: false, clip: null, fs: 0, dir: 1, mode: 0, rise: 0, hs: 1, cs: 0, ws: 0, lead: 0 };
  const stack = [];
  let ops = []; // путь, который ещё не нарисован
  let nums = [];
  let clipNext = false;
  let tm = [1, 0, 0, 1, 0, 0];
  let lm = tm;

  let at = -1;
  const flush = (fill, stroke) => {
    if (fill || stroke) at += 1;
    if (ops.length) {
      const path = buildPath(OPS, ops, nums, g.m, tol);
      if (path.length) {
        if (fill && g.fill) out.push({ t: 'fill', subs: path, color: g.fill, alpha: g.fa, at });
        else if (fill && g.pattern) out.push({ t: 'skip' });
        if (stroke && g.stroke) out.push({ t: 'stroke', subs: path, color: g.stroke, alpha: g.sa, w: Math.max(g.w * scaleOf(g.m), 0.05), dash: g.dash, at });
        if (clipNext) g.clip = meet(g.clip, boundsOf(path));
      }
    }
    clipNext = false;
    ops = [];
    nums = [];
  };

  const showText = (glyphs) => {
    if (!glyphs) return;
    let x = 0;
    let text = '';
    for (const gl of glyphs) {
      if (typeof gl === 'number') {
        x -= (gl / 1000) * g.fs * g.hs;
        if (gl < -180 && text) text += ' ';
        continue;
      }
      text += gl.unicode || '';
      x += ((gl.width / 1000) * g.fs + g.cs + (gl.isSpace ? g.ws : 0)) * g.hs;
    }
    const m = mul(g.m, tm);
    // Режим 3 — невидимый текст: так GoodNotes прячет распознанный почерк.
    if (text.trim() && g.mode !== 3 && g.mode !== 7 && g.fa > 0.02) {
      out.push({
        t: 'text',
        x: m[0] * 0 + m[2] * g.rise + m[4],
        y: m[1] * 0 + m[3] * g.rise + m[5],
        x1: m[0] * x + m[4],
        fs: Math.abs(g.fs) * Math.hypot(m[2], m[3]),
        text,
        color: g.fill || '#000000',
        alpha: g.fa,
      });
    }
    tm = mul(tm, [1, 0, 0, 1, x, 0]);
  };

  const { fnArray, argsArray } = list;
  for (let i = 0; i < fnArray.length; i++) {
    const a = argsArray[i];
    switch (fnArray[i]) {
      case OPS.save:
      case OPS.beginGroup:
        stack.push(g);
        g = { ...g };
        // Матрица группы повторится в paintFormXObjectBegin: здесь не применяем.
        break;
      case OPS.restore:
      case OPS.endGroup:
        if (stack.length) g = stack.pop();
        break;
      case OPS.paintFormXObjectBegin:
        stack.push(g);
        g = { ...g };
        if (a[0]) g.m = mul(g.m, a[0]);
        if (a[1]) {
          const [x0, y0, x1, y1] = a[1];
          g.clip = meet(g.clip, boundsOf(buildPath(OPS, [OPS.rectangle], [x0, y0, x1 - x0, y1 - y0], g.m, tol)));
        }
        break;
      case OPS.paintFormXObjectEnd:
        if (stack.length) g = stack.pop();
        break;
      case OPS.transform:
        g.m = mul(g.m, a);
        break;
      case OPS.setLineWidth:
        g.w = a[0];
        break;
      case OPS.setDash:
        g.dash = !!(a[0] && a[0].length && a[0].some((v) => v > 0));
        break;
      case OPS.setGState:
        for (const [k, v] of a[0]) {
          if (k === 'ca') g.fa = v;
          else if (k === 'CA') g.sa = v;
          else if (k === 'LW') g.w = v;
          else if (k === 'Font') g.fs = v[1];
        }
        break;
      case OPS.setFillRGBColor:
        g.fill = hex(a);
        g.pattern = false;
        break;
      case OPS.setStrokeRGBColor:
        g.stroke = hex(a);
        break;
      case OPS.setFillColorN:
      case OPS.setFillTransparent:
        g.fill = null; // узор: линией его не передать
        g.pattern = fnArray[i] === OPS.setFillColorN;
        break;
      case OPS.setStrokeColorN:
      case OPS.setStrokeTransparent:
        g.stroke = null;
        break;
      case OPS.constructPath:
        // Каждую тысячу команд pdf.js начинает новую порцию, и путь на стыке
        // приходит двумя кусками: второй продолжает первый с той же точки.
        ops = ops.length ? ops.concat(a[0]) : a[0];
        nums = nums.length ? nums.concat(a[1]) : a[1];
        break;
      case OPS.clip:
      case OPS.eoClip:
        clipNext = true;
        break;
      case OPS.endPath:
        flush(false, false);
        break;
      case OPS.fill:
      case OPS.eoFill:
        flush(true, false);
        break;
      case OPS.stroke:
      case OPS.closeStroke:
        flush(false, true);
        break;
      case OPS.fillStroke:
      case OPS.eoFillStroke:
      case OPS.closeFillStroke:
      case OPS.closeEOFillStroke:
        flush(true, true);
        break;
      case OPS.beginText:
        tm = lm = [1, 0, 0, 1, 0, 0];
        break;
      case OPS.setFont:
        g.fs = a[1];
        break;
      case OPS.setTextRenderingMode:
        g.mode = a[0];
        break;
      case OPS.setTextRise:
        g.rise = a[0];
        break;
      case OPS.setCharSpacing:
        g.cs = a[0];
        break;
      case OPS.setWordSpacing:
        g.ws = a[0];
        break;
      case OPS.setHScale:
        g.hs = a[0] / 100;
        break;
      case OPS.setLeading:
        g.lead = -a[0];
        break;
      case OPS.setTextMatrix:
        tm = lm = Array.isArray(a[0]) || ArrayBuffer.isView(a[0]) ? [...a[0]] : [...a];
        break;
      case OPS.moveText:
        tm = lm = mul(lm, [1, 0, 0, 1, a[0], a[1]]);
        break;
      case OPS.setLeadingMoveText:
        g.lead = a[1];
        tm = lm = mul(lm, [1, 0, 0, 1, a[0], a[1]]);
        break;
      case OPS.nextLine:
        tm = lm = mul(lm, [1, 0, 0, 1, 0, g.lead]);
        break;
      case OPS.showText:
        showText(a[0]);
        break;
      case OPS.paintImageXObject:
      case OPS.paintInlineImageXObject:
      case OPS.paintImageMaskXObject:
        out.push({ t: 'image', op: fnArray[i], arg: a[0], m: g.m, clip: g.clip, alpha: g.fa });
        break;
      // Переносить это не умеем, но человек должен узнать, что рисунок пропал.
      case OPS.shadingFill:
      case OPS.paintImageMaskXObjectGroup:
      case OPS.paintInlineImageXObjectGroup:
      case OPS.paintImageXObjectRepeat:
      case OPS.paintImageMaskXObjectRepeat:
      case OPS.paintSolidColorImageMask:
        out.push({ t: 'skip' });
        break;
      default:
    }
  }
  return out;
}
