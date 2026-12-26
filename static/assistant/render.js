/* Общий рендерер ответов помощника: окно /assistant/, карточка задачи, главная (22.12.2026).
 *
 * weco.md.render(node, text, {streaming, sources}) рисует Markdown с LaTeX внутри node.
 * Повторный вызов с продолжением того же текста не трогает уже готовые блоки: во время
 * потока показанное не мигает, а недописанная формула, таблица или пометка ждёт конца.
 *
 * Безопасность: текст модели попадает на страницу только узлами и textContent, innerHTML нет;
 * KaTeX с trust: false; ссылки только https и внутренние (с одного «/»); HTML остаётся текстом.
 *
 * Доллар бывает валютой: «$5, а стал $7» формулой не считается (isMath). Экранированный «\$»
 * в тексте превращается в знак доллара, в формуле его рисует KaTeX.
 */
(function () {
  'use strict';
  var weco = window.weco = window.weco || {};

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  // ── Формулы ─────────────────────────────────────────────────────────────
  var PAIRS = [['$$', '$$', true], ['\\[', '\\]', true], ['\\(', '\\)', false], ['$', '$', false]];
  // Конец формулы с учётом «\$» и «\\» — те же правила, что у findClose в _katex_dollars.html.
  function closeAt(s, from, close) {
    for (var i = from; i < s.length; i++) {
      if (s.charAt(i) === '\\' && (s.charAt(i + 1) === '$' || s.charAt(i + 1) === '\\')) { i++; continue; }
      if (s.substr(i, close.length) === close) return i;
    }
    return -1;
  }
  function russianWords(body) {
    var bare = body;
    for (var n = 0; n < 4; n++) bare = bare.replace(/\\[a-zA-Z]+\s*\{[^{}]*\}|[_^]\s*\{[^{}]*\}/g, '');
    return /(^|[\s,;:])[а-яё]{2,}/i.test(bare);
  }
  // Похоже ли содержимое одиночных долларов на формулу, а не на «5, а стал ».
  function isMath(body, after) {
    if (!body.trim() || /\n\s*\n/.test(body) || russianWords(body)) return false;
    var strong = /[\\_^=<>]/.test(body);
    if (/^\s|\s$/.test(body) && !strong) return false;
    return !(/^\d/.test(body) && /^\d/.test(after) && !strong);
  }
  // Формула в позиции i: {end, tex, display}; null — нет; {open: true} — началась, но не закрыта.
  function mathAt(s, i) {
    var c = s.charAt(i);
    if (c !== '$' && c !== '\\') return null;
    for (var k = 0; k < PAIRS.length; k++) {
      var open = PAIRS[k][0], close = PAIRS[k][1];
      if (s.substr(i, open.length) !== open) continue;
      var end = closeAt(s, i + open.length, close);
      if (end < 0) {
        if (open === '$' && (russianWords(s.slice(i + 1)) || /^\d[\d\s.,]*(\s|$)/.test(s.slice(i + 1)) && !/[\\_^=]/.test(s.slice(i + 1)))) return null;
        return {open: true};
      }
      var body = s.slice(i + open.length, end);
      if (open === '$' && !isMath(body, s.slice(end + 1))) return null;
      if (!body.trim()) return null;
      return {end: end + close.length, tex: body.trim(), display: PAIRS[k][2], src: s.slice(i, end + close.length)};
    }
    return null;
  }
  var waiting = [];
  function drawMath(node) {
    var m = node._tex;
    try {
      window.katex.render(m.tex, node, {displayMode: m.display, throwOnError: true, strict: 'ignore', trust: false});
    } catch (e) {
      // Модель ошиблась в записи: показываем код формулы, а не красную ошибку.
      node.textContent = ''; node.appendChild(el('code', '', m.tex));
    }
  }
  function math(parent, m) {
    var node = el('span', m.display ? 'md-math md-math--block' : 'md-math');
    node.setAttribute('data-tex', m.src || m.tex);
    if (m.display) { node.tabIndex = 0; node.setAttribute('role', 'group'); node.setAttribute('aria-label', 'Формула'); }
    node._tex = m;
    parent.appendChild(node);
    if (window.katex) drawMath(node);
    else { node.appendChild(el('code', '', m.tex)); waiting.push(node); }
  }
  // KaTeX грузится отложенно: формулы, нарисованные раньше него, дорисовываются после.
  function late() { if (!window.katex) return; waiting.splice(0).forEach(function (n) { n.textContent = ''; drawMath(n); }); }
  document.addEventListener('DOMContentLoaded', late);
  window.addEventListener('load', late);

  // ── Строка: формулы, жирный, курсив, код, ссылки, сноски ─────────────────
  function word(ch) { return !!ch && /[0-9A-Za-zА-Яа-яЁё]/.test(ch); }
  function safeHref(url) { return /^https:\/\/[^\s]+$/i.test(url) || /^\/(?![\/\\])[^\s]*$/.test(url); }
  // Перепрыгнуть формулу или код целиком: звёздочка внутри них пометкой не является.
  function skip(s, i) {
    if (s.charAt(i) === '`') { var e = s.indexOf('`', i + 1); return e < 0 ? i + 1 : e + 1; }
    var m = mathAt(s, i);
    if (m && m.end) return m.end;
    return s.charAt(i) === '\\' ? i + 2 : i + 1;
  }
  function marker(s, from, mark) {
    for (var i = from; i < s.length; i = skip(s, i)) {
      if (s.substr(i, mark.length) !== mark) continue;
      if (/\s/.test(s.charAt(i - 1))) continue;
      if (mark.length === 1 && s.charAt(i + 1) === mark) { i++; continue; }
      if (mark.charAt(0) === '_' && word(s.charAt(i + mark.length))) continue;
      return i;
    }
    return -1;
  }
  // Голый TeX без долларов: «q_1 = \frac{80 - q_2}{2}». Рисуем, если KaTeX его понимает.
  var BARE = /[^А-Яа-яЁё\n$`]*\\[a-zA-Z]+[^А-Яа-яЁё\n$`]*/;
  function bareTex(s, i) {
    var m = BARE.exec(s.slice(i));
    if (!m || m.index !== 0 || !window.katex) return null;
    var raw = m[0], lead = /^[\s(«"]*/.exec(raw)[0], tail = /[\s.,;:!?»"]*$/.exec(raw)[0];
    var body = raw.slice(lead.length, raw.length - tail.length);
    if (!/\\[a-zA-Z]{2,}/.test(body)) return null;
    try { window.katex.renderToString(body, {throwOnError: true, strict: 'ignore', trust: false}); } catch (e) { return null; }
    return {lead: lead, tex: body, end: i + lead.length + body.length};
  }
  function inline(parent, s, ctx) {
    var buf = '', i = 0;
    function flush() { if (buf) parent.appendChild(document.createTextNode(buf)); buf = ''; }
    function wrap(tag, mark) {
      var end = marker(s, i + mark.length, mark);
      if (end <= i + mark.length) return false;
      flush();
      var node = el(tag); inline(node, s.slice(i + mark.length, end), ctx); parent.appendChild(node);
      i = end + mark.length;
      return true;
    }
    while (i < s.length) {
      var c = s.charAt(i), next = s.charAt(i + 1);
      var m = mathAt(s, i);
      if (m && m.end) { flush(); math(parent, m); i = m.end; continue; }
      if (m && m.open && ctx.tail) break;  // поток: формула ещё пишется
      // Поток: «\$» без цифры и команда TeX, которая ещё пишется, ждут продолжения.
      if (ctx.tail && c === '\\' && (i + 1 >= s.length || (next === '$' && i + 2 >= s.length))) break;
      if (c === '\\' && /[\\`*_{}\[\]()#+\-.!|$&%~<>]/.test(next)) { buf += next; i += 2; continue; }
      if ((i === 0 || !/[\w\\]/.test(s.charAt(i - 1))) && !/[А-Яа-яЁё*]/.test(c)) {
        var bare = bareTex(s, i);
        if (bare) { buf += bare.lead; flush(); math(parent, {tex: bare.tex, display: false}); i = bare.end; continue; }
      }
      if (ctx.tail && c === '\\' && /[a-zA-Z]/.test(next)) break;
      if (c === '`') {
        var ce = s.indexOf('`', i + 1);
        if (ce > i) { flush(); parent.appendChild(el('code', '', s.slice(i + 1, ce))); i = ce + 1; continue; }
        if (ctx.tail) break;
      }
      if (c === '\n') { flush(); parent.appendChild(el('br')); i++; while (s.charAt(i) === ' ') i++; continue; }
      if (c === '<') {
        var br = /^<br\s*\/?>/i.exec(s.slice(i));
        if (br) { flush(); parent.appendChild(el('br')); i += br[0].length; continue; }
      }
      if ((c === '*' || c === '_' || c === '~') && !/\s/.test(next) && next) {
        var run = /^(\*+|_+|~+)/.exec(s.slice(i))[0].length;
        var left = s.charAt(i - 1), inWord = word(left) && word(s.charAt(i + run));
        if (run === 3 && c !== '~' && !inWord) {
          var both = marker(s, i + 3, c + c + c);
          if (both > 0) {
            flush();
            var st = el('strong'), em = el('em'); inline(em, s.slice(i + 3, both), ctx); st.appendChild(em); parent.appendChild(st);
            i = both + 3; continue;
          }
          if (ctx.tail) break;
        }
        if (run >= 2 && c !== '~' && !(c === '_' && inWord)) {
          if (wrap('strong', c + c)) continue;
          if (ctx.tail) break;
          i += 2; continue;  // незакрытые звёздочки ученику не нужны
        }
        if (run === 1 && c !== '~' && !inWord) {
          if (wrap('em', c)) continue;
          if (ctx.tail && s.length - i < 60) break;
        }
        if (run === 2 && c === '~' && wrap('s', '~~')) continue;
      }
      if (c === '[') {
        var link = /^\[([^\]\n]+)\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*)\)/.exec(s.slice(i));
        if (link) {
          flush();
          if (safeHref(link[2])) parent.appendChild(anchor(link[2], link[1], ctx)); else inline(parent, link[1], ctx);
          i += link[0].length; continue;
        }
        if (ctx.tail && /^\[[^\]\n]*(\]\([^)\s]*)?$/.test(s.slice(i))) break;
        var note = /^\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]/.exec(s.slice(i));
        if (note && ctx.sources) {
          buf = buf.replace(/\s+$/, ''); flush();
          note[1].split(',').forEach(function (n) { cite(parent, +n, ctx.sources); });
          i += note[0].length; continue;
        }
      }
      if (c === 'h' && !word(s.charAt(i - 1))) {
        var url = /^https:\/\/[^\s<>«»"')\]]+/.exec(s.slice(i));
        if (url) {
          var u = url[0].replace(/[.,;:!?]+$/, '');
          flush(); parent.appendChild(anchor(u, null, ctx)); i += u.length; continue;
        }
      }
      buf += c; i++;
    }
    flush();
  }
  function anchor(href, label, ctx) {
    var a = el('a'); a.href = href; a.setAttribute('href', href);
    if (label == null) a.textContent = href.replace(/^https:\/\//, '').replace(/\/$/, ''); else inline(a, label, ctx);
    if (href.charAt(0) !== '/') { a.target = '_blank'; a.rel = 'noopener nofollow'; }
    return a;
  }
  function cite(parent, n, sources) {
    var src = sources.filter(function (x, k) { return (x.n || k + 1) === n && /^https?:\/\//.test(x.url || ''); })[0];
    if (!src) return;  // сноски без источника на экране не бывает
    var a = el('a', 'md-ref', String(n));
    a.href = src.url; a.target = '_blank'; a.rel = 'noopener nofollow'; a.title = src.title || src.host || '';
    a.setAttribute('aria-label', 'Источник ' + n + (src.title ? ': ' + src.title : ''));
    parent.appendChild(a);
  }

  // ── Блоки ───────────────────────────────────────────────────────────────
  var ITEM = /^(\s*)([-*+•–]|\d{1,3}[.)])\s+(.*)$/, HEAD = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/, RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
  var DELIM = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
  var ENV = /^\s*\\begin\{(aligned|align\*?|cases|gathered|gather\*?|array|equation\*?|pmatrix|bmatrix|matrix)\}/;
  function indent(line) { return /^\s*/.exec(line.replace(/\t/g, '    '))[0].length; }

  // Разбить текст на блоки верхнего уровня: [{kind, lines}]. Каждый блок рисуется отдельно.
  function split(lines) {
    var out = [], i = 0;
    while (i < lines.length) {
      var l = lines[i], start = i, t = l.trim();
      if (!t) { i++; continue; }
      if (/^(```|~~~)/.test(t)) {
        var fence = t.slice(0, 3);
        i++; while (i < lines.length && lines[i].trim().slice(0, 3) !== fence) i++;
        out.push({kind: 'code', lines: lines.slice(start + 1, i), open: i >= lines.length}); i++; continue;
      }
      var disp = /^(\$\$|\\\[)/.exec(t), env = ENV.exec(l);
      if (disp || env) {
        var stop = env ? '\\end{' + env[1] + '}' : (disp[1] === '$$' ? '$$' : '\\]');
        var from = disp ? l.indexOf(disp[1]) + 2 : 0, body = null, rest = '';
        for (var j = i; j < lines.length; j++) {
          var acc = lines.slice(i, j + 1).join('\n'), e = env ? acc.lastIndexOf(stop) : closeAt(acc, from, stop);
          if (e >= 0) { body = env ? acc.slice(0, e + stop.length) : acc.slice(from, e); rest = acc.slice(e + stop.length); break; }
        }
        if (body !== null && !rest.trim().replace(/^[.,;]$/, '')) { out.push({kind: 'math', tex: body.trim(), src: lines.slice(i, j + 1).join('\n').trim()}); i = j + 1; continue; }
        if (body === null) { out.push({kind: 'math', open: true, lines: lines.slice(i)}); break; }
      }
      if (HEAD.test(l)) { out.push({kind: 'head', lines: [l]}); i++; continue; }
      if (RULE.test(l)) { out.push({kind: 'rule'}); i++; continue; }
      if (l.indexOf('|') >= 0 && i + 1 < lines.length && lines[i + 1].indexOf('-') >= 0 && lines[i + 1].indexOf('|') >= 0 && DELIM.test(lines[i + 1])) {
        i += 2; while (i < lines.length && lines[i].trim() && lines[i].indexOf('|') >= 0) i++;
        out.push({kind: 'table', lines: lines.slice(start, i)}); continue;
      }
      if (/^\s*>/.test(l)) {
        while (i < lines.length && /^\s*>/.test(lines[i])) i++;
        out.push({kind: 'quote', lines: lines.slice(start, i).map(function (x) { return x.replace(/^\s*>\s?/, ''); })}); continue;
      }
      if (ITEM.test(l)) {
        var base = indent(l), ordered = /^\s*\d/.test(l);
        i++;
        while (i < lines.length) {
          var x = lines[i];
          if (!x.trim()) {
            // Пустая строка внутри списка: дальше пункт того же вида или продолжение с отступом.
            var k = i; while (k < lines.length && !lines[k].trim()) k++;
            if (k >= lines.length) { i = k; break; }
            var same = ITEM.exec(lines[k]);
            if (indent(lines[k]) > base + 1 || (same && indent(lines[k]) >= base && /^\d/.test(same[2]) === ordered)) { i = k; continue; }
            break;
          }
          var it = ITEM.exec(x);
          if (it && indent(x) <= base + 1 && /^\d/.test(it[2]) !== ordered && indent(x) <= base) break;
          if (!it && indent(x) <= base && (HEAD.test(x) || /^\s*(>|\||\$\$|\\\[|```)/.test(x))) break;
          i++;
        }
        out.push({kind: 'list', ordered: ordered, base: base, lines: lines.slice(start, i)}); continue;
      }
      while (i < lines.length && lines[i].trim() && (i === start || !(HEAD.test(lines[i]) || ITEM.test(lines[i]) || /^\s*(>|\$\$|\\\[|```|\\begin\{)/.test(lines[i]) ||
             (lines[i].indexOf('|') >= 0 && i + 1 < lines.length && DELIM.test(lines[i + 1]) && lines[i + 1].indexOf('|') >= 0)))) i++;
      out.push({kind: 'text', lines: lines.slice(start, i)});
    }
    return out;
  }
  function cells(row) {
    var s = row.trim(), out = [], cur = '';
    if (s.charAt(0) === '|') s = s.slice(1);
    for (var i = 0; i < s.length;) {
      if (s.charAt(i) === '\\' && s.charAt(i + 1) === '|') { cur += '|'; i += 2; continue; }
      if (s.charAt(i) === '|') { out.push(cur.trim()); cur = ''; i++; continue; }
      var e = skip(s, i); cur += s.slice(i, e); i = e;
    }
    if (cur.trim()) out.push(cur.trim());
    return out;
  }
  function table(parent, lines, ctx) {
    var head = cells(lines[0]), align = cells(lines[1]).map(function (c) {
      return /^:.*:$/.test(c) ? 'center' : /:$/.test(c) ? 'right' : '';
    });
    var box = el('div', 'md-table'), t = el('table'), th = el('thead'), tb = el('tbody'), tr = el('tr');
    box.tabIndex = 0; box.setAttribute('role', 'region'); box.setAttribute('aria-label', 'Таблица');
    function put(row, tag, text, k) { var c = el(tag); if (align[k]) c.className = 'md-' + align[k]; inline(c, text || '', ctx); row.appendChild(c); }
    head.forEach(function (c, k) { put(tr, 'th', c, k); });
    th.appendChild(tr); t.appendChild(th);
    lines.slice(2).forEach(function (l) {
      var got = cells(l), r = el('tr');
      head.forEach(function (_, k) { put(r, 'td', got[k], k); });
      tb.appendChild(r);
    });
    t.appendChild(tb); box.appendChild(t); parent.appendChild(box);
  }
  function listBlock(parent, b, ctx) {
    var node = el(b.ordered ? 'ol' : 'ul'), items = [], cur = null;
    b.lines.forEach(function (l) {
      var m = ITEM.exec(l);
      if (m && indent(l) <= b.base + 1) { cur = {lines: [m[3]], pad: indent(l) + m[2].length + 1, n: parseInt(m[2], 10)}; items.push(cur); return; }
      if (cur) cur.lines.push(l.replace(/\t/g, '    ').replace(new RegExp('^ {0,' + cur.pad + '}'), ''));
    });
    if (b.ordered && items[0] && items[0].n > 1) node.start = items[0].n;
    items.forEach(function (it, k) {
      var li = el('li'), sub = {tail: ctx.tail && k === items.length - 1, sources: ctx.sources};
      if (b.ordered && it.n) li.value = it.n;
      blocks(li, it.lines, sub, true);
      node.appendChild(li);
    });
    parent.appendChild(node);
  }
  function draw(parent, b, ctx, tight) {
    if (b.kind === 'text') {
      var text = b.lines.join('\n');
      // Поток: строка с чертой может оказаться шапкой таблицы, «#» и «-» началом заголовка и пункта.
      if (ctx.tail && /^\s*(\||#{1,6}\s*$|[-*+•]\s*$|\d{1,3}[.)]?\s*$|`{1,2}$|\\$|\${1,2}$)/.test(b.lines[b.lines.length - 1])) { b = {lines: b.lines.slice(0, -1)}; text = b.lines.join('\n'); if (!text) return; }
      if (tight) { inline(parent, text, ctx); return; }
      var p = el('p'); inline(p, text, ctx); parent.appendChild(p);
    } else if (b.kind === 'head') {
      var h = HEAD.exec(b.lines[0]), n = Math.min(6, Math.max(3, h[1].length + 1));
      var hn = el('h' + n, 'md-h'), step = /^(?:шаг\s+)?(\d{1,2})[.):]\s+(?=\S)/i.exec(h[2]);
      // «### 2. Выбор лидера» — номер шага кружком.
      if (step) { hn.className += ' md-step'; hn.appendChild(el('span', 'md-n', step[1])); }
      inline(step ? hn.appendChild(el('span')) : hn, step ? h[2].slice(step[0].length) : h[2], ctx); parent.appendChild(hn);
    } else if (b.kind === 'rule') parent.appendChild(el('hr'));
    else if (b.kind === 'code') { var pre = el('pre'); pre.tabIndex = 0; pre.appendChild(el('code', '', b.lines.join('\n'))); parent.appendChild(pre); }
    else if (b.kind === 'math') {
      if (!b.open) math(parent, {tex: b.tex, display: true, src: b.src});
      else if (!ctx.tail) { var q = el('p'); inline(q, b.lines.join('\n').replace(/^\s*(\$\$|\\\[)/, ''), ctx); parent.appendChild(q); }
    } else if (b.kind === 'table') table(parent, b.lines, ctx);
    else if (b.kind === 'quote') { var bq = el('blockquote'); blocks(bq, b.lines, ctx); parent.appendChild(bq); }
    else if (b.kind === 'list') listBlock(parent, b, ctx);
  }
  function blocks(parent, lines, ctx, tight) {
    var all = split(lines);
    all.forEach(function (b, k) { draw(parent, b, {tail: ctx.tail && k === all.length - 1, sources: ctx.sources}, tight && k === 0 && b.kind === 'text'); });
  }

  // ── Вход ────────────────────────────────────────────────────────────────
  function render(node, text, opts) {
    opts = opts || {};
    text = String(text == null ? '' : text).replace(/\r\n?/g, '\n');
    var lines = text.split('\n');
    if (opts.streaming && lines.length > 1 && /^\s*\|/.test(lines[lines.length - 1])) lines.pop();  // строка таблицы ещё пишется
    var all = split(lines), old = node._md || [], srcKey = JSON.stringify((opts.sources || []).map(function (s) { return [s.n, s.url]; }));
    if (!node._md) node.textContent = '';
    node.classList.add('md');
    var fresh = all.map(function (b, k) {
      var tail = !!opts.streaming && k === all.length - 1;
      var key = JSON.stringify([b, tail, srcKey]);
      if (old[k] && old[k].key === key) return old[k];
      var box = document.createDocumentFragment();
      draw(box, b, {tail: tail, sources: opts.sources || null});
      return {key: key, nodes: Array.prototype.slice.call(box.childNodes)};
    });
    // Меняем только разошедшиеся блоки: готовые узлы остаются на месте.
    var mark = node._mdEnd || (node._mdEnd = node.appendChild(document.createComment('md')));
    old.forEach(function (o, k) { if (fresh[k] !== o) o.nodes.forEach(function (n) { if (n.parentNode) n.parentNode.removeChild(n); }); });
    var ref = mark;
    for (var k = fresh.length - 1; k >= 0; k--) {
      for (var j = fresh[k].nodes.length - 1; j >= 0; j--) {
        var n = fresh[k].nodes[j];
        if (n.nextSibling !== ref || n.parentNode !== node) node.insertBefore(n, ref);
        ref = n;
      }
    }
    node._md = fresh; node._mdText = text;
    return node;
  }

  // Копирование выделения: вместо двойной копии KaTeX уходит исходная запись формулы, а
  // целиком выделенный ответ отдаёт исходный Markdown.
  function plain(root) {
    var copy = root.cloneNode(true);
    Array.prototype.forEach.call(copy.querySelectorAll('[data-tex]'), function (m) { m.textContent = m.getAttribute('data-tex'); });
    return copy;
  }
  document.addEventListener('copy', function (e) {
    var sel = window.getSelection && window.getSelection();
    if (!sel || sel.isCollapsed || !e.clipboardData || !sel.rangeCount) return;
    var range = sel.getRangeAt(0), host = range.commonAncestorContainer;
    host = host.nodeType === 1 ? host : host.parentNode;
    var md = host && host.closest && host.closest('.md');
    if (!md) return;
    var box = el('div'); box.appendChild(range.cloneContents());
    var whole = sel.toString().replace(/\s+/g, '') === String(md.innerText || '').replace(/\s+/g, '');
    if (whole && md._mdText) e.clipboardData.setData('text/plain', md._mdText);
    else if (box.querySelector('[data-tex]')) {
      var c = plain(box);
      Array.prototype.forEach.call(c.querySelectorAll('br'), function (b) { b.replaceWith('\n'); });
      Array.prototype.forEach.call(c.querySelectorAll('p,li,tr,h3,h4,h5,h6'), function (b) { b.appendChild(document.createTextNode('\n')); });
      e.clipboardData.setData('text/plain', c.textContent.trim());
    } else return;
    e.preventDefault();
  });

  // «Источники N»: свёрнутый список под ответом, одинаковый в трёх местах. Пусто — null.
  function many(n, one, few, lots) { var d = n % 10, h = n % 100; return d === 1 && h !== 11 ? one : d > 1 && d < 5 && (h < 12 || h > 14) ? few : lots; }
  function sources(list) {
    var good = (list || []).filter(function (s) { return s && /^https?:\/\//.test(s.url || ''); });
    if (!good.length) return null;
    var box = el('div', 'md-src'), btn = el('button', 'md-srcb'), ul = el('ul', 'md-srcs');
    var dots = el('span', 'md-dots');
    good.slice(0, 3).forEach(function (s, i) { dots.appendChild(el('i', s.official ? '' : 'other', String(s.n || i + 1))); });
    btn.appendChild(dots); btn.appendChild(document.createTextNode('Источники ' + good.length));
    btn.type = 'button'; btn.setAttribute('aria-expanded', 'false'); ul.hidden = true;
    btn.setAttribute('aria-label', 'Показать ' + good.length + ' ' + many(good.length, 'источник', 'источника', 'источников'));
    good.forEach(function (s, i) {
      var li = el('li'), a = el('a');
      a.href = s.url; a.target = '_blank'; a.rel = 'noopener nofollow';
      a.appendChild(el('span', 'n', String(s.n || i + 1)));
      if (!s.official) li.className = 'other';
      var t = el('span', 't', s.title || s.host || s.url);
      var meta = [s.host || '', s.official ? 'официальный сайт' : '', s.season || '', s.status || ''].filter(Boolean).join(', ');
      if (meta) t.appendChild(el('span', 'h', meta));
      a.appendChild(t);
      if (s.checked_at) a.appendChild(el('span', 'c', 'проверено ' + String(s.checked_at).slice(0, 10).split('-').reverse().join('.')));
      li.appendChild(a); ul.appendChild(li);
    });
    btn.addEventListener('click', function () { ul.hidden = !ul.hidden; btn.setAttribute('aria-expanded', String(!ul.hidden)); });
    box.appendChild(btn); box.appendChild(ul);
    return box;
  }

  weco.md = {render: render, sources: sources};
})();
