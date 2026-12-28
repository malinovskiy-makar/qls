// Картинки подписей для сервера: node --test tests/neat-read.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { labelPictures, readLabels } from '../client/neat-read.js';

const drawn = [];
globalThis.document = {
  createElement: () => {
    const ctx = new Proxy({}, { get: (o, k) => (k in o ? o[k] : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
    const c = { width: 0, height: 0, getContext: () => ctx };
    c.toDataURL = () => `data:image/png;base64,${c.width}x${c.height}`;
    return c;
  },
};
const ink = (id, x, y) => ({ id, tool: 'pen', pts: [x, y, 0.5, x + 10, y + 20, 0.5] });
const items = [ink('axis', 0, 0), ink('p', 100, 100), ink('q', 300, 200)];
const labels = [{ n: 1, ids: ['p'], box: { x0: 100, y0: 100, x1: 110, y1: 120 } }, { n: 2, ids: ['q'], box: { x0: 300, y0: 200, x1: 310, y1: 220 } }];
const paint = (ctx, it) => drawn.push(it.id);

test('на первой картинке весь рисунок, на второй только штрихи подписей', () => {
  drawn.length = 0;
  const p = labelPictures(items, labels, paint);
  assert.deepEqual(drawn, ['axis', 'p', 'q', 'p', 'q']);
  assert.deepEqual(Object.keys(p).sort(), ['count', 'places', 'scene', 'tiles']);
  assert.equal(p.count, 2);
  assert.match(p.scene, /1060x/);
});

test('без подписей сервер не спрашиваем, отказ приходит ошибкой', async () => {
  let asked = 0;
  assert.deepEqual(await readLabels(items, [], paint, async () => { asked += 1; }), {});
  assert.equal(asked, 0);
  assert.deepEqual(await readLabels(items, labels, paint, async () => ({ labels: { 1: 'P' } })), { 1: 'P' });
  await assert.rejects(readLabels(items, labels, paint, async () => ({ error: 'limit', message: 'Лимит' })), /Лимит/);
});
