// Живой график на листе: шаблоны экономических графиков с ползунками.
// Без DOM — считается и проверяется в node.
//
// Элемент kind 'graph' в Y.Map 'strokes':
//   x, y, w, h   рамка на листе
//   tpl     шаблон: 'sd' (спрос и предложение), 'mono' (монополия), 'ppf' (КПВ)
//   p       значения параметров {a: 100, …}
// Двигают ползунок — меняется p, и график перерисовывается у всех. Поверх
// него пишут пером: стрелки сдвигов, площади, подписи.

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const round = (v) => Math.round(v * 100) / 100;
const fmt = (v) => String(round(v)).replace('.', ',');

export const TEMPLATES = {
  sd: {
    title: 'Спрос и предложение',
    params: [
      { k: 'a', label: 'Спрос: цена при Q = 0', min: 20, max: 200, step: 1, def: 100 },
      { k: 'b', label: 'Спрос: наклон', min: 0.2, max: 4, step: 0.1, def: 1 },
      { k: 'c', label: 'Предложение: цена при Q = 0', min: 0, max: 100, step: 1, def: 10 },
      { k: 'd', label: 'Предложение: наклон', min: 0.2, max: 4, step: 0.1, def: 1 },
      { k: 't', label: 'Налог на единицу', min: 0, max: 60, step: 1, def: 0 },
    ],
  },
  mono: {
    title: 'Монополия: D, MR, MC',
    params: [
      { k: 'a', label: 'Спрос: цена при Q = 0', min: 20, max: 200, step: 1, def: 100 },
      { k: 'b', label: 'Спрос: наклон', min: 0.2, max: 4, step: 0.1, def: 1 },
      { k: 'c', label: 'MC при Q = 0', min: 0, max: 100, step: 1, def: 20 },
      { k: 'd', label: 'Наклон MC', min: 0, max: 4, step: 0.1, def: 0 },
    ],
  },
  ppf: {
    title: 'КПВ двух товаров',
    params: [
      { k: 'A', label: 'Максимум товара X', min: 10, max: 200, step: 1, def: 100 },
      { k: 'B', label: 'Максимум товара Y', min: 10, max: 200, step: 1, def: 80 },
      { k: 'k', label: 'Выпуклость (1 — прямая)', min: 1, max: 4, step: 0.1, def: 2 },
      { k: 'x', label: 'Точка на КПВ: X', min: 0, max: 200, step: 1, def: 60 },
    ],
  },
};

export function defaults(tpl) {
  const out = {};
  for (const p of TEMPLATES[tpl].params) out[p.k] = p.def;
  return out;
}

// Значения из документа не доверяем: прижимаем к пределам шаблона.
export function paramsOf(it) {
  const t = TEMPLATES[it.tpl] || TEMPLATES.sd;
  const out = {};
  for (const p of t.params) {
    const v = Number(it.p?.[p.k]);
    out[p.k] = clamp(Number.isFinite(v) ? v : p.def, p.min, p.max);
  }
  return out;
}

const line = (f, x0, x1, n = 64) => {
  const pts = [];
  for (let i = 0; i < n; i++) {
    const x = x0 + ((x1 - x0) * i) / (n - 1);
    pts.push([x, f(x)]);
  }
  return pts;
};

// Что рисовать в единицах графика: линии, точки с пунктиром к осям, оси.
export function computeGraph(it) {
  const p = paramsOf(it);
  const tpl = TEMPLATES[it.tpl] ? it.tpl : 'sd';
  const blue = '#2563eb';
  const orange = '#ea580c';
  const green = '#16a34a';
  if (tpl === 'sd') {
    const qmax = p.a / p.b;
    const D = (q) => p.a - p.b * q;
    const S = (q) => p.c + p.d * q;
    const lines = [
      { pts: line(D, 0, qmax), color: blue, label: 'D' },
      { pts: line(S, 0, qmax), color: orange, label: 'S' },
    ];
    const points = [];
    const q = (p.a - p.c) / (p.b + p.d);
    if (q > 0) points.push({ x: q, y: D(q), label: `Q* = ${fmt(q)}, P* = ${fmt(D(q))}` });
    if (p.t > 0) {
      lines.push({ pts: line((x) => S(x) + p.t, 0, qmax), color: orange, dash: true, label: 'S + t' });
      const qt = (p.a - p.c - p.t) / (p.b + p.d);
      if (qt > 0) points.push({ x: qt, y: D(qt), label: `Qₜ = ${fmt(qt)}, Pпок = ${fmt(D(qt))}` });
    }
    return { xmax: qmax * 1.05, ymax: Math.max(p.a, S(qmax)) * 1.05, xlab: 'Q', ylab: 'P', lines, points };
  }
  if (tpl === 'mono') {
    const qmax = p.a / p.b;
    const D = (q) => p.a - p.b * q;
    const MC = (q) => p.c + p.d * q;
    const lines = [
      { pts: line(D, 0, qmax), color: blue, label: 'D' },
      { pts: line((q) => p.a - 2 * p.b * q, 0, qmax / 2), color: blue, dash: true, label: 'MR' },
      { pts: line(MC, 0, qmax), color: orange, label: 'MC' },
    ];
    const points = [];
    const qm = (p.a - p.c) / (2 * p.b + p.d);
    if (qm > 0) points.push({ x: qm, y: D(qm), label: `Qм = ${fmt(qm)}, Pм = ${fmt(D(qm))}` });
    const qc = (p.a - p.c) / (p.b + p.d);
    if (qc > 0) points.push({ x: qc, y: D(qc), label: `конкуренция: Q = ${fmt(qc)}`, color: green });
    return { xmax: qmax * 1.05, ymax: Math.max(p.a, MC(qmax)) * 1.05, xlab: 'Q', ylab: 'P', lines, points };
  }
  // КПВ: (x/A)^k + (y/B)^k = 1.
  const Y = (x) => p.B * Math.pow(Math.max(0, 1 - Math.pow(clamp(x / p.A, 0, 1), p.k)), 1 / p.k);
  const xs = Math.min(p.x, p.A);
  return {
    xmax: p.A * 1.1,
    ymax: p.B * 1.1,
    xlab: 'X',
    ylab: 'Y',
    lines: [{ pts: line(Y, 0, p.A, 64), color: blue, label: 'КПВ' }],
    points: [{ x: xs, y: Y(xs), label: `X = ${fmt(xs)}, Y = ${fmt(Y(xs))}` }],
  };
}

