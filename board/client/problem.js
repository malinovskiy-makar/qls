// Задача из каталога на листе доски: перевод текста в читаемый вид и вёрстка
// карточки. Без DOM: ширину строки даёт функция measure (canvas в браузере,
// грубая оценка в тестах node).
//
// Элемент kind 'problem' в Y.Map 'strokes':
//   pid     номер задачи в каталоге
//   x, y, w, h   рамка на листе (h считается при вставке)
//   fs      кегль основного текста (масштаб карточки меняет его вместе с w)
//   title, diff, text   заголовок, сложность 0–5, условие простым текстом
//   parts   [{label, text}] — пункты (у теста — варианты ответа)
//   test    тест или открытый ответ
//   figs    [{src, w, h}] — рисунки задачи (только /catalog/figure/<n>.svg)
//   tex     1 — в text, title и parts лежат формулы $…$, их набирает math.js;
//           нет (карточки до 28.12.2026) — там уже готовый простой текст
//   ans     ответ, который вписали на доске (старые карточки; поля ввода больше нет)
//   res     {ok, who} — итог проверки теста (виден всем)
//
// Почему простой текст, а не HTML с формулами: карточку рисует тот же canvas,
// что и всё остальное. Тогда поверх неё пишут пером, она уходит в PDF и
// двигается лассо вместе с решением — без второй, DOM-ной копии доски.

