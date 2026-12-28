import test from 'node:test';
import assert from 'node:assert/strict';
import { applyEvent, dropRefs, readEvents } from '../client/ask-stream.js';

const body = (...chunks) => new ReadableStream({
  start(c) {
    for (const b of chunks) c.enqueue(b);
    c.close();
  },
});
const fresh = () => ({ text: '', status: '', error: '', done: false, sources: [], notes: [] });

test('поток ответа: события собираются, даже если кусок рвётся посреди буквы', async () => {
  const bytes = new TextEncoder().encode('event: status\ndata: {"text":"Читаю"}\n\nevent: delta\ndata: {"text":"Перв"}\n\nevent: delta\ndata: {"text":"ая ошибка"}\n\n: пинг\n\n');
  for (const cut of [1, 35, 60, 77, 90]) {
    const seen = [];
    const turn = fresh();
    await readEvents(body(bytes.slice(0, cut), bytes.slice(cut)), (name, data) => {
      seen.push(name);
      applyEvent(turn, name, data);
    });
    assert.deepEqual(seen, ['status', 'delta', 'delta'], `разрыв на ${cut}`);
    assert.equal(turn.text, 'Первая ошибка');
  }
});

test('retract заменяет показанное, done приносит источники, чужие адреса отброшены', () => {
  const turn = fresh();
  applyEvent(turn, 'delta', { text: 'черновик' });
  applyEvent(turn, 'retract', { text: 'начну' });
  assert.equal(turn.text, 'начну');
  applyEvent(turn, 'done', { reply: 'Готово [1]', sources: [{ n: 1, url: 'https://a.b' }, { n: 2, url: 'javascript:1' }, null], notes: ['раз'] });
  assert.equal(turn.text, 'Готово [1]');
  assert.deepEqual(turn.sources.map((s) => s.n), [1]);
  assert.ok(turn.done);
  assert.match(applyEvent(fresh(), 'error', {}).error, /недоступен/);
});

test('сноски снимаются для листа, индексы в формулах и ссылки — нет', () => {
  assert.equal(dropRefs('Верно [1], смотри [2, 3].'), 'Верно, смотри.');
  assert.equal(dropRefs('$x_{[1]}$ и [1](http://a)'), '$x_{[1]}$ и [1](http://a)');
});