// Рисует график в рамке элемента. Кегль от ширины: масштаб лассо его тянет.
export function paintGraphOn(ctx, it) {
  const g = computeGraph(it);
  const fs = it.w / 30;
  const L = it.x + fs * 2.6;
  // Подписи точек — строками под осью Q: внутри графика они спорят с линиями.
  const B = it.y + it.h - fs * 2 - g.points.length * fs * 1.15;
  const R = it.x + it.w - fs * 1.2;
  const T = it.y + fs * 1.6;
  const X = (v) => L + ((R - L) * clamp(v, 0, g.xmax)) / g.xmax;
  const Yp = (v) => B - ((B - T) * clamp(v, 0, g.ymax)) / g.ymax;
  ctx.save();
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(it.x, it.y, it.w, it.h);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.strokeStyle = '#111827';
  ctx.lineWidth = fs * 0.12;
  ctx.beginPath();
  ctx.moveTo(L, T - fs);
  ctx.lineTo(L, B);
  ctx.lineTo(R + fs * 0.6, B);
  ctx.stroke();
  const head = fs * 0.5;
  ctx.beginPath();
  ctx.moveTo(L - head * 0.6, T - fs + head);
  ctx.lineTo(L, T - fs);
  ctx.lineTo(L + head * 0.6, T - fs + head);
  ctx.moveTo(R + fs * 0.6 - head, B - head * 0.6);
  ctx.lineTo(R + fs * 0.6, B);
  ctx.lineTo(R + fs * 0.6 - head, B + head * 0.6);
  ctx.stroke();
  ctx.fillStyle = '#111827';
  ctx.font = `${fs}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
  ctx.textBaseline = 'middle';
  ctx.fillText(g.ylab, L - fs * 1.5, T - fs);
  ctx.fillText(g.xlab, R - fs * 0.2, B + fs * 1);
  ctx.fillText('0', L - fs * 1, B + fs * 0.7);
  for (const ln of g.lines) {
    ctx.strokeStyle = ln.color;
    ctx.lineWidth = fs * 0.16;
    ctx.setLineDash(ln.dash ? [fs * 0.6, fs * 0.45] : []);
    ctx.beginPath();
    // Линию обрезаем по рамке: кусок выше графика не рисуем.
    let started = false;
    for (const [x, y] of ln.pts) {
      if (y < 0 || y > g.ymax) {
        started = false;
        continue;
      }
      if (started) ctx.lineTo(X(x), Yp(y));
      else ctx.moveTo(X(x), Yp(y));
      started = true;
    }
    ctx.stroke();
    const last = ln.pts.filter(([, y]) => y >= 0 && y <= g.ymax).pop();
    if (last) {
      ctx.setLineDash([]);
      ctx.fillStyle = ln.color;
      ctx.fillText(ln.label, Math.min(X(last[0]) + fs * 0.3, R - fs), Yp(last[1]) - fs * 0.6);
    }
  }
  ctx.setLineDash([fs * 0.25, fs * 0.25]);
  ctx.lineWidth = fs * 0.07;
  g.points.forEach((pt, i) => {
    const px = X(pt.x);
    const py = Yp(pt.y);
    ctx.strokeStyle = '#6b7280';
    ctx.beginPath();
    ctx.moveTo(px, B);
    ctx.lineTo(px, py);
    ctx.lineTo(L, py);
    ctx.stroke();
    ctx.fillStyle = pt.color || '#111827';
    ctx.beginPath();
    ctx.arc(px, py, fs * 0.28, 0, Math.PI * 2);
    ctx.fill();
    ctx.font = `${fs * 0.85}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
    ctx.fillText(`● ${pt.label}`, L, B + fs * 2 + i * fs * 1.15);
  });
  ctx.restore();
}
