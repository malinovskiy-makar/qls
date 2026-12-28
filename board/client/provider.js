// Соединение клиента доски с сервером синхронизации.
// Работает и в браузере, и в Node (тесты передают класс WebSocket из пакета ws).
//
// Что гарантирует:
//   * после обрыва переподключается сам (пауза растёт до 5 с);
//   * при переподключении Yjs сам досылает всё, что нарисовано без связи,
//     и забирает пропущенное — повтор одного и того же обновления ничего не
//     дублирует (это свойство Yjs, проверено тестом);
//   * «живые» штрихи и пинг идут отдельными лёгкими сообщениями и не
//     сохраняются.

import * as Y from 'yjs';
import * as syncProtocol from 'y-protocols/sync';
import * as awarenessProtocol from 'y-protocols/awareness';
import * as encoding from 'lib0/encoding';
import * as decoding from 'lib0/decoding';

export const MSG_SYNC = 0;
export const MSG_AWARENESS = 1;
export const MSG_LIVE = 10;
export const MSG_PING = 11;
const STALE_MS = 10000;

export class BoardProvider {
  constructor(url, doc, { WebSocketImpl = globalThis.WebSocket, awareness = null, pingMs = 2000, staleMs = STALE_MS } = {}) {
    this.url = url;
    this.staleMs = staleMs;
    this.doc = doc;
    this.WebSocketImpl = WebSocketImpl;
    this.awareness = awareness || new awarenessProtocol.Awareness(doc);
    this.ws = null;
    this.connected = false;
    this.synced = false;
    this.rtt = null;
    this.destroyed = false;
    this.retry = 0;
    this.listeners = { status: new Set(), live: new Set(), synced: new Set(), rtt: new Set() };

    this.onDocUpdate = (update, origin) => {
      if (origin === this) return; // пришло с сервера — обратно не шлём
      const enc = encoding.createEncoder();
      encoding.writeVarUint(enc, MSG_SYNC);
      syncProtocol.writeUpdate(enc, update);
      this.send(encoding.toUint8Array(enc));
    };
    this.onAwarenessUpdate = ({ added, updated, removed }, origin) => {
      if (origin === this) return;
      const changed = added.concat(updated, removed);
      const enc = encoding.createEncoder();
      encoding.writeVarUint(enc, MSG_AWARENESS);
      encoding.writeVarUint8Array(enc, awarenessProtocol.encodeAwarenessUpdate(this.awareness, changed));
      this.send(encoding.toUint8Array(enc));
    };
    doc.on('update', this.onDocUpdate);
    this.awareness.on('update', this.onAwarenessUpdate);

    this.pingTimer = setInterval(() => this.ping(), pingMs);
    this.connect();
  }

  on(event, fn) {
    this.listeners[event].add(fn);
    return () => this.listeners[event].delete(fn);
  }

  emit(event, value) {
    for (const fn of this.listeners[event]) fn(value);
  }

  connect() {
    if (this.destroyed) return;
    const ws = new this.WebSocketImpl(this.url);
    ws.binaryType = 'arraybuffer';
    this.ws = ws;

    ws.onopen = () => {
      this.retry = 0;
      this.connected = true;
      this.waitingSince = 0;
      this.emit('status', 'online');
      // Свой первый шаг синхронизации + своё присутствие.
      const enc = encoding.createEncoder();
      encoding.writeVarUint(enc, MSG_SYNC);
      syncProtocol.writeSyncStep1(enc, this.doc);
      this.send(encoding.toUint8Array(enc));
      if (this.awareness.getLocalState() !== null) {
        // Новый номер состояния: прежний сервер и соседи уже видели и пропустят.
        this.awareness.setLocalState(this.awareness.getLocalState());
        const a = encoding.createEncoder();
        encoding.writeVarUint(a, MSG_AWARENESS);
        encoding.writeVarUint8Array(a, awarenessProtocol.encodeAwarenessUpdate(this.awareness, [this.doc.clientID]));
        this.send(encoding.toUint8Array(a));
      }
    };

    ws.onmessage = (event) => {
      this.waitingSince = 0;
      this.handle(new Uint8Array(event.data));
    };

    ws.onclose = () => {
      const wasConnected = this.connected;
      this.connected = false;
      this.synced = false;
      this.ws = null;
      // Чужие курсоры и живые штрихи после обрыва убираем: они устарели.
      const others = Array.from(this.awareness.getStates().keys()).filter((id) => id !== this.doc.clientID);
      awarenessProtocol.removeAwarenessStates(this.awareness, others, this);
      // И забываем их номера, иначе после возвращения те же состояния кажутся
      // старыми, и до 15 секунд никого не видно.
      for (const id of others) this.awareness.meta.delete(id);
      if (wasConnected || this.retry === 0) this.emit('status', 'offline');
      if (this.destroyed) return;
      const delay = Math.min(5000, 300 * 2 ** this.retry++);
      setTimeout(() => this.connect(), delay);
    };

    ws.onerror = () => {
      try {
        ws.close();
      } catch {
        /* уже закрыт */
      }
    };
  }

