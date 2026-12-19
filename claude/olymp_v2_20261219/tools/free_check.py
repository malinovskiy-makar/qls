"""Режим «Без времени» с настоящей ИИ-проверкой: задание текстом и задание фото.

    python free_check.py --base B --login-file F --out DIR --slug vseros --pk 671 \
        --text-item 4.1 --text-file T.txt --photo-item 4.2 --photo IMG
Пишет снимки сданных карточек и flow-free.json (статус, балл, подпись ИИ).
"""
import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from app_shots import ensure_attempt, login
from take_flow import item_id


def submit(page, pid):
    btn = page.locator(f'#item-{pid} [data-item-submit]')
    t = time.time()
    with page.expect_navigation(timeout=240000):
        btn.click()
    return round(time.time() - t, 1)


def card_info(page, pid):
    card = page.locator(f'#item-{pid}')
    card.scroll_into_view_if_needed()
    return card.inner_text()[:1500]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:8440')
    ap.add_argument('--login-file', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--slug', default='vseros')
    ap.add_argument('--pk', type=int, default=671)
    ap.add_argument('--text-item', default='4.1')
    ap.add_argument('--text-file', required=True)
    ap.add_argument('--photo-item', default='4.2')
    ap.add_argument('--photo', required=True)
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
        ensure_attempt(page, a.base, a.slug, a.pk, '0')
        page.goto(f'{a.base}/olympiads/{a.slug}/variant/{a.pk}/take/')
        tid = item_id(page, a.text_item)
        area = page.locator(f'#item-{tid} textarea.answer-text')
        area.fill(Path(a.text_file).read_text(encoding='utf-8'))
        area.dispatch_event('focusout')
        page.wait_for_timeout(1500)
        rep['text_seconds'] = submit(page, tid)
        rep['text_card'] = card_info(page, tid)
        page.locator(f'#item-{tid}').screenshot(path=str(out / 'free-text.png'))
        pid = item_id(page, a.photo_item)
        with page.expect_navigation():
            page.locator(f'#item-{pid} .o2-tile:not(.om-phone-only) input[data-upload]').set_input_files(a.photo)
        rep['photo_seconds'] = submit(page, pid)
        rep['photo_card'] = card_info(page, pid)
        page.locator(f'#item-{pid}').screenshot(path=str(out / 'free-photo.png'))
        (out / 'flow-free.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
        print('текст, с:', rep['text_seconds'], 'фото, с:', rep['photo_seconds'])
        br.close()


if __name__ == '__main__':
    main()
