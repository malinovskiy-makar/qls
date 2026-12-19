"""Снимки досок холста (claude/olymp_v2_20261219/mockups/*.dc.html) без среды Claude Design.

Доска — шаблон с {{путь}}, <sc-if>, <sc-for> и классом Component.renderVals(). Скрипт
подставляет тему (токены --o2-* из templates/_tokens_o2.html под короткими именами доски),
шапку-заглушку и логотипы из static/olympiads/logos, считает renderVals() в браузере и
разворачивает шаблон в обычную страницу. Обработчики onClick отбрасываются: снимок статичный.

Нужен запущенный сервер разработки (шрифты и логотипы берутся с него) и Python с playwright:
    python canvas_render.py --base http://127.0.0.1:8440 --out <папка> [--only Take]
Снимки: <out>/<Доска>[-вариант].<ширина>.<light|dark>.png
"""
import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
MOCK = ROOT / 'claude' / 'olymp_v2_20261219' / 'mockups'

# Варианты досок: props поверх значений по умолчанию из data-props.
VARIANTS = {
    'Main': [('', {})],
    'Olympiad': [('', {})],
    'Take': [('timed', {'timed': True, 'board': True}), ('free', {'timed': False, 'board': False})],
    'Result': [('', {})],
    'Calendar': [('', {})],
}

LOGO_FILES = {p.stem: p.name for p in (ROOT / 'static' / 'olympiads' / 'logos').iterdir()}


def theme_css(base):
    """Токены доски: --o2-x → --x, светлая и тёмная тема (класс .dark у .th)."""
    src = (ROOT / 'templates' / '_tokens_o2.html').read_text(encoding='utf-8')
    light = src.split('body.o2-body {', 1)[1].split('}', 1)[0]
    dark = src.split('[data-theme="dark"] body.o2-body {', 1)[1].split('}', 1)[0]

    def short(block):
        return ''.join(f'--{m[0]}:{m[1].strip()};'
                       for m in re.findall(r'--o2-([a-z0-9-]+)\s*:\s*([^;]+);', block))
    fonts = (ROOT / 'static' / 'olympiads' / 'o2.css').read_text(encoding='utf-8')
    faces = '\n'.join(re.findall(r'@font-face\{[^}]*\}', fonts)).replace(
        'url(../fonts/', f'url({base}/static/fonts/')
    return f"""{faces}
html,body{{margin:0}}
.th{{{short(light)}background:var(--bg);color:var(--tx);font-family:'Golos Text',system-ui,sans-serif;font-weight:500;line-height:1.45;min-height:100vh}}
.th.dark{{{short(dark)}}}
.th *,.th *::before,.th *::after{{box-sizing:border-box}}
.th a{{color:var(--link)}}
.h{{font-family:Unbounded,'Golos Text',sans-serif;font-weight:600;letter-spacing:-.01em;margin:0;color:var(--tx)}}
.btn{{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:44px;padding:0 18px;border-radius:12px;border:0;font:600 15px/1 'Golos Text',sans-serif;text-decoration:none;cursor:pointer;white-space:nowrap}}
.b-main{{background:var(--org);color:var(--on-org)!important}}
.b-sec{{background:var(--sf2);color:var(--tx)!important;box-shadow:inset 0 0 0 1px var(--ln)}}
.card{{background:var(--sf);border-radius:18px;box-shadow:var(--lift)}}
.tip{{position:relative}}
.nav{{background:var(--hd);color:#fff;height:60px;display:flex;align-items:center;gap:28px;padding:0 24px;font-size:15px}}
.nav b{{font-family:Unbounded,sans-serif;font-weight:600;font-size:17px}}
.nav span{{opacity:.75}}
"""


NAV = ('<div class="nav" aria-label="Шапка сайта (заглушка рендера)"><b>weconomics</b>'
       '<span>Каталог</span><span>Олимпиады</span><span>Высшая проба</span><span>Графики</span></div>')

