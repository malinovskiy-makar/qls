// Запуск на локальном сервере: node calc2/tests/formula_link_probe.mjs http://127.0.0.1:8099
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = process.argv[2] || process.env.CALC2_BASE_URL || 'http://127.0.0.1:8099';
const fragment = data => '#f=1j' + Buffer.from(JSON.stringify(data)).toString('base64url');
const sd = { v: 1, model: 'sd', set: { demand: '100 - 2Q', supply: '10 + Q' } };
const tax = { v: 1, model: 'tax', set: { demand: '120 - P', supply: '2P - 30', tax: 15, side: 'seller' } };
const costs = { v: 1, model: 'costs', set: { tc: 'Q^2 + 10Q + 100' } };
const near = (actual, expected) => assert.ok(Math.abs(actual - expected) < 0.001, actual + ' ≠ ' + expected);

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 800 }, locale: 'ru-RU' });
page.setDefaultTimeout(10000);
const errors = [];
page.on('pageerror', e => errors.push(e.message));
const saved = () => page.evaluate(() => localStorage.getItem('calc2.v1.model.taxes'));

async function open(data, query = '') {
  // Два разных фрагмента одного адреса без перезагрузки не вызывают restoreOnLoad.
  await page.goto('about:blank');
  await page.goto(base + '/calc2/' + query + (typeof data === 'string' ? data : fragment(data)));
  await page.waitForFunction(() => typeof STATE !== 'undefined' && STATE.sceneKey);
  if (typeof data !== 'string') {
    assert.equal(await page.evaluate(() => STATE.sceneKey), data.model);
    assert.equal(new URL(page.url()).hash, fragment(data));
  }
}

async function editRate() {
  await page.evaluate(() => { setToolsOpen(true); setParamsOpen(true); });
  await page.focus('#tax-slider');
  await page.keyboard.press('ArrowRight');
  await page.waitForFunction(() => !location.hash && savedModel('taxes')?.s.state.tax === STATE.tax);
}

