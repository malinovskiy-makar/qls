// Картинки и PDF на доске: уменьшить, загрузить на сервер (или, без сервера,
// положить прямо в документ), разложить PDF по страницам.

const MAX_SIDE = 2000; // длинная сторона картинки после уменьшения, px
const LOCAL_MAX_SIDE = 1400; // без сервера картинка живёт в документе — делаем меньше
export const MAX_PDF_PAGES = 60;

// Перекодируем любую картинку через canvas: заодно уменьшаем и выбрасываем всё,
// кроме пикселей (EXIF с геометкой и прочим не уезжает на сервер).
export async function encodeImage(source, srcW, srcH, { local = false, png = false } = {}) {
  const max = local ? LOCAL_MAX_SIDE : MAX_SIDE;
  const k = Math.min(1, max / Math.max(srcW, srcH));
  const w = Math.max(1, Math.round(srcW * k));
  const h = Math.max(1, Math.round(srcH * k));
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const g = c.getContext('2d');
  if (!png) {
    g.fillStyle = '#fff';
    g.fillRect(0, 0, w, h);
  }
  g.drawImage(source, 0, 0, w, h);
  const type = png ? 'image/png' : 'image/jpeg';
  const blob = await new Promise((resolve, reject) =>
    c.toBlob((b) => (b ? resolve(b) : reject(new Error('не удалось сжать картинку'))), type, 0.86),
  );
  return { blob, w, h };
}

export async function decodeFile(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.decoding = 'async';
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = () => reject(new Error('это не картинка или она повреждена'));
      img.src = url;
    });
    return img;
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

// Возвращает адрес картинки для документа.
export async function storeImage(blob, { local, room }) {
  if (local) {
    return new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(r.result);
      r.onerror = () => reject(new Error('не удалось прочитать картинку'));
      r.readAsDataURL(blob);
    });
  }
  const res = await fetch(`api/upload/${encodeURIComponent(room)}`, {
    method: 'POST',
    headers: { 'content-type': blob.type },
    body: blob,
  });
  if (!res.ok) throw new Error(res.status === 413 ? 'файл слишком большой' : `сервер ответил ${res.status}`);
  const { src } = await res.json();
  return src;
}

// ---------- PDF ----------

let pdfjsPromise = null;

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = src;
    s.onload = resolve;
    s.onerror = () => reject(new Error('не загрузился модуль PDF'));
    document.head.appendChild(s);
  });
}

// pdf.js большой (~1,8 МБ вместе с обработчиком) — грузим только при первом PDF.
// В одностраничной сборке (standalone.html) он лежит внутри страницы.
export function loadPdfjs() {
  if (!pdfjsPromise) {
    pdfjsPromise = (async () => {
      const embedded = (id) => {
        const el = document.getElementById(id);
        return el ? URL.createObjectURL(new Blob([el.textContent], { type: 'text/javascript' })) : null;
      };
      await loadScript(embedded('emb-pdf') || 'pdf.js');
      const lib = window.pdfjsLib;
      lib.GlobalWorkerOptions.workerSrc = embedded('emb-pdf-worker') || new URL('pdf.worker.min.mjs', location.href).href;
      return lib;
    })();
    pdfjsPromise.catch(() => {
      pdfjsPromise = null;
    });
  }
  return pdfjsPromise;
}

// Каждую страницу PDF — в картинку шириной ~2000 px. onPage(i, n, image) вызывается
// по мере готовности, чтобы показывать прогресс. over — сколько страниц не взяли.
export async function renderPdf(file, onPage, { local = false } = {}) {
  const lib = await loadPdfjs();
  const data = new Uint8Array(await file.arrayBuffer());
  const pdf = await lib.getDocument({ data, isEvalSupported: false, disableFontFace: false }).promise;
  const n = Math.min(pdf.numPages, MAX_PDF_PAGES);
  for (let i = 1; i <= n; i++) {
    const page = await pdf.getPage(i);
    const base = page.getViewport({ scale: 1 });
    const scale = (local ? LOCAL_MAX_SIDE : MAX_SIDE) / Math.max(base.width, base.height);
    const vp = page.getViewport({ scale });
    const c = document.createElement('canvas');
    c.width = Math.round(vp.width);
    c.height = Math.round(vp.height);
    const g = c.getContext('2d');
    g.fillStyle = '#fff';
    g.fillRect(0, 0, c.width, c.height);
    await page.render({ canvasContext: g, viewport: vp }).promise;
    const img = await encodeImage(c, c.width, c.height, { local });
    page.cleanup();
    await onPage(i, n, img, pdf.numPages);
  }
  const over = pdf.numPages - n;
  await pdf.destroy();
  return { pages: n, over };
}