const GREEK = {
  alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε', theta: 'θ',
  lambda: 'λ', mu: 'μ', pi: 'π', rho: 'ρ', sigma: 'σ', tau: 'τ', phi: 'φ', varphi: 'φ',
  omega: 'ω', eta: 'η', xi: 'ξ', Delta: 'Δ', Pi: 'Π', Sigma: 'Σ', Omega: 'Ω', Phi: 'Φ', Gamma: 'Γ',
};
const SYMBOL = {
  cdot: '·', times: '×', div: '÷', pm: '±', mp: '∓', le: '≤', leq: '≤', leqslant: '≤', ge: '≥',
  geq: '≥', geqslant: '≥', ne: '≠', neq: '≠', approx: '≈', sim: '~', equiv: '≡', to: '→',
  rightarrow: '→', Rightarrow: '⇒', leftarrow: '←', Leftarrow: '⇐', Leftrightarrow: '⇔',
  infty: '∞', partial: '∂', in: '∈', notin: '∉', cup: '∪', cap: '∩', sum: 'Σ', prod: 'Π',
  int: '∫', ldots: '…', dots: '…', cdots: '⋯', circ: '°', degree: '°', percent: '%',
  max: 'max', min: 'min', ln: 'ln', log: 'log', lim: 'lim', exp: 'exp', sqrt: '√',
  quad: '  ', qquad: '   ', forall: '∀', exists: '∃', cdotp: '·', prime: '′', angle: '∠',
  uparrow: '↑', downarrow: '↓', mid: '|', vert: '|', lt: '<', gt: '>',
};
const SUP = { 0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹', '+': '⁺', '-': '⁻', '−': '⁻', '(': '⁽', ')': '⁾', n: 'ⁿ', '*': '*', i: 'ⁱ' };
const SUB = { 0: '₀', 1: '₁', 2: '₂', 3: '₃', 4: '₄', 5: '₅', 6: '₆', 7: '₇', 8: '₈', 9: '₉', '+': '₊', '-': '₋', '(': '₍', ')': '₎', a: 'ₐ', e: 'ₑ', o: 'ₒ', x: 'ₓ', h: 'ₕ', k: 'ₖ', l: 'ₗ', m: 'ₘ', n: 'ₙ', p: 'ₚ', s: 'ₛ', t: 'ₜ', i: 'ᵢ', j: 'ⱼ', r: 'ᵣ', u: 'ᵤ', v: 'ᵥ' };

// Содержимое {…} с учётом вложенных скобок, начиная с позиции открывающей.
function group(s, i) {
  if (s[i] !== '{') {
    // Без скобок аргумент — один знак (или команда \alpha).
    if (s[i] === '\\') {
      const m = /^\\[A-Za-z]+/.exec(s.slice(i));
      if (m) return { body: m[0], end: i + m[0].length };
    }
    return { body: s[i] || '', end: i + 1 };
  }
  let depth = 0;
  for (let j = i; j < s.length; j++) {
    if (s[j] === '{') depth++;
    else if (s[j] === '}' && --depth === 0) return { body: s.slice(i + 1, j), end: j + 1 };
  }
  return { body: s.slice(i + 1), end: s.length };
}

const simple = (t) => /^[\w.,′'*]+$|^[^\s+\-−=/<>·×]+$/.test(t);
const wrap = (t) => (simple(t) ? t : `(${t})`);

function script(body, map, mark) {
  const chars = [...body];
  if (chars.length && chars.every((c) => map[c])) return chars.map((c) => map[c]).join('');
  return `${mark}${wrap(body)}`;
}

// Формула LaTeX → строка Юникода. Точности набора не будет, но «Q_d = 100 − 2P»,
// «MC = Q²» и «(a+b)/2» читаются, а сырые \frac и \cdot — нет.
export function texMath(src) {
  let s = String(src);
  let out = '';
  let i = 0;
  while (i < s.length) {
    const c = s[i];
    if (c === '\\') {
      const m = /^\\([A-Za-z]+|.)/.exec(s.slice(i));
      const name = m[1];
      i += m[0].length;
      if (name === 'frac' || name === 'dfrac' || name === 'tfrac') {
        while (s[i] === ' ') i++;
        const a = group(s, i);
        let j = a.end;
        while (s[j] === ' ') j++;
        const b = group(s, j);
        i = b.end;
        out += `${wrap(texMath(a.body).trim())}/${wrap(texMath(b.body).trim())}`;
      } else if (name === 'sqrt') {
        let j = i;
        if (s[j] === '[') j = s.indexOf(']', j) + 1 || s.length;
        const a = group(s, j);
        i = a.end;
        out += `√${wrap(texMath(a.body).trim())}`;
      } else if (['text', 'mathrm', 'textbf', 'mathbf', 'textit', 'mathit', 'operatorname', 'mbox', 'boldsymbol', 'mathbb', 'mathcal', 'overline', 'underline', 'hat', 'bar', 'tilde', 'vec', 'widehat'].includes(name)) {
        const a = group(s, i);
        i = a.end;
        out += name.startsWith('text') || name === 'mbox' || name === 'operatorname' ? a.body : texMath(a.body);
      } else if (['left', 'right', 'big', 'Big', 'bigg', 'Bigg', 'displaystyle', 'limits', 'nolimits', 'scriptstyle'].includes(name)) {
        // Размер скобок нам не нужен; сама скобка идёт следующим знаком.
        if (s[i] === '.') i++;
      } else if (name === ',' || name === ';' || name === ':' || name === ' ' || name === '!') {
        out += name === '!' ? '' : ' ';
      } else if (name === '\\') {
        out += '\n';
      } else if ('%$&#_{}'.includes(name)) {
        out += name;
      } else if (GREEK[name]) {
        out += GREEK[name];
      } else if (SYMBOL[name]) {
        out += SYMBOL[name];
      } else if (name === 'begin' || name === 'end') {
        i = group(s, i).end; // окружение (cases, array) — только разметка
        if (s[i] === '{') i = group(s, i).end;
      } else {
        out += name;
      }
    } else if (c === '^' || c === '_') {
      const a = group(s, i + 1);
      i = a.end;
      out += script(texMath(a.body).trim(), c === '^' ? SUP : SUB, c);
    } else if (c === '{' || c === '}') {
      i++;
    } else if (c === '&') {
      out += ' ';
      i++;
    } else if (c === '-') {
      out += '−';
      i++;
    } else if (c === '~') {
      out += ' ';
      i++;
    } else {
      out += c;
      i++;
    }
  }
  return out;
}

// Текст задачи (markdown с формулами в $…$, \(…\), \[…\], $$…$$) → простой текст.
export function texToText(src) {
  let s = String(src || '').replace(/\r\n?/g, '\n');
  s = s.replace(/\[\[FIGURE:[^\]]*\]\]/g, '');
  s = s.replace(/!\[[^\]]*\]\([^)]*\)/g, ''); // картинки markdown — рисуются отдельно
  s = s.replace(/\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]/g, (_, a, b) => `\n${texMath(a ?? b).trim()}\n`);
  s = s.replace(/\\\(([\s\S]+?)\\\)|\$([^$\n]+?)\$/g, (_, a, b) => texMath(a ?? b).trim());
  s = s.replace(/\\%/g, '%').replace(/\\\$/g, '$');
  s = s.replace(/^#{1,6}\s+/gm, '');
  s = s.replace(/\*\*([^*]+)\*\*|__([^_]+)__/g, (_, a, b) => a ?? b);
  s = s.replace(/<\/?[a-z][^>]*>/gi, '');
  s = s.replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
  s = s.replace(/[ \t]+/g, ' ').replace(/ *\n */g, '\n').replace(/\n{3,}/g, '\n\n');
  return s.trim();
}

