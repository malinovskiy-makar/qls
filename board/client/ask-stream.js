// Ответ помощника по частям (SSE) и мелочи вокруг него. Без DOM: проверяется в node.

// Разобрать поток событий. onEvent(имя, данные) зовётся по порядку.
export async function readEvents(body, onEvent) {
  const reader = body.getReader();
  const dec = new TextDecoder();
  let buf = '';
  for (;;) {
    const { done, value } = await reader.read();
    buf += done ? dec.decode() : dec.decode(value, { stream: true });
    const parts = buf.split(/\r?\n\r?\n/);
    buf = done ? '' : parts.pop();
    for (const part of parts) {
      let name = 'message';
      const data = [];
      for (const line of part.split(/\r?\n/)) {
        if (line.startsWith('event:')) name = line.slice(6).trim();
        else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
      }
      if (!data.length) continue;
      let payload;
      try {
        payload = JSON.parse(data.join('\n'));
      } catch {
        continue; // оборванный кусок
      }
      onEvent(name, payload);
    }
    if (done) return;
  }
}

// Состояние одного вопроса: события сервера складываются сюда.
export function applyEvent(turn, name, data) {
  if (name === 'status') turn.status = String(data.text || '');
  else if (name === 'delta') turn.text += String(data.text || '');
  else if (name === 'retract') turn.text = String(data.text || '');
  else if (name === 'done') {
    turn.text = String(data.reply || turn.text);
    turn.sources = (Array.isArray(data.sources) ? data.sources : []).filter((s) => s && /^https?:\/\//.test(s.url || ''));
    turn.notes = (Array.isArray(data.notes) ? data.notes : []).map(String);
    turn.done = true;
  } else if (name === 'error') turn.error = String(data.reply || data.message || 'Помощник сейчас недоступен.');
  return turn;
}

// Сноски [1] на листе ни к чему: источники остаются в окне. Скобки внутри формул не трогаем.
export const dropRefs = (text) => String(text)
  .replace(/(\$\$[\s\S]*?\$\$|\$[^$\n]*\$)|\s*\[\d+(?:\s*,\s*\d+)*\](?!\()/g, (_, math) => math || '');
