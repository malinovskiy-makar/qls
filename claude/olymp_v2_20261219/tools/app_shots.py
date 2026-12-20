"""Снимки нового вида раздела «Олимпиады» на локальном сервере (OLYMPIADS_V2=1).

    python app_shots.py --base http://127.0.0.1:8440 --login-file <файл логин:пароль> \
        --out <папка> [--only take-672 main ...] [--widths 1280 390]

Перед снимками тура скрипт сам начинает попытку (POST start/ с timer=1|0), если её нет.
Кроме снимка пишет рядом <имя>.json: вылезания за край, узлы условия в колонке
навигации, вложенные формы и ошибки консоли.
"""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

# имя → (адрес, старт тура: None | (slug, pk, timer))
PAGES = {
    'main': ('/olympiads/', None),
    'vseros': ('/olympiads/vseros/', None),
    'vp': ('/olympiads/vp/', None),
    'mosh': ('/olympiads/mosh/', None),
    'calendar': ('/olympiads/calendar/', None),
    'take-672-timed': ('/olympiads/vseros/variant/672/take/', ('vseros', 672, '1')),
    'take-671-free': ('/olympiads/vseros/variant/671/take/', ('vseros', 671, '0')),
    'take-559-final': ('/olympiads/vseros/variant/559/take/', ('vseros', 559, '0')),
    'take-312-mosh': ('/olympiads/mosh/variant/312/take/', ('mosh', 312, '1')),
    'take-437-vp': ('/olympiads/vp/variant/437/take/', ('vp', 437, '0')),
    'result-672': ('/olympiads/vseros/variant/672/result/', None),
    'result-671': ('/olympiads/vseros/variant/671/result/', None),
}

PROBE = r"""
() => {
  const W = document.documentElement.clientWidth, out = {docW: document.documentElement.scrollWidth, W,
    outside: [], navOverlap: [], nestedForms: 0};
  const name = el => `<${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${typeof el.className === 'string' && el.className ? '.' + el.className.trim().split(/\s+/).slice(0,2).join('.') : ''}> «${(el.innerText||'').trim().replace(/\s+/g,' ').slice(0,50)}»`;
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    let sc = false; for (let e = el.parentElement; e; e = e.parentElement) { const o = getComputedStyle(e).overflowX; if (o === 'auto' || o === 'scroll' || o === 'hidden') { sc = true; break; } }
    if (!sc && (r.right > W + 1 || r.left < -1)) out.outside.push(name(el));
  }
  const nav = document.querySelector('#qnav');
  if (nav) {
    const nr = nav.getBoundingClientRect();
    for (const el of document.querySelectorAll('#exam-form *')) {
      if (nav.contains(el) || el.contains(nav)) continue;
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      if (r.left < nr.right - 1 && r.right > nr.left + 1 && r.top < nr.bottom - 1 && r.bottom > nr.top + 1) out.navOverlap.push(name(el));
    }
  }
  const f = document.querySelector('#exam-form'); if (f) out.nestedForms = f.querySelectorAll('form').length;
  out.outside = out.outside.slice(0, 20); out.navOverlap = out.navOverlap.slice(0, 20);
  return out;
}
"""


def login(page, base, cred):
    user, pw = cred.split(':', 1)
    page.goto(base + '/login/')
    page.fill('input[name=username]', user)
    page.fill('input[name=password]', pw)
    page.click('form [type=submit]')
    page.wait_for_load_state('networkidle')


def ensure_attempt(page, base, slug, pk, timer):
    page.goto(f'{base}/olympiads/{slug}/variant/{pk}/take/')
    if '/take/' in page.url and page.locator('#exam-form').count():
        return
    page.goto(f'{base}/olympiads/{slug}/variant/{pk}/')
    page.evaluate("""async ([url, timer]) => {
      const t = document.cookie.split('; ').find(c => c.startsWith('csrftoken=')).split('=')[1];
      await fetch(url, {method: 'POST', headers: {'X-CSRFToken': t, 'Content-Type': 'application/x-www-form-urlencoded'},
        body: 'timer=' + timer, credentials: 'same-origin'});
    }""", [f'{base}/olympiads/{slug}/variant/{pk}/start/', timer])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:8440')
    ap.add_argument('--login-file', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--widths', nargs='*', type=int, default=[1280, 390])
    ap.add_argument('--themes', nargs='*', default=['light', 'dark'])
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cred = Path(a.login_file).read_text(encoding='utf-8').strip()
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context()
        # окно cookie закрывает пол-экрана снимка: «только необходимые», как выбрал бы человек
        host = a.base.split('//', 1)[1].split(':')[0]
        ctx.add_cookies([{'name': 'weco_consent', 'value': 'necessary', 'domain': host, 'path': '/'}])
        page = ctx.new_page()
        errs = []
        page.on('console', lambda m: errs.append(m.text) if m.type == 'error' else None)
        login(page, a.base, cred)
        for name, (url, start) in PAGES.items():
            if a.only and name not in a.only:
                continue
            if start:
                ensure_attempt(page, a.base, *start)
            for theme in a.themes:
                page.evaluate(f"localStorage.setItem('theme', '{theme}')")
                for w in a.widths:
                    page.set_viewport_size({'width': w, 'height': 900})
                    errs.clear()
                    page.goto(a.base + url)
                    page.wait_for_load_state('networkidle')
                    page.evaluate('document.fonts.ready')
                    page.wait_for_timeout(400)
                    rep = page.evaluate(PROBE)
                    rep['console'] = list(errs[:10])
                    rep['url'] = page.url
                    stem = f'{name}.{w}.{theme}'
                    page.screenshot(path=str(out / f'{stem}.png'), full_page=True)
                    (out / f'{stem}.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
                    print(stem, 'за краем', len(rep['outside']), 'в навигации', len(rep['navOverlap']),
                          'форм', rep['nestedForms'], 'консоль', len(errs))
        br.close()


if __name__ == '__main__':
    main()