// Где кончается формула: «\\\\» и «\\$» внутри неё — не граница (как в
// problems/rendering.py, _find_close).
function mathEnd(s, from, close) {
  for (let i = from; i < s.length; i++) {
    if (s[i] === '\\' && (s[i + 1] === '\\' || s[i + 1] === '$')) i++;
    else if (s.startsWith(close, i)) return i;
  }
  return -1;
}
const PAIRS = [['$$', '$$', true], ['\\[', '\\]', true], ['\\(', '\\)', false], ['$', '$', false]];

// Строка → куски [{ t: 'text', s } | { t: 'math', s, disp }]. «\\$» — знак доллара.
export function splitMath(src) {
  const s = String(src || '');
  const out = [];
  let buf = '';
  const flush = () => {
    if (buf) out.push({ t: 'text', s: buf });
    buf = '';
  };
  let i = 0;
  while (i < s.length) {
    if (s.startsWith('\\$', i)) {
      buf += '$';
      i += 2;
      continue;
    }
    const pair = PAIRS.find(([open]) => s.startsWith(open, i));
    const end = pair ? mathEnd(s, i + pair[0].length, pair[1]) : -1;
    if (end > i + (pair?.[0].length || 0)) {
      flush();
      out.push({ t: 'math', s: s.slice(i + pair[0].length, end).trim(), disp: pair[2] });
      i = end + pair[1].length;
    } else {
      buf += s[i];
      i++;
    }
  }
  flush();
  return out;
}

// Обрезанный текст («начало условия», недописанный ответ): формулу, у которой нет
// конца, убираем целиком, чтобы не показывать сырой LaTeX.
export function cutOpenMath(src) {
  const s = String(src || '');
  for (let i = 0; i < s.length; i++) {
    if (s.startsWith('\\$', i)) {
      i++;
      continue;
    }
    const pair = PAIRS.find(([open]) => s.startsWith(open, i));
    if (!pair) continue;
    const end = mathEnd(s, i + pair[0].length, pair[1]);
    if (end < 0) return `${s.slice(0, i).trimEnd()}…`;
    i = end + pair[1].length - 1;
  }
  return s;
}

