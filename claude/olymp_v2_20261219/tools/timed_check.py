"""Режим «На время» с настоящей ИИ-проверкой: несколько ответов теста, «Сдать тур»,
очередь «Проверено N из M» на странице результата, итоговые баллы по заданиям.

    python timed_check.py --login-file F --out DIR [--slug vseros --pk 672]
Листы к заданиям 4.x кладёт take_flow.py заранее. Пишет снимки result-queue.png
(очередь сразу после сдачи), result-done.png (после проверки) и flow-timed.json.
"""
import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from app_shots import ensure_attempt, login


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:8440')
    ap.add_argument('--login-file', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--slug', default='vseros')
    ap.add_argument('--pk', type=int, default=672)
    ap.add_argument('--answers', type=int, default=6, help='сколько тестовых заданий отметить')
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rep = {}
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context(viewport={'width': 1280, 'height': 900})
        host = a.base.split('//', 1)[1].split(':')[0]
        ctx.add_cookies([{'name': 'weco_consent', 'value': 'necessary', 'domain': host, 'path': '/'}])
        page = ctx.new_page()
        page.set_default_timeout(240000)
        page.on('dialog', lambda d: (_ for _ in ()).throw(SystemExit('нативное окно: ' + d.message)))
        login(page, a.base, Path(a.login_file).read_text(encoding='utf-8').strip())
        ensure_attempt(page, a.base, a.slug, a.pk, '1')
        page.goto(f'{a.base}/olympiads/{a.slug}/variant/{a.pk}/take/')
        # Первый вариант у первых N тестовых заданий с одним ответом.
        # Клик по букве варианта, как у человека: первый вариант у первых N тестов.
        opts = page.locator('#exam-form .om-opts')
        for i in range(min(a.answers, opts.count())):
            opts.nth(i).locator('.om-opt').first.click()
        page.wait_for_timeout(2500)  # автосохранение
        rep['answered_label'] = page.locator('#answered-count').inner_text()
        page.locator('#finish-btn').click()
        page.locator('#om-dlg[open]').wait_for()
        rep['dialog'] = page.locator('#om-dlg').inner_text()[:600]
        t = time.time()
        with page.expect_navigation():
            page.locator('#om-dlg [data-dlg-ok]').click()
        rep['result_url'] = page.url
        page.screenshot(path=str(out / 'result-queue.png'), full_page=False)
        rep['queue_text'] = page.locator('main').inner_text()[:800]
        # Ждём, пока очередь дойдёт до конца (страница опрашивает check-next/ сама).
        deadline = time.time() + 480
        while time.time() < deadline:
            txt = page.locator('main').inner_text()
            if 'Проверено' not in txt or 'из' not in txt.split('Проверено', 1)[1][:20]:
                break
            m = txt.split('Проверено', 1)[1][:20]
            nums = [int(x) for x in m.replace('\u00a0', ' ').split() if x.isdigit()]
            if len(nums) >= 2 and nums[0] >= nums[1]:
                break
            page.wait_for_timeout(3000)
        page.wait_for_timeout(2000)
        rep['check_seconds'] = round(time.time() - t, 1)
        page.reload()
        page.screenshot(path=str(out / 'result-done.png'), full_page=True)
        rep['done_text'] = page.locator('main').inner_text()[:3000]
        (out / 'flow-timed.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
        print('проверка, с:', rep['check_seconds'], page.url)
        br.close()


if __name__ == '__main__':
    main()
