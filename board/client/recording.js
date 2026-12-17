// Запись урока: формат файла .wrec и воспроизведение журнала правок.
// Без DOM — проверяется тестами в node.
//
// Файл: «WREC1», длина заголовка (u32 LE), заголовок JSON
// {title, startedAt, dur, audioMime, logLen, audioLen}, журнал, звук.
// Журнал — записи подряд: время от начала в мс (u32 LE), длина (u32 LE),
// обновление Yjs. Первая запись (время 0) — снимок документа в момент старта:
// от него проигрываются все следующие правки, и стёртое на уроке при
// перемотке назад снова появляется, как было.

import * as Y from 'yjs';

const MAGIC = [0x57, 0x52, 0x45, 0x43, 0x31]; // WREC1

export function encodeLog(entries) {
  let size = 0;
  for (const [, u] of entries) size += 8 + u.length;
  const out = new Uint8Array(size);
  const view = new DataView(out.buffer);
  let o = 0;
  for (const [t, u] of entries) {
    view.setUint32(o, Math.max(0, Math.round(t)), true);
    view.setUint32(o + 4, u.length, true);
    out.set(u, o + 8);
    o += 8 + u.length;
  }
  return out;
}

export function decodeLog(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const out = [];
  let o = 0;
  while (o + 8 <= bytes.length) {
    const t = view.getUint32(o, true);
    const n = view.getUint32(o + 4, true);
    if (o + 8 + n > bytes.length) break;
    out.push([t, bytes.subarray(o + 8, o + 8 + n)]);
    o += 8 + n;
  }
  return out;
}

export function encodeRec(header, log, audio) {
  const h = new TextEncoder().encode(JSON.stringify({ ...header, logLen: log.length, audioLen: audio.length }));
  const out = new Uint8Array(9 + h.length + log.length + audio.length);
  out.set(MAGIC, 0);
  new DataView(out.buffer).setUint32(5, h.length, true);
  out.set(h, 9);
  out.set(log, 9 + h.length);
  out.set(audio, 9 + h.length + log.length);
  return out;
}

export function decodeRec(bytes) {
  if (bytes.length < 9 || MAGIC.some((b, i) => bytes[i] !== b)) throw new Error('это не запись доски');
  const hl = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(5, true);
  const header = JSON.parse(new TextDecoder().decode(bytes.subarray(9, 9 + hl)));
  const at = 9 + hl;
  if (at + header.logLen + header.audioLen !== bytes.length) throw new Error('запись повреждена');
  return {
    header,
    log: decodeLog(bytes.subarray(at, at + header.logLen)),
    audio: bytes.subarray(at + header.logLen, at + header.logLen + header.audioLen),
  };
}

// Проигрыватель журнала: документ в момент времени ms. Назад — с начала:
// Yjs не умеет «откатить» обновление, а журнал урока проигрывается за миллисекунды.
export class Replay {
  constructor(log) {
    this.log = log;
    this.reset();
  }

  reset() {
    this.doc = new Y.Doc();
    this.next = 0;
    this.lastPage = null;
    this.doc.getMap('strokes').observe((ev) => {
      for (const key of ev.keysChanged) {
        const it = this.doc.getMap('strokes').get(key);
        if (it?.page) this.lastPage = it.page;
      }
    });
  }

  seek(ms) {
    if (this.next > 0 && this.log[this.next - 1][0] > ms) this.reset();
    while (this.next < this.log.length && this.log[this.next][0] <= ms) {
      Y.applyUpdate(this.doc, this.log[this.next][1], 'replay');
      this.next++;
    }
    return this.doc;
  }
}