// Текст задачи или ответ помощника → наш вид: формулы $…$ и $$…$$ (выносная — на
// своей строке), **жирный**, «• » у пунктов списка, остальная разметка снята.
export function texSource(src) {
  const raw = String(src || '').replace(/\r\n?/g, '\n').replace(/\[\[FIGURE:[^\]]*\]\]/g, '').replace(/!\[[^\]]*\]\([^)]*\)/g, '');
  const s = splitMath(raw).map((seg) => {
    if (seg.t === 'math') {
      const tex = seg.s.replace(/\s*\n\s*/g, ' ');
      return seg.disp ? `\n$$${tex}$$\n` : `$${tex}$`;
    }
    return seg.s
      .replace(/^#{1,6}\s+(.*)$/gm, '**$1**')
      .replace(/__([^_\n]+)__/g, '**$1**')
      .replace(/^[ \t]*[-*+][ \t]+/gm, '• ')
      .replace(/<\/?[a-z][^>]*>/gi, '')
      .replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
      .replace(/`([^`\n]+)`/g, '$1')
      .replace(/\$/g, '\\$$');
  }).join('');
  // Знак препинания после выносной формулы — в неё же, а не отдельной строкой.
  return s.replace(/\$\$\n\s*([.,;:])/g, (_, c) => `${c}$$\n`).replace(/\n+(?=\$\$)/g, '\n').replace(/(\$\$)\n+/g, '$$$$\n').replace(/[ \t]+/g, ' ').replace(/ *\n */g, '\n').replace(/\n{3,}/g, '\n\n').trim();
}

// Строка нашего вида → куски с жирным: { t: 'text', s, b } и { t: 'math', s, disp }.
export function richSegments(line) {
  const out = [];
  let bold = false;
  for (const seg of splitMath(line)) {
    if (seg.t === 'math') {
      out.push(seg);
      continue;
    }
    seg.s.split('**').forEach((s, i) => {
      if (i) bold = !bold;
      if (s) out.push({ t: 'text', s, b: bold });
    });
  }
  return out;
}

// Таблица Markdown: строка с «|», под ней черта «|---|---|». Возвращает
// { rows, next } или null. Палочка внутри формулы ($|E|$) столбцы не делит.
const TABLE_RULE = /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$/;
export function tableAt(lines, from) {
  const head = String(lines[from] || '').trim();
  const rule = String(lines[from + 1] || '').trim();
  if (!head.includes('|') || !rule.includes('|') || !TABLE_RULE.test(rule)) return null;
  const rows = [cells(head)];
  let next = from + 2;
  while (next < lines.length && lines[next].trim().startsWith('|')) rows.push(cells(lines[next++].trim()));
  const n = Math.max(...rows.map((r) => r.length));
  if (n > 12) return null;
  for (const r of rows) while (r.length < n) r.push('');
  return { rows, next };
}

function cells(line) {
  const s = line.replace(/^\|/, '').replace(/([^\\]|^)\|$/, '$1');
  const out = [''];
  for (let i = 0; i < s.length; i++) {
    if (s[i] === '\\' && s[i + 1] === '|') {
      out[out.length - 1] += '|';
      i++;
      continue;
    }
    const pair = s.startsWith('\\$', i) ? null : PAIRS.find(([open]) => s.startsWith(open, i));
    const end = pair ? mathEnd(s, i + pair[0].length, pair[1]) : -1;
    if (end > 0) {
      out[out.length - 1] += s.slice(i, end + pair[1].length);
      i = end + pair[1].length - 1;
    } else if (s.startsWith('\\$', i)) {
      out[out.length - 1] += '\\$';
      i++;
    } else if (s[i] === '|') out.push('');
    else out[out.length - 1] += s[i];
  }
  return out.map((c) => c.trim());
}

// Столбцы по содержимому; не влезают — узкие остаются, широкие делят остаток.
function columnWidths(natural, room) {
  const w = natural.slice();
  let left = room;
  let open = w.map((_, i) => i).sort((a, b) => natural[a] - natural[b]);
  while (open.length) {
    const i = open[0];
    w[i] = Math.min(natural[i], left / open.length);
    left -= w[i];
    open = open.slice(1);
  }
  return w;
}

// Разложить текст с формулами по строкам ширины width. Возвращает
// { ops, h, w }: ops — { t: 'run', text, font, color, x, y } и { t: 'math', piece, fs,
// color, x, y }, где y — базовая линия от верха блока, и { t: 'rule', x, y, w, h } —
// линейки таблицы.
//   font(жирный) — строка шрифта; measure(text, font); math(tex, disp) — куски
//   формулы (math.js, mathPieces) или null, тогда формула идёт простым текстом.
export function flowRich(src, { fs, width, font, color, measure, math = () => null, bold = false, line: lead = 1.42 }) {
  const ops = [];
  let y = 0;
  let wide = 0;
  const flushRow = (row) => {
    wide = Math.max(wide, ...row.map((a) => a.x + a.w));
    let asc = fs * 0.95;
    let desc = fs * 0.28;
    for (const a of row) {
      asc = Math.max(asc, a.asc || 0);
      desc = Math.max(desc, a.desc || 0);
    }
    const h = Math.max(fs * lead, asc + desc + fs * 0.2);
    const base = y + asc + (h - asc - desc) / 2;
    for (const a of row) {
      if (a.piece) ops.push({ t: 'math', piece: a.piece, fs: a.fs, color, x: a.x, y: base });
      else ops.push({ t: 'run', text: a.s, font: a.font, color, x: a.x, y: base });
    }
    y += h;
  };
  const table = (rows) => {
    const gapX = fs * 0.6;
    const gapY = fs * 0.22;
    const flow = (text, w, head) => flowRich(text, { fs, width: w, font, color, measure, math, bold: bold || head, line: lead });
    const natural = rows[0].map((_, c) => Math.max(fs, ...rows.map((r, n) => flow(r[c], 1e6, !n).w)));
    const cols = columnWidths(natural, width - gapX * 2 * natural.length);
    const all = cols.reduce((sum, w) => sum + w + gapX * 2, 0);
    wide = Math.max(wide, all);
    y += fs * 0.3;
    rows.forEach((r, n) => {
      const done = r.map((text, c) => flow(text, cols[c] + 0.5, !n));
      let x = gapX;
      done.forEach((d, c) => {
        for (const op of d.ops) ops.push({ ...op, x: op.x + x, y: op.y + y + gapY });
        x += cols[c] + gapX * 2;
      });
      y += Math.max(fs * lead, ...done.map((d) => d.h)) + gapY * 2;
      if (n < rows.length - 1) ops.push({ t: 'rule', color: n ? '#d5dae1' : '#6b7280', x: 0, y, w: all, h: fs / 15 });
    });
    y += fs * 0.3;
  };
  const paras = String(src || '').split('\n');
  for (let at = 0; at < paras.length; at++) {
    const para = paras[at];
    if (!para.trim()) {
      y += fs * 0.6;
      continue;
    }
    const grid = tableAt(paras, at);
    if (grid) {
      table(grid.rows);
      at = grid.next - 1;
      continue;
    }
    // Пункт списка: перенесённые строки — под текстом, а не под точкой.
    const mark = /^(•|\d{1,2}[.)]) /.exec(para)?.[0] || '';
    const left = mark ? measure(mark, font(bold)) : 0;
    const atoms = []; // { s | piece, w, gap: пробел перед, cut: здесь можно перенести }
    let gap = false;
    for (const seg of richSegments(para)) {
      let pieces = seg.t === 'math' ? math(seg.s, seg.disp) : null;
      if (pieces) {
        pieces.forEach((p, i) => atoms.push({
          piece: p, fs, w: p.w * fs, asc: p.asc * fs, desc: p.desc * fs, gap: gap && i === 0, cut: i > 0 || gap, disp: seg.disp,
        }));
        gap = false;
        continue;
      }
      const text = seg.t === 'math' ? texMath(seg.s) : seg.s;
      const f = font(bold || !!seg.b);
      for (const part of text.split(/(\s+)/)) {
        if (!part) continue;
        if (/^\s+$/.test(part)) gap = true;
        else {
          atoms.push({ s: part, font: f, w: measure(part, f), gap, cut: gap });
          gap = false;
        }
      }
    }
    const space = measure(' ', font(bold));
    let row = [];
    let x = 0;
    let i = 0;
    while (i < atoms.length) {
      // Слово вместе с тем, что к нему приклеено: «$P^*$,» не разрываем.
      let j = i + 1;
      while (j < atoms.length && !atoms[j].cut) j++;
      const unit = atoms.slice(i, j);
      const w = unit.reduce((sum, a) => sum + a.w, 0);
      const lead0 = row.length && unit[0].gap ? space : 0;
      if (row.length && x + lead0 + w > width + 0.01) {
        flushRow(row);
        row = [];
        x = left;
        continue;
      }
      x += lead0;
      if (x + w > width + 0.01) shrink(unit, width - x, measure, atoms, i, j);
      if (unit[0].disp && !row.length) x = Math.max(x, fs * 1.2 + unit[0].w <= width ? fs * 1.2 : 0);
      const now = atoms[i] === unit[0] ? unit : [atoms[i]];
      for (const a of now) {
        a.x = x;
        x += a.w;
        row.push(a);
      }
      i += now.length;
    }
    if (row.length) flushRow(row);
  }
  return { ops, h: y, w: wide };
}

// Кусок шире строки: формулу уменьшаем, длинное слово режем по знакам.
function shrink(unit, room, measure, atoms, i, j) {
  const word = unit.length === 1 && unit[0].s ? unit[0] : null;
  if (!word) {
    const w = unit.reduce((sum, a) => sum + a.w, 0);
    const k = Math.max(0.2, room / w);
    for (const a of unit) {
      if (!a.piece) continue;
      a.fs *= k;
      a.w *= k;
      a.asc *= k;
      a.desc *= k;
    }
    return;
  }
  const parts = [];
  let chunk = '';
  for (const ch of word.s) {
    if (chunk && measure(chunk + ch, word.font) > room) {
      parts.push(chunk);
      chunk = '';
    }
    chunk += ch;
  }
  if (chunk) parts.push(chunk);
  atoms.splice(i, j - i, ...parts.map((s, n) => ({ s, font: word.font, w: measure(s, word.font), gap: n === 0 && word.gap, cut: true })));
}

// Рисунки задачи из готового HTML условия: только свои адреса каталога.
export const FIGURE_SRC = /^\/catalog\/figure\/\d+\.svg$/;
export function figureUrls(html, limit = 4) {
  const out = [];
  for (const m of String(html || '').matchAll(/\/catalog\/figure\/(\d+)\.svg/g)) {
    const src = `/catalog/figure/${m[1]}.svg`;
    if (!out.includes(src)) out.push(src);
    if (out.length >= limit) break;
  }
  return out;
}

export const CARD_W = 470;
export const CARD_FS = 15;
const LABEL_RE = /^\s*([a-zа-яё0-9]{1,3})[).]?\s*$/i;

// Ответ API каталога → поля элемента (без id, page, x, y, h).
export function problemFromApi(data) {
  const parts = (data.parts || []).slice(0, 12).map((p) => ({
    label: String(p.label || '').trim().slice(0, 6),
    text: texSource(p.text).slice(0, 1200),
  }));
  return {
    kind: 'problem',
    pid: Number(data.id),
    title: String(data.title || `Задача #${data.id}`).slice(0, 160),
    diff: Math.max(0, Math.min(5, Number(data.difficulty) || 0)),
    text: texSource(data.statement).slice(0, 4000),
    tex: 1,
    parts,
    test: !!data.is_test,
    w: CARD_W,
    fs: CARD_FS,
  };
}