  handle(data) {
    const dec = decoding.createDecoder(data);
    const type = decoding.readVarUint(dec);
    switch (type) {
      case MSG_SYNC: {
        const enc = encoding.createEncoder();
        encoding.writeVarUint(enc, MSG_SYNC);
        const kind = syncProtocol.readSyncMessage(dec, enc, this.doc, this);
        if (encoding.length(enc) > 1) this.send(encoding.toUint8Array(enc));
        if (kind === syncProtocol.messageYjsSyncStep2 && !this.synced) {
          this.synced = true;
          this.emit('synced', true);
        }
        break;
      }
      case MSG_AWARENESS:
        awarenessProtocol.applyAwarenessUpdate(this.awareness, decoding.readVarUint8Array(dec), this);
        break;
      case MSG_LIVE:
        try {
          this.emit('live', JSON.parse(decoding.readVarString(dec)));
        } catch {
          /* битое живое сообщение не важно */
        }
        break;
      case MSG_PING: {
        const sent = decoding.readFloat64(dec);
        this.rtt = Math.round(now() - sent);
        this.emit('rtt', this.rtt);
        break;
      }
      default:
        break;
    }
  }

  send(data) {
    const ws = this.ws;
    if (ws && ws.readyState === 1) ws.send(data);
  }

  sendLive(obj) {
    const enc = encoding.createEncoder();
    encoding.writeVarUint(enc, MSG_LIVE);
    encoding.writeVarString(enc, JSON.stringify(obj));
    this.send(encoding.toUint8Array(enc));
  }

  ping() {
    // Сервер отвечает на каждый ping. Ответа нет дольше STALE_MS с первого
    // неотвеченного ping при «открытом» сокете — значит, связь умерла молча (сеть сменилась, ноутбук спал):
    // закрываем сами, и onclose переподключит, а правки догонят синхронизацией.
    if (this.connected && this.waitingSince && now() - this.waitingSince > this.staleMs && this.ws) {
      // Мёртвый сокет может «закрываться» минутами — не ждём его: сразу
      // переподключаемся, а старый закрываем молча.
      const dead = this.ws;
      const onclose = dead.onclose;
      dead.onclose = null;
      dead.onmessage = null;
      this.waitingSince = 0;
      try {
        dead.close();
      } catch {
        /* уже закрыт */
      }
      onclose?.();
      return;
    }
    if (!this.waitingSince) this.waitingSince = now();
    const enc = encoding.createEncoder();
    encoding.writeVarUint(enc, MSG_PING);
    encoding.writeFloat64(enc, now());
    this.send(encoding.toUint8Array(enc));
  }

  // Для тестов и кнопки «переподключиться»: рвём связь, клиент вернётся сам.
  disconnect() {
    if (this.ws) this.ws.close();
  }

  destroy() {
    this.destroyed = true;
    clearInterval(this.pingTimer);
    this.doc.off('update', this.onDocUpdate);
    this.awareness.off('update', this.onAwarenessUpdate);
    if (this.ws) this.ws.close();
  }
}

function now() {
  return typeof performance !== 'undefined' ? performance.now() : Date.now();
}

export { Y };
