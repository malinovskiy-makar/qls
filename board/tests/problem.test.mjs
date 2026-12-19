// Задача из каталога на листе: формулы в читаемый текст, вёрстка карточки.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { texToText, texMath, figureUrls, problemFromApi, optionLabels, layoutProblem, roughMeasure, FIGURE_SRC } from '../client/problem.js';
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
  assert.equal(it.text, 'Выберите верное: MR = MC.');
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
  for (const o of ops) if (o.t === 'text') assert.ok(roughMeasure(o.text, o.font) <= it.w - pad * 2 + 0.01);
});
