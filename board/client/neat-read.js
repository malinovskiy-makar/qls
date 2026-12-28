// Прочитать подписи «ровного графика»: картинки для сервера и сам запрос.
//
// Линии уже выпрямлены (neat.js), подписи найдены (findLabels). Здесь из
// штрихов рисуются две картинки: весь рисунок с пронумерованными рамками и те
// же подписи крупно, по одной в клетке. Наружу уходят только они, число рамок
// и место каждой: конец оси, засечка, поле рисунка. Сервер — catalog/board_labels.py: нужны вход и согласие на помощника.

const FRAME = '#e11d9b';
const PAD = 30;
const [CELL_W, CELL_H, COLS] = [200, 150, 5];

function sheet(w, h) {
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w));
  c.height = Math.max(1, Math.round(h));
  const g = c.getContext('2d');
  g.fillStyle = '#ffffff';
  g.fillRect(0, 0, c.width, c.height);
  return [c, g];
}

function boundsOf(items, labels) {
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  const eat = (x, y) => {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    x0 = Math.min(x0, x);
    x1 = Math.max(x1, x);
    y0 = Math.min(y0, y);
    y1 = Math.max(y1, y);
  };
  for (const it of items) if ((it.kind || 'ink') === 'ink' && it.pts) for (let i = 0; i + 1 < it.pts.length; i += 3) eat(it.pts[i], it.pts[i + 1]);
  for (const { box: b } of labels) {
    eat(b.x0, b.y0);
    eat(b.x1, b.y1);
  }
  return { x0, y0, w: x1 - x0, h: y1 - y0 };
}

// paint(ctx, item) рисует один штрих в координатах листа.
export function labelPictures(items, labels, paint) {
  const b = boundsOf(items, labels);
  const k = 1000 / Math.max(b.w, b.h, 1);
  const [scene, g] = sheet(b.w * k + 2 * PAD, b.h * k + 2 * PAD);
  g.setTransform(k, 0, 0, k, PAD - b.x0 * k, PAD - b.y0 * k);
  for (const it of items) paint(g, it);
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.strokeStyle = FRAME;
  g.fillStyle = FRAME;
  g.lineWidth = 1.6;
  g.font = 'bold 17px sans-serif';
  for (const { n, box: q } of labels) {
    const [x, y] = [PAD + (q.x0 - b.x0) * k - 5, PAD + (q.y0 - b.y0) * k - 5];
    g.strokeRect(x, y, (q.x1 - q.x0) * k + 10, (q.y1 - q.y0) * k + 10);
    g.fillText(n, x, y - 3);
  }

  const [tiles, t] = sheet(CELL_W * COLS, CELL_H * Math.ceil(labels.length / COLS));
  const byId = new Map(items.map((it) => [it.id, it]));
  labels.forEach((l, i) => {
    const [X, Y] = [(i % COLS) * CELL_W, Math.floor(i / COLS) * CELL_H];
    t.strokeStyle = '#bbbbbb';
    t.lineWidth = 1;
    t.strokeRect(X, Y, CELL_W, CELL_H);
    t.fillStyle = FRAME;
    t.font = 'bold 18px sans-serif';
    t.fillText(l.n, X + 5, Y + 19);
    const [w, h] = [l.box.x1 - l.box.x0 + 6, l.box.y1 - l.box.y0 + 6];
    const z = Math.min((CELL_W - 50) / w, (CELL_H - 30) / h, 5);
    t.save();
    t.beginPath();
    t.rect(X + 28, Y + 20, CELL_W - 30, CELL_H - 22);
    t.clip();
    t.translate(X + 30, Y + 22);
    t.scale(z, z);
    t.translate(3 - l.box.x0, 3 - l.box.y0);
    for (const id of l.ids) paint(t, byId.get(id));
    t.restore();
  });
  return { scene: scene.toDataURL('image/png'), tiles: tiles.toDataURL('image/png'), count: labels.length, places: labels.map((l) => l.role) };
}

// post(body) → ответ сервера объектом. Возвращает { номер: строка }.
export async function readLabels(items, labels, paint, post) {
  if (!labels.length) return {};
  const answer = await post(labelPictures(items, labels, paint));
  if (answer?.error) throw new Error(answer.message || 'Подписи прочитать не удалось');
  return answer?.labels || {};
}
