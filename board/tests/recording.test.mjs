// Запись урока: файл .wrec туда-обратно и перемотка журнала.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as Y from 'yjs';
import { encodeRec, decodeRec, encodeLog, Replay } from '../client/recording.js';

function lesson() {
  const doc = new Y.Doc();
  const map = doc.getMap('strokes');
  const log = [[0, Y.encodeStateAsUpdate(doc)]];
  doc.on('update', (u) => log.push([log.at(-1)[0] + 1000, u]));
  map.set('a', { id: 'a', page: 'p1', pts: [0, 0, 0.5] });
  map.set('b', { id: 'b', page: 'p2', pts: [1, 1, 0.5] });
  map.delete('a');
  return log;
}

test('файл записи переживает кодирование и раскодирование', () => {
  const log = lesson();
  const audio = new Uint8Array([1, 2, 3, 4]);
  const rec = decodeRec(encodeRec({ title: 'Урок', startedAt: 5, dur: 3000, audioMime: 'audio/webm' }, encodeLog(log), audio));
  assert.equal(rec.header.title, 'Урок');
  assert.equal(rec.log.length, log.length);
  assert.deepEqual([...rec.audio], [1, 2, 3, 4]);
  assert.throws(() => decodeRec(new Uint8Array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])));
});

test('перемотка: стёртое на уроке видно в своё время, назад работает', () => {
  const r = new Replay(decodeRec(encodeRec({}, encodeLog(lesson()), new Uint8Array())).log);
  assert.deepEqual([...r.seek(1000).getMap('strokes').keys()], ['a']);
  assert.equal(r.lastPage, 'p1');
  assert.deepEqual([...r.seek(2000).getMap('strokes').keys()].sort(), ['a', 'b']);
  assert.equal(r.lastPage, 'p2');
  assert.deepEqual([...r.seek(9000).getMap('strokes').keys()], ['b']);
  assert.deepEqual([...r.seek(1500).getMap('strokes').keys()], ['a'], 'назад — снова как было');
});
