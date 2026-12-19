"""Страница сравнения «холст | до | после» по снимкам shots/{canvas,before,after}.

    python compare_page.py            # пишет ../compare/index.html и сжатые копии в ../compare/img/
Снимки сжимаются в JPEG (ширина 1280 → 760, 390 → 390), чтобы страница открывалась быстро.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / 'shots'
OUT = ROOT / 'compare'

# (заголовок, доска холста или None, снимок «до», снимок «после», что поменяли)
SCREENS = [
    ('Главная раздела', 'Main', 'main', 'main',
     'Без правок вёрстки. Уровни Перечня и даты — в списке на согласование.'),
    ('Страница олимпиады: ВсОШ', 'Olympiad', 'vseros', 'vseros',
     'Сноска под проходными: доля от максимума и смена шкалы (по 2023 из 200, с 2024 из 100).'),
    ('Тур на время: ВсОШ рег. 2025/26, 10 кл.', 'Take-timed', 'take-672-timed', 'take-672-timed',
     'Части тура, сетка номеров по частям, номер вместо «Задание N», поле ответа у числовых тестов, '
     'плитки «Фото или PDF / С телефона / Решить на холсте», QR по клику.'),
    ('Без времени: ВсОШ рег. 2025/26, 11 кл.', 'Take-free', 'take-671-free', 'take-671-free',
     'То же, плюс оценка ИИ после «Сдать задание» и «Оспорить оценку».'),
    ('Результат тура', 'Result', 'result-673', 'result-672',
     'Новый экран по доске: название этапа, фраза про проходной, шкала с подписями, части, '
     'плитки состояний, «Ваш ответ / Верный», фильтры, «Подтянуть темы».'),
    ('Календарь', 'Calendar', 'calendar', 'calendar',
     'Колонка 880, панель «Мои олимпиады» чипами, даты шрифтом заголовков, оранжевые пометки, '
     'прошедшие этапы свёрнуты; МОШ 14 фев и ВП 5 фев больше не теряются.'),
    ('Заключительный ВсОШ (без доски)', None, 'take-559-final', 'take-559-final', ''),
    ('МОШ отборочный, тесты (без доски)', None, 'take-312-mosh', 'take-312-mosh', ''),
    ('Высшая проба, заключительный (без доски)', None, 'take-437-vp', 'take-437-vp', ''),
]


def squeeze(src, dst, width):
    if not src.exists():
        return False
    im = Image.open(src).convert('RGB')
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, 'JPEG', quality=72, optimize=True)
    return True


def main():
    img = OUT / 'img'
    blocks = []
    for title, board, before, after, note in SCREENS:
        figs = []
        for w in (1280, 390):
            for theme in ('light', 'dark'):
                cols = []
                for label, folder, name in (('Холст', 'canvas', board), ('До', 'before', before),
                                            ('После', 'after', after)):
                    if name is None:
                        cols.append(f'<div class="col"><h4>{label}</h4><p class="none">Доски нет</p></div>')
                        continue
                    stem = f'{name}.{w}.{theme}'
                    rel = f'img/{folder}/{stem}.jpg'
                    ok = squeeze(SHOTS / folder / f'{stem}.png', OUT / rel, 760 if w == 1280 else 390)
                    cols.append(f'<div class="col"><h4>{label}</h4>'
                                + (f'<a href="{rel}" target="_blank"><img loading="lazy" src="{rel}" alt="{label}: {title}"></a>'
                                   if ok else '<p class="none">Снимка нет</p>') + '</div>')
                figs.append(f'<div class="set" data-w="{w}" data-t="{theme}"><div class="cols w{w}">'
                            + ''.join(cols) + '</div></div>')
        blocks.append(f'<section><h2>{title}</h2>' + (f'<p class="note">{note}</p>' if note else '')
                      + ''.join(figs) + '</section>')
    flows = []
    for name, cap in (('flow/free-text.png', 'Без времени: задание 4.1 текстом, ИИ 20 из 20'),
                      ('flow/free-photo.png', 'Без времени: задание 4.2 фото, ИИ прочитал лист, 20 из 20'),
                      ('result-672-row42.1280.light.png', 'Результат: разбор ИИ по заданию 4.2 и «Оспорить оценку»'),
                      ('flow/flow-qr.png', 'Кнопка «С телефона» показывает QR'),
                      ('flow/flow-board.png', 'Холст для решения открыт'),
                      ('flow/flow-full.png', 'Листы у трёх заданий, сетка номеров не перекрыта')):
        rel = 'img/flow/' + name.replace('/', '_').replace('.png', '.jpg')
        if squeeze(SHOTS / 'after' / name, OUT / rel, 760):
            flows.append(f'<figure><a href="{rel}" target="_blank"><img loading="lazy" src="{rel}" alt="{cap}"></a>'
                         f'<figcaption>{cap}</figcaption></figure>')
    html = TEMPLATE.replace('%BLOCKS%', ''.join(blocks)).replace('%FLOWS%', ''.join(flows))
    (OUT / 'index.html').write_text(html, encoding='utf-8')
    print(OUT / 'index.html')


TEMPLATE = '''<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Олимпиады v2: холст, до, после</title>
<meta name="claude:search" content="Сравнение экранов раздела «Олимпиады»: макет, снимок до правок и после, по шесть экранов. Переключатели ширины (компьютер или телефон) и темы (светлая или тёмная). Внизу снимки проверки решений искусственным интеллектом.">
<style>
:root{--bg:#f6f7f9;--card:#fff;--tx:#14141f;--tx2:#5b6070;--ln:#e3e6eb;--acc:#0078bf}
@media (prefers-color-scheme:dark){:root{--bg:#121318;--card:#1b1d24;--tx:#eceef3;--tx2:#9aa0ad;--ln:#2c2f38;--acc:#4fa8e0}}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--tx)}
header{position:sticky;top:0;z-index:2;display:flex;flex-wrap:wrap;gap:12px;align-items:center;padding:12px 20px;background:var(--card);border-bottom:1px solid var(--ln)}
header h1{font-size:18px;margin:0 12px 0 0}
.seg{display:inline-flex;gap:2px;padding:3px;border-radius:10px;background:var(--bg)}
.seg button{border:0;padding:6px 12px;border-radius:8px;background:none;color:var(--tx2);font:inherit;cursor:pointer}
.seg button[aria-pressed=true]{background:var(--card);color:var(--tx);font-weight:600;box-shadow:0 1px 2px rgba(0,0,0,.12)}
main{max-width:2400px;margin:0 auto;padding:8px 20px 60px}
section{margin-top:28px}h2{font-size:20px;margin:0 0 4px}.note{margin:0 0 12px;color:var(--tx2);max-width:900px}
.cols{display:grid;gap:14px;align-items:start}.cols.w1280{grid-template-columns:repeat(3,minmax(0,1fr))}.cols.w390{grid-template-columns:repeat(3,390px)}
.col{background:var(--card);border:1px solid var(--ln);border-radius:12px;padding:10px;max-height:1400px;overflow:auto}
.col h4{margin:0 0 8px;font-size:13px;color:var(--tx2);text-transform:uppercase;letter-spacing:.04em}
.col img{display:block;width:100%;height:auto;border-radius:6px}.none{color:var(--tx2);margin:20px 0}
.set{display:none}.set.on{display:block}
.flows{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:14px}
figure{margin:0;background:var(--card);border:1px solid var(--ln);border-radius:12px;padding:10px}
figure img{width:100%;height:auto;display:block;border-radius:6px}figcaption{margin-top:8px;color:var(--tx2);font-size:14px}
</style></head><body>
<header><h1>Олимпиады v2: холст, до, после</h1>
<div class="seg" data-k="w"><button aria-pressed="true" data-v="1280">Компьютер 1280</button><button aria-pressed="false" data-v="390">Телефон 390</button></div>
<div class="seg" data-k="t"><button aria-pressed="true" data-v="light">Светлая</button><button aria-pressed="false" data-v="dark">Тёмная</button></div>
</header>
<main>%BLOCKS%<section><h2>Проходы с настоящим ИИ (GLM)</h2><div class="flows">%FLOWS%</div></section></main>
<script>
var st={w:'1280',t:'light'};
function apply(){document.querySelectorAll('.set').forEach(function(s){s.classList.toggle('on',s.dataset.w===st.w&&s.dataset.t===st.t);});}
document.querySelectorAll('.seg').forEach(function(g){g.addEventListener('click',function(e){var b=e.target.closest('button');if(!b)return;
st[g.dataset.k]=b.dataset.v;g.querySelectorAll('button').forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false');});apply();});});
apply();
</script></body></html>'''

if __name__ == '__main__':
    main()
