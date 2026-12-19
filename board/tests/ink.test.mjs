// Сглаживание пера: «лесенка» целых пикселей уходит, концы линии на месте.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { smoothInk } from '../client/render.js';

// Дуга окружности, снятая мышью на масштабе 0,5: координаты экрана целые,
// значит на листе — шаг 2.
function staircaseArc() {
  const pts = [];
  for (let i = 0; i <= 200; i++) {
    const a = (Math.PI * i) / 200;
    const sx = Math.round(60 * Math.cos(a));
    const sy = Math.round(40 * Math.sin(a));
    pts.push([sx * 2, sy * 2, 0.5]);
  }
  return pts;
}

// Отклонение от настоящего эллипса (полуоси 120 и 80) по радиусу.
function wobble(pts) {
  let max = 0;
  for (const [x, y] of pts) {
    const r = Math.hypot(x / 120, y / 80);
    max = Math.max(max, Math.abs(r - 1) * 100);
  }
  return max;
}

test('лесенка сглаживается, концы линии не двигаются', () => {
  const raw = staircaseArc();
  const sm = smoothInk(raw, 2);
  assert.deepEqual(sm[0].slice(0, 2), raw[0].slice(0, 2));
  assert.deepEqual(sm.at(-1).slice(0, 2), raw.at(-1).slice(0, 2));
  // Середина дуги (без концов, где ядро короче) заметно ровнее исходной.
  const mid = (a) => a.slice(Math.floor(a.length * 0.1), Math.floor(a.length * 0.9));
  assert.ok(wobble(mid(sm)) < wobble(mid(raw)) * 0.6, `${wobble(mid(sm))} vs ${wobble(mid(raw))}`);
});

test('точка и короткий штрих не ломаются', () => {
  assert.equal(smoothInk([[1, 1, 0.5]]).length, 1);
  assert.equal(smoothInk([[1, 1, 0.5], [2, 2, 0.5]]).length, 2);
});

test('прямая остаётся прямой', () => {
  const pts = [];
  for (let i = 0; i <= 50; i++) pts.push([i * 3, i * 1.5, 0.5]);
  for (const [x, y] of smoothInk(pts, 1)) assert.ok(Math.abs(y - x / 2) < 1e-9);
});
