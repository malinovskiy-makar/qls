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
//   ans     ответ, который вписали на доске (виден всем)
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
    text: texToText(p.text).slice(0, 1200),
  }));
  return {
    kind: 'problem',
    pid: Number(data.id),
    title: String(data.title || `Задача #${data.id}`).slice(0, 160),
    diff: Math.max(0, Math.min(5, Number(data.difficulty) || 0)),
    text: texToText(data.statement).slice(0, 4000),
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
export function layoutProblem(it, measure) {
  const fs = it.fs || CARD_FS;
  const pad = fs * 1.1;
  const width = it.w - pad * 2;
  const lh = fs * 1.4;
  const ops = [];
  let y = pad;
  const font = (k, weight = 400) => `${weight} ${Math.round(fs * k * 100) / 100}px ${FONT_FAMILY}`;
  const meta = `Задача №${it.pid}${it.diff ? `  ·  ${'★'.repeat(it.diff)}${'☆'.repeat(5 - it.diff)}` : ''}${it.test ? '  ·  тест' : ''}`;
  ops.push({ t: 'text', text: meta, x: pad, y, font: font(0.8), color: '#6b7280' });
  y += fs * 0.8 * 1.5;
  for (const line of wrapText(it.title, font(1.1, 600), width, measure)) {
    ops.push({ t: 'text', text: line, x: pad, y, font: font(1.1, 600), color: '#111827' });
    y += fs * 1.1 * 1.35;
  }
  y += fs * 0.4;
  for (const line of wrapText(it.text, font(1), width, measure)) {
    if (line) ops.push({ t: 'text', text: line, x: pad, y, font: font(1), color: '#1f2937' });
    y += line ? lh : lh * 0.5;
  }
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
    ops.push({ t: 'text', text: label, x: pad, y, font: font(1, 600), color: '#111827' });
    const lines = wrapText(p.text, font(1), width - lw, measure);
    for (const line of lines) {
      if (line) ops.push({ t: 'text', text: line, x: pad + lw, y, font: font(1), color: '#1f2937' });
      y += line ? lh : lh * 0.5;
    }
    y += fs * 0.25;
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

// Оценка ширины без canvas — для тестов и запасного пути.
export const roughMeasure = (text, font) => {
  const px = parseFloat(/([\d.]+)px/.exec(font)?.[1] || '15');
  return String(text).length * px * 0.55;
};
