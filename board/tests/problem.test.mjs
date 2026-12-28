// Задача из каталога на листе: формулы в читаемый текст, вёрстка карточки.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { texToText, texMath, texSource, cutOpenMath, richSegments, tableAt, flowRich, figureUrls, problemFromApi, optionLabels, layoutProblem, layoutAi, roughMeasure, FIGURE_SRC } from '../client/problem.js';
import { transformItem, itemBBox } from '../client/geom.js';

test('формулы становятся читаемым текстом', () => {
  assert.equal(texToText('Спрос: $Q_d = 100 - 2P$.'), 'Спрос: Q_d = 100 − 2P.');
  assert.equal(texMath('MC = Q^2'), 'MC = Q²');
  assert.equal(texMath('x_{1} + x_2'), 'x₁ + x₂');
  assert.equal(texMath('\\frac{a+b}{2}'), '(a+b)/2');
  assert.equal(texMath('\\frac{1}{2}'), '1/2');
  assert.equal(texMath('P \\cdot Q \\le 10\\%'), 'P · Q ≤ 10%');
  assert.equal(texMath('\\sqrt{K L}'), '√(K L)');
  assert.equal(texMath('\\text{TR} = \\alpha'), 'TR = α');
  assert.equal(texMath('\\left( a \\right)'), '( a )');
  assert.equal(texMath('e^{-rt}'), 'e^(−rt)');
});

test('разметка текста снимается, абзацы остаются', () => {
  const t = texToText('## Условие\n**Фирма** работает.\n\n\n$$TC = Q^2$$\n[[FIGURE:fig1]]Конец');
  assert.equal(t, 'Условие\nФирма работает.\n\nTC = Q²\n\nКонец');
  assert.equal(texToText('a &lt; b <i>c</i>'), 'a < b c');
});

test('рисунки берутся только со своего адреса каталога', () => {
  const html = '<img src="/catalog/figure/12.svg"><img src="https://evil.example/x.svg"><img src="/catalog/figure/12.svg"><img src="/catalog/figure/7.svg">';
  assert.deepEqual(figureUrls(html), ['/catalog/figure/12.svg', '/catalog/figure/7.svg']);
  assert.ok(FIGURE_SRC.test('/catalog/figure/12.svg'));
  assert.ok(!FIGURE_SRC.test('/catalog/figure/12.svg?x=//evil'));
  assert.ok(!FIGURE_SRC.test('//evil/catalog/figure/1.svg'));
});

const api = {
  id: 42, title: 'Монополист', difficulty: 9, is_test: true,
  statement: 'Выберите верное: $MR = MC$.',
  parts: [{ label: 'А)', text: 'да' }, { label: 'б.', text: 'нет' }, { label: 'Пункт про $Q$', text: 'x' }],
};

test('ответ каталога → элемент доски', () => {
  const it = problemFromApi(api);
  assert.equal(it.kind, 'problem');
  assert.equal(it.pid, 42);
  assert.equal(it.diff, 5, 'сложность прижата к 0…5');
  assert.equal(it.text, 'Выберите верное: $MR = MC$.', 'формула остаётся формулой: её набирает math.js');
  assert.equal(it.tex, 1);
  assert.ok(it.test);
  assert.deepEqual(optionLabels(it), ['а', 'б'], 'метки как у сервера, длинный пункт — не вариант');
});

test('вёрстка: высота растёт с текстом, масштаб лассо не меняет переносов', () => {
  const base = { ...problemFromApi(api), x: 10, y: 10 };
  const a = layoutProblem(base, roughMeasure);
  const longer = layoutProblem({ ...base, text: base.text + ' слово'.repeat(200) }, roughMeasure);
  assert.ok(longer.h > a.h + 100);
  const withAns = layoutProblem({ ...base, ans: '25', res: { ok: true, who: 'Макар' } }, roughMeasure);
  assert.ok(withAns.h > a.h, 'строки ответа и итога добавляют высоту');
  assert.ok(withAns.ops.some((o) => o.t === 'text' && o.text === '✓ Верно — Макар'));
  const big = transformItem({ ...base, h: a.h }, 0, 0, 2, 10, 10);
  assert.equal(big.fs, base.fs * 2);
  const b2 = layoutProblem(big, roughMeasure);
  assert.equal(b2.ops.length, a.ops.length);
  assert.ok(Math.abs(b2.h - a.h * 2) <= 2, `${b2.h} против ${a.h * 2}`);
  assert.deepEqual(itemBBox(big), { x: 10, y: 10, w: base.w * 2, h: a.h * 2 });
});

test('длинное слово режется, а не вылезает за карточку', () => {
  const it = { ...problemFromApi({ id: 1, title: 'x', statement: 'Ы'.repeat(400), parts: [] }) };
  const { ops } = layoutProblem(it, roughMeasure);
  const pad = it.fs * 1.1;
  const runs = ops.filter((o) => o.t === 'text' || o.t === 'run');
  assert.ok(runs.length > 5);
  for (const o of runs) assert.ok(roughMeasure(o.text, o.font) <= it.w - pad * 2 + 0.01);
});