try {
  await open(sd);
  assert.deepEqual(await page.evaluate(() => STATE.eq), { Q: 30, P: 40 });
  const point = page.locator('#chart .equilibrium');
  assert.ok(await point.isVisible());
  assert.equal(await point.locator('line').count(), 2);
  assert.match(await point.textContent(), /30.*40.*E/);
  assert.match(await page.locator('#info-eq').textContent(), /30.*40/);
  const share = new URL(await page.evaluate(() => shareLinkOf()));
  assert.match(share.hash, /^#s=1[zj]/);
  await open(share.hash, '?m=sd&from=5');
  await page.waitForFunction(() => STATE.eq?.Q === 30 && STATE.eq.P === 40);
  assert.ok(!new URL(page.url()).searchParams.has('from'));
  assert.ok(await page.locator('#cv-back').isHidden());

  // Настоящее автосохранение с другой ставкой, затем вход без ?m=.
  await open('', '?m=taxes');
  await editRate();
  const before = await saved();
  await open(tax, '?from=5');
  for (let i = 0; i < 2; i++) {
    if (i) await page.reload();
    await page.waitForTimeout(800);  // дольше паузы записи истории и досчёта налога
    assert.deepEqual(await page.evaluate(() => STATE.taxEq), { Q: 60, Pb: 60, Ps: 45 });
    assert.deepEqual(await page.evaluate(() => STATE.curves.map(c => c.srcForm)), ['QP', 'QP']);
    assert.equal(await page.evaluate(() => STATE.taxSide), 'seller');
    assert.equal(await page.evaluate(() => historyCan().undo), false);
    assert.equal(await saved(), before);
    assert.equal(new URL(page.url()).hash, fragment(tax));
    assert.ok(await page.locator('#cv-back').isVisible());
    assert.equal(await page.locator('#cv-back').getAttribute('href'), '/catalog/problem/5/');
  }
  await editRate();
  assert.notEqual(await saved(), before);
  assert.equal(new URL(page.url()).search, '?m=taxes');
  assert.ok(await page.locator('#cv-back').isVisible());
  assert.ok(await page.evaluate(() => historyUndo() && STATE.tax === 15));

  await open(costs);
  const [mc2, mc10, min] = await page.evaluate(() => [costMC(2), costMC(10), STATE.minATC.Q]);
  near(mc2, 14);
  near(mc10, 30);
  near(min, 10);
  await open({ ...costs, view: { Qmax: 20, Pmax: 60 } });
  assert.deepEqual(await page.evaluate(() => [CONFIG.Qmax, CONFIG.Pmax]), [20, 60]);
  assert.ok(await page.evaluate(() => STATE.minATC.Q < CONFIG.Qmax && STATE.minATC.val < CONFIG.Pmax));

  await open({ v: 1, model: 'mono', set: { demand: '100 - Q', tc: '2Q^2' } });
  near(await page.evaluate(() => STATE.mono.Qm), 100 / 6);
  near(await page.evaluate(() => STATE.mono.Pm), 500 / 6);
  await open({ v: 1, model: 'mono', set: { mc: '30', demand: '80 - Q' } });
  near(await page.evaluate(() => STATE.mono.Qm), 25);

  const bad = '100 - - * Q';
  await open({ ...sd, set: { demand: bad, supply: '10 + Q' } });
  assert.equal(await page.locator('.curve-expr-inp[aria-invalid=true]').inputValue(), bad);
  assert.ok(await page.locator('#curve-list .f-why.is-bad').isVisible());
  assert.equal(await page.evaluate(() => evalCurve(STATE.S, 20)), 30);

  const markup = '<b data-formula-check>текст</b>';
  await open({ ...sd, set: { demand: markup, supply: '10 + Q' } });
  assert.equal(await page.locator('.curve-expr-inp.bad').inputValue(), markup);
  assert.equal(await page.locator('[data-formula-check]').count(), 0);
  // В «Итоговой функции» текст между $…$ проходит через HTML до набора KaTeX.
  assert.ok(await page.evaluate(text => {
    const box = document.createElement('div');
    box.innerHTML = ffMathHtml(text, null, '');
    return !box.querySelector('[data-formula-check]') && box.textContent === '$' + text + '$';
  }, markup));
  await open({ v: 1, model: 'ppf', set: { ppf: 'y = 80 - 2x', unknown: 'я'.repeat(200) } });
  near(await page.evaluate(() => evalPpf(10)), 60);

  const record = await saved();
  for (const invalid of [
    '#f=1j!', '#f=2jAAAA', fragment({ ...sd, v: 2 }), fragment({ ...sd, model: 'constructor' }),
    fragment({ ...sd, set: [] }), fragment({ ...sd, set: { extra: 'x'.repeat(201) } }),
    fragment({ ...sd, set: Object.fromEntries(Array.from({ length: 13 }, (_, i) => [i, 'x'])) }),
    fragment({ ...sd, view: { Qmax: -1, Pmax: 1 } }),
  ]) {
    await open(invalid, '?m=taxes');
    assert.match(await page.locator('#calc2-toast').textContent(), /Ссылка повреждена/);
    assert.equal(await page.evaluate(() => STATE.tax), 20);
    assert.equal(new URL(page.url()).hash, '');
    assert.equal(await saved(), record);
  }
  await open('#f=1jAA');
  assert.equal(await page.evaluate(() => STATE.sceneKey), 'sd');

  await page.setViewportSize({ width: 390, height: 844 });
  await open({ ...tax, set: { ...tax.set, side: 'buyer', kind: 'unit' } }, '?m=sd&from=7');
  assert.equal(await page.evaluate(() => STATE.taxSide), 'buyer');
  const back = await page.locator('#cv-back').boundingBox();
  assert.ok(back && back.height >= 44 && back.y >= 0 && back.y + back.height <= 844);
  assert.ok(back.x >= 0 && back.x + back.width <= 390);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= 390));
  assert.deepEqual(errors, []);
  console.log('formula_link_probe: пять моделей, история, ошибки и 390 px проверены');
} finally {
  await browser.close();
}
