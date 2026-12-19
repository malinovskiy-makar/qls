"""Сценарий экрана тура: QR по плитке «С телефона», холст листом, фото к нескольким
заданиям, затем замер «ничего не в колонке навигации» и «нет вложенных форм».

    python take_flow.py --base http://127.0.0.1:8440 --login-file F --out DIR \
        --slug vseros --pk 672 --sheet-img IMG [--items 4.1 4.2 4.3]
Падает при нативном окне (alert/confirm) — их на экране тура быть не должно.
"""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

from app_shots import ensure_attempt, PROBE, login


def item_id(page, number):
    return page.eval_on_selector(f'#qnav a[data-number="{number}"]', 'a => a.dataset.item')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:8440')
    ap.add_argument('--login-file', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--slug', default='vseros')
    ap.add_argument('--pk', type=int, default=672)
    ap.add_argument('--sheet-img', required=True)
    ap.add_argument('--items', nargs='*', default=['4.1', '4.2', '4.3'])
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    url = f'{a.base}/olympiads/{a.slug}/variant/{a.pk}/take/'
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context(viewport={'width': 1280, 'height': 900})
        host = a.base.split('//', 1)[1].split(':')[0]
        ctx.add_cookies([{'name': 'weco_consent', 'value': 'necessary', 'domain': host, 'path': '/'}])
        page = ctx.new_page()

        def no_dialog(d):
            raise SystemExit('нативное окно: ' + d.message)
        page.on('dialog', no_dialog)
        login(page, a.base, Path(a.login_file).read_text(encoding='utf-8').strip())
        ensure_attempt(page, a.base, a.slug, a.pk, '1')
        page.goto(url)
        first = item_id(page, a.items[0])
        card = page.locator(f'#item-{first}')
        # 1. QR по плитке
        card.locator('.o2-tile--phone').click()
        qr = card.locator('.o2-qrpanel [data-qr] svg')
        print('QR виден:', qr.is_visible())
        card.screenshot(path=str(out / 'flow-qr.png'))
        # 2. холст: открыть, нарисовать, добавить листом
        card.locator('.o2-tile--board').click()
        cv = card.locator('canvas.o2-board__cv')
        print('холст виден:', cv.is_visible())
        cv.evaluate("e => e.scrollIntoView({block: 'center'})")
        page.wait_for_timeout(200)
        box = cv.bounding_box()
        page.mouse.move(box['x'] + 60, box['y'] + 40)
        page.mouse.down()
        for i in range(1, 30):
            page.mouse.move(box['x'] + 60 + i * 12, box['y'] + 40 + i * 7)
        page.mouse.up()
        page.mouse.move(box['x'] + 80, box['y'] + 300)
        page.mouse.down()
        page.mouse.move(box['x'] + 500, box['y'] + 300, steps=12)
        page.mouse.up()
        card.screenshot(path=str(out / 'flow-board.png'))
        with page.expect_navigation():
            card.locator('[data-act="send"]').click()
        n = page.locator(f'#item-{first} .om-sheet--real').count()
        print('листов у', a.items[0], 'после холста:', n)
        # 3. фото к остальным заданиям
        for num in a.items[1:]:
            pid = item_id(page, num)
            inp = page.locator(f'#item-{pid} .o2-tile:not(.om-phone-only) input[data-upload]')
            with page.expect_navigation():
                inp.set_input_files(a.sheet_img)
            print('листов у', num, ':', page.locator(f'#item-{pid} .om-sheet--real').count())
        page.wait_for_timeout(500)
        rep = page.evaluate(PROBE)
        print('за краем', len(rep['outside']), 'в колонке навигации', len(rep['navOverlap']),
              'вложенных форм', rep['nestedForms'])
        (out / 'flow.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
        page.screenshot(path=str(out / 'flow-full.png'), full_page=True)
        # прокрутка: липкая навигация рядом с заданиями с листами
        page.locator(f'#item-{item_id(page, a.items[-1])}').scroll_into_view_if_needed()
        page.screenshot(path=str(out / 'flow-view.png'))
        br.close()


if __name__ == '__main__':
    main()