RUNTIME = r"""
(() => {
  const ctx = window.__DC;
  class DCLogic { constructor(props){ this.props = props; this.state = {}; } setState(){} }
  const Component = new Function('DCLogic', ctx.script + '\nreturn Component;')(DCLogic);
  const vals = new Component(ctx.props).renderVals();
  const look = (expr, scope) => {
    expr = expr.trim();
    if (expr === 'true') return true; if (expr === 'false') return false;
    let v = scope; for (const k of expr.split('.')) { if (v == null) return undefined; v = v[k]; }
    return v;
  };
  const whole = /^\{\{([^}]*)\}\}$/;
  const fill = (s, scope) => s.replace(/\{\{([^}]*)\}\}/g, (_, e) => { const v = look(e, scope); return v == null ? '' : String(v); });
  const tpl = document.createElement('template');
  tpl.innerHTML = ctx.body
    .replace(/<sc-(if|for)\b/g, '<template data-sc="$1"').replace(/<\/sc-(if|for)>/g, '</template>');
  const out = document.createDocumentFragment();
  const walk = (src, dst, scope) => {
    for (const n of src.childNodes) {
      if (n.nodeType === 3) { dst.appendChild(document.createTextNode(fill(n.data, scope))); continue; }
      if (n.nodeType !== 1) continue;
      if (n.tagName === 'TEMPLATE' && n.dataset.sc) {
        const kind = n.dataset.sc;
        if (kind === 'if') {
          const m = (n.getAttribute('value') || '').match(whole);
          if (m && look(m[1], scope)) walk(n.content, dst, scope);
        } else {
          const m = (n.getAttribute('list') || '').match(whole);
          const list = (m && look(m[1], scope)) || [];
          const as = n.getAttribute('as') || 'item';
          for (const item of list) walk(n.content, dst, Object.assign({}, scope, { [as]: item }));
        }
        continue;
      }
      const el = document.createElementNS(n.namespaceURI, n.tagName.toLowerCase());
      for (const a of n.attributes) {
        if (/^on[A-Z]/.test(a.name) || /^on[a-z]+$/.test(a.name)) continue;
        if (a.name.startsWith('hint-')) continue;
        let name = a.name, val = fill(a.value, scope);
        if (name === 'defaultvalue') { if (el.tagName === 'TEXTAREA') { el.textContent = val; continue; } name = 'value'; }
        if (name === 'classname') name = 'class';
        try { el.setAttribute(name, val); } catch (e) {}
      }
      walk(n.tagName === 'TEMPLATE' ? n.content : n, el, scope);
      dst.appendChild(el);
    }
  };
  walk(tpl.content, out, vals);
  document.body.appendChild(out);
})();
"""


def board_page(name, props, base):
    src = (MOCK / f'{name}.dc.html').read_text(encoding='utf-8')
    assets = {k: f'{base}/static/olympiads/logos/{LOGO_FILES[k]}'
              for k in json.loads((MOCK / 'assets.json').read_text(encoding='utf-8'))
              if k in LOGO_FILES}
    # белые варианты логотипов на тёмной плашке — тот же файл (своих белых в static нет)
    for k in ('vseros-econ-white', 'rea-white'):
        assets.setdefault(k, assets.get(k.replace('-white', ''), ''))
    assets.setdefault('vseros', assets.get('vseros-econ', ''))
    script = src.split('data-dc-script', 1)[1].split('>', 1)[1].rsplit('</script>', 1)[0]
    script = (script.replace('%%ASSETS%%', json.dumps(assets))
              .replace('%%SLUG%%', 'vseros').replace('%%TITLE%%', 'ВсОШ'))
    defaults = json.loads(re.search(r"data-props='([^']*)'", src)[1].replace('%%HEIGHT%%', '3000'))
    p = {k: v['default'] for k, v in defaults.items() if not k.startswith('$')}
    p.update(props)
    helmet = src.split('<helmet>', 1)[1].split('</helmet>', 1)[0]
    helmet = re.sub(r'<link[^>]+fonts\.g[^>]*>', '', helmet).replace('%%THEME%%', theme_css(base))
    body = src.split('</helmet>', 1)[1].split('</x-dc>', 1)[0].replace('%%NAV%%', NAV)
    html = f'<!doctype html><html lang="ru"><head><meta charset="utf-8">{helmet}</head><body></body></html>'
    return html, {'script': script, 'body': body, 'props': p}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:8440')
    ap.add_argument('--out', required=True)
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--widths', nargs='*', type=int, default=[1280, 390])
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        for name, variants in VARIANTS.items():
            if a.only and name not in a.only:
                continue
            for tag, props in variants:
                for theme in ('light', 'dark'):
                    html, ctx = board_page(name, dict(props, dark=theme == 'dark'), a.base)
                    for w in a.widths:
                        page = br.new_page(viewport={'width': w, 'height': 900})
                        errors = []
                        page.on('pageerror', lambda e: errors.append(str(e)))
                        page.goto(f'{a.base}/static/olympiads/o2.css')  # своё происхождение для шрифтов
                        page.set_content(html)
                        page.evaluate('c => { window.__DC = c; }', ctx)
                        page.add_script_tag(content=RUNTIME)
                        page.evaluate('document.fonts.ready')
                        page.wait_for_timeout(300)
                        fn = out / f"{name}{'-' + tag if tag else ''}.{w}.{theme}.png"
                        page.screenshot(path=str(fn), full_page=True)
                        print(fn.name, 'ошибки: ' + '; '.join(errors) if errors else '')
                        page.close()
        br.close()


if __name__ == '__main__':
    main()