test('текст задачи: формулы целы, разметка снята, доллар — это доллар', () => {
  assert.equal(texSource('Дано \\(a<b\\) и c > d.\n- один\n## Итог\nцена \\$5 <i>x</i>'),
    'Дано $a<b$ и c > d.\n• один\n**Итог**\nцена \\$5 x');
  assert.equal(texSource('Тогда\n\n$$MR = 1$$.\n\nДальше'), 'Тогда\n$$MR = 1.$$\nДальше');
  assert.deepEqual(richSegments('**Ответ:** $Q$ и \\$5'), [
    { t: 'text', s: 'Ответ:', b: true }, { t: 'text', s: ' ', b: false }, { t: 'math', s: 'Q', disp: false }, { t: 'text', s: ' и $5', b: false },
  ]);
  assert.equal(cutOpenMath('Спрос $Q = 1$, цена $P = \\frac{'), 'Спрос $Q = 1$, цена…', 'недописанную формулу не показываем');
  assert.equal(cutOpenMath('цена \\$5'), 'цена \\$5');
});

const flow = (src, width, math) => flowRich(src, { fs: 10, width, font: (b) => `${b ? 600 : 400} 10px x`, color: '#000', measure: roughMeasure, math });

test('строка с формулой: перенос между кусками, знак препинания не отрывается, высокая дробь раздвигает строку', () => {
  const piece = { w: 3, asc: 1.5, desc: 0.8, ops: [] };
  const math = () => [piece, piece];
  const one = flow('слово $x$, ещё', 400, math);
  assert.equal(new Set(one.ops.map((o) => o.y)).size, 1, 'всё на одной базовой линии');
  const comma = one.ops.find((o) => o.text === ',');
  const last = one.ops.filter((o) => o.t === 'math')[1];
  assert.ok(Math.abs(comma.x - (last.x + 30)) < 0.01, 'запятая вплотную к формуле');
  assert.ok(one.h > flow('слово', 400, math).h, 'строка с дробью выше');
  const two = flow('слово $x$, ещё', 62, math);
  assert.ok(new Set(two.ops.map((o) => o.y)).size > 1);
  for (const o of two.ops) assert.ok(o.x + (o.t === 'math' ? 30 : roughMeasure(o.text, o.font)) <= 62.01, 'за край ничего не вышло');
  const wide = flow('$x$', 20, () => [{ ...piece, w: 8 }]);
  assert.ok(wide.ops[0].fs * 8 <= 20.01, 'формула шире карточки уменьшается');
  assert.ok(flow('$\\frac{a}{b}$', 200, () => null).ops[0].text === 'a/b', 'KaTeX не загрузился — простой текст');
});

test('ответ помощника на листе: заголовок и высота растут с текстом', () => {
  const it = { kind: 'ai', w: 520, fs: 16, tex: 1, head: 'Проверка решения', text: 'Коротко.' };
  const a = layoutAi(it, roughMeasure);
  assert.match(a.ops[0].text, /Проверка решения/);
  assert.ok(layoutAi({ ...it, text: 'слово '.repeat(200) }, roughMeasure).h > a.h + 100);
});

test('таблица: столбцы делит только черта вне формулы, без строки-линейки это текст', () => {
  const src = texSource('Данные:\n\n| $P$ | $|E|$ |\n|:--|---|\n| 10 | 80 \\| 90 |\n| 30 |\n\nДальше');
  const lines = src.split('\n');
  const grid = tableAt(lines, lines.findIndex((l) => l.startsWith('|')));
  assert.deepEqual(grid.rows, [['$P$', '$|E|$'], ['10', '80 | 90'], ['30', '']]);
  assert.equal(lines.slice(grid.next).join('').trim(), 'Дальше');
  assert.equal(tableAt(['| P | Q |', '| 1 | 2 |'], 0), null);
  assert.equal(tableAt(['a | b', '---'], 0), null);
});

test('таблица на листе: узкая не растянута, широкая не вылезает за карточку', () => {
  const opts = { fs: 10, font: () => '10px x', color: '#000', measure: (s) => s.length * 5 };
  const small = flowRich('| P | Q |\n|---|---|\n| 10 | 80 |', { ...opts, width: 400 });
  assert.equal(small.ops.filter((o) => o.t === 'run').length, 4);
  assert.ok(small.w < 80, String(small.w));
  const big = flowRich(`| Год | Что было |\n|---|---|\n| 2020 | ${'длинное слово '.repeat(20)}|`, { ...opts, width: 200 });
  assert.ok(big.w <= 200.01, String(big.w));
  for (const o of big.ops.filter((q) => q.t === 'run')) assert.ok(o.x + o.text.length * 5 <= 201 && o.y < big.h);
  assert.equal(big.ops.filter((o) => o.t === 'rule').length, 1);
});