// Метка варианта к общему виду, как `answer_check.normalize_label` на сервере.
export function optionLabels(it) {
  return (it.parts || [])
    .map((p) => (LABEL_RE.exec(p.label) ? p.label.toLowerCase().trim().replace(/[).]+$/, '') : ''))
    .filter(Boolean);
}

// Разбить абзац на строки ширины width.
function wrapText(text, font, width, measure) {
  const lines = [];
  for (const para of String(text).split('\n')) {
    if (!para.trim()) {
      lines.push('');
      continue;
    }
    let line = '';
    for (const word of para.split(' ')) {
      const probe = line ? `${line} ${word}` : word;
      if (measure(probe, font) <= width || !line) {
        // Слово длиннее строки режем по знакам, иначе оно вылезет за карточку.
        if (!line && measure(word, font) > width) {
          let chunk = '';
          for (const ch of word) {
            if (measure(chunk + ch, font) > width && chunk) {
              lines.push(chunk);
              chunk = '';
            }
            chunk += ch;
          }
          line = chunk;
        } else {
          line = probe;
        }
      } else {
        lines.push(line);
        line = word;
      }
    }
    lines.push(line);
  }
  return lines;
}

export const FONT_FAMILY = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';

// Вёрстка карточки: список строк и рисунков с координатами от левого верха
// карточки, плюс её высота. Всё пропорционально fs, поэтому масштаб лассо
// даёт ту же вёрстку крупнее, а не другие переносы.
export function layoutProblem(it, measure, math) {
  const fs = it.fs || CARD_FS;
  const pad = fs * 1.1;
  const width = it.w - pad * 2;
  const lh = fs * 1.4;
  const ops = [];
  let y = pad;
  const font = (k, weight = 400) => `${weight} ${Math.round(fs * k * 100) / 100}px ${FONT_FAMILY}`;
  // Абзац: у новых карточек с набранными формулами, у старых — готовый текст.
  const block = (text, { k = 1, bold = false, color = '#1f2937', x = pad, w = width } = {}) => {
    if (it.tex) {
      const flow = flowRich(text, { fs: fs * k, width: w, font: (b) => font(k, b ? 600 : 400), color, measure, math, bold });
      for (const op of flow.ops) ops.push({ ...op, x: x + op.x, y: y + op.y });
      y += flow.h;
      return;
    }
    const step = bold ? fs * k * 1.35 : lh;
    for (const line of wrapText(text, font(k, bold ? 600 : 400), w, measure)) {
      if (line) ops.push({ t: 'text', text: line, x, y, font: font(k, bold ? 600 : 400), color });
      y += line ? step : step * 0.5;
    }
  };
  const meta = `Задача №${it.pid}${it.diff ? ` ,  ${'★'.repeat(it.diff)}${'☆'.repeat(5 - it.diff)}` : ''}${it.test ? ' ,  тест' : ''}`;
  ops.push({ t: 'text', text: meta, x: pad, y, font: font(0.8), color: '#6b7280' });
  y += fs * 0.8 * 1.5;
  block(it.title, { k: 1.1, bold: true, color: '#111827' });
  y += fs * 0.4;
  block(it.text);
  for (const f of it.figs || []) {
    const k = Math.min(1, width / f.w, (fs * 18) / f.h);
    y += fs * 0.4;
    ops.push({ t: 'fig', src: f.src, x: pad, y, w: f.w * k, h: f.h * k });
    y += f.h * k + fs * 0.4;
  }
  if ((it.parts || []).length) y += fs * 0.3;
  for (const p of it.parts || []) {
    const label = p.label ? `${p.label.replace(/[).]+$/, '')})` : '•';
    const lw = measure(`${label} `, font(1, 600)) + fs * 0.2;
    const top = y;
    const at = ops.length;
    block(p.text, { x: pad + lw, w: width - lw });
    // Метка — на базовой линии первой строки: из-за дроби строка бывает высокой.
    const first = ops[at];
    if (it.tex && first) ops.push({ t: 'run', text: label, x: pad, y: first.y, font: font(1, 600), color: '#111827' });
    else ops.push({ t: 'text', text: label, x: pad, y: top, font: font(1, 600), color: '#111827' });
    y = Math.max(y, top + lh) + fs * 0.25;
  }
  if (it.ans || it.res) {
    y += fs * 0.4;
    ops.push({ t: 'rule', y });
    y += fs * 0.6;
    if (it.ans) {
      for (const line of wrapText(`Ответ на доске: ${it.ans}`, font(1, 600), width, measure)) {
        ops.push({ t: 'text', text: line, x: pad, y, font: font(1, 600), color: '#1d4ed8' });
        y += lh;
      }
    }
    if (it.res) {
      const who = it.res.who ? ` — ${it.res.who}` : '';
      const text = it.res.ok ? `✓ Верно${who}` : `✗ Пока не то${who}`;
      ops.push({ t: 'text', text, x: pad, y, font: font(1, 600), color: it.res.ok ? '#15803d' : '#b91c1c' });
      y += lh;
    }
  }
  return { ops, h: Math.ceil(y + pad * 0.6) };
}

// Ответ помощника на листе: kind 'ai' — x, y, w, h, fs, head (что спросили),
// text (наш вид, с формулами), note — попадает в итог урока.
export function layoutAi(it, measure, math) {
  const fs = it.fs || CARD_FS;
  const pad = fs * 1.1;
  const font = (k, weight = 400) => `${weight} ${Math.round(fs * k * 100) / 100}px ${FONT_FAMILY}`;
  const ops = [{ t: 'text', text: `Помощник ИИ. ${it.head || 'Ответ'}`, x: pad, y: pad * 0.9, font: font(0.8, 600), color: '#0067A5' }];
  const top = pad * 0.9 + fs * 1.35;
  const flow = flowRich(it.text, { fs, width: it.w - pad * 2, font: (b) => font(1, b ? 600 : 400), color: '#14141F', measure, math });
  for (const op of flow.ops) ops.push({ ...op, x: pad + op.x, y: top + op.y });
  return { ops, h: Math.ceil(top + flow.h + pad * 0.8) };
}

// Оценка ширины без canvas — для тестов и запасного пути.
export const roughMeasure = (text, font) => {
  const px = parseFloat(/([\d.]+)px/.exec(font)?.[1] || '15');
  return String(text).length * px * 0.55;
};
