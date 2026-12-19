# -*- coding: utf-8 -*-
"""Палитра редизайна 19.12.2026: карта, контраст, предпросмотр, применение.

Зачем. Перекраска всего сайта — это прежде всего смена ЗНАЧЕНИЙ токенов в
`templates/_tokens.html`: их читают каталог, «Стол», олимпиады, кабинеты,
игра, ВП, вход. Здесь одна карта «старый токен -> новое значение»
(`palette_v2.json` рядом) и четыре действия над ней:

    python scripts/redesign/palette.py map        # таблица «было -> станет» (markdown)
    python scripts/redesign/palette.py contrast   # пары текст/фон новой палитры, код 1 при провале
    python scripts/redesign/palette.py contrast --source current   # то же для нынешних токенов
    python scripts/redesign/palette.py preview-css > /tmp/v2.css   # накладка для снимков «как будет»
    python scripts/redesign/palette.py apply      # сухой прогон: что поменяется в _tokens.html
    python scripts/redesign/palette.py apply --write   # ПРИМЕНИТЬ (только по «да» владельца)

⚠️ `apply --write` — это и есть перекраска. Запускать после выкатки олимпиад,
вливания веток главной/каталога/шапки и отдельного «да» владельца
(docs/REDESIGN_PALETTE.md, шаг 3). До того — только сухой прогон.

Математика контраста — общая с тестами (`problems/tests/color_utils.py`),
своей копии формулы здесь нет.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from problems.tests import color_utils as cu  # noqa: E402

TOKENS_FILE = ROOT / "templates" / "_tokens.html"
V2_FILE = Path(__file__).resolve().parent / "palette_v2.json"

# Пары, которые обязаны читаться. (текст, фон, порог, подложка-для-прозрачного фона)
# Порог 4.5 — обычный текст, 3.0 — крупный текст и значки/рамки (WCAG 1.4.3, 1.4.11).
# Фон из семейства -tint полупрозрачный: сначала кладём его на --surface.
PAIRS = [
    # основной текст на всех поверхностях
    *[(t, b, 4.5, None) for t in ("--text", "--text2", "--text3")
      for b in ("--bg", "--surface", "--surface-2", "--surface-info", "--surface-tool")],
    # синий текстом и ссылки
    ("--accent-ink", "--bg", 4.5, None),
    ("--accent-ink", "--surface", 4.5, None),
    ("--accent-ink", "--surface-2", 4.5, None),
    ("--accent-ink", "--accent-tint", 4.5, "--surface"),
    ("--accent", "--bg", 3.0, None),            # полосы, значки, рамка выбранного
    ("--focus", "--bg", 3.0, None),
    # сплошные заливки и надписи на них
    ("--on-accent", "--accent", 4.5, None),
    ("--act-ink-solid", "--accent", 4.5, None),
    ("--on-btn", "--btn-bg", 4.5, None),
    ("--on-btn", "--btn-bg-hover", 4.5, None),
    ("--brand-amber-ink", "--brand-amber", 4.5, None),
    ("--brand-amber-ink", "--brand-amber-hover", 4.5, None),
    ("--brand-amber-text", "--bg", 4.5, None),
    ("--brand-amber-text", "--surface", 4.5, None),
    ("--on-error", "--error", 4.5, None),
    ("--on-green", "--green", 4.5, None),
    ("--on-skip", "--skip", 4.5, None),
    # шапка
    ("--nav-accent", "--nav-bg", 4.5, None),
    # чипы и сигналы на своих подложках
    ("--chip-text", "--chip-bg", 4.5, "--surface"),
    ("--amber-ink", "--amber-tint", 4.5, "--surface"),
    ("--green-ink", "--green-tint", 4.5, "--surface"),
    ("--error-ink", "--error-tint", 4.5, "--surface"),
    ("--pending", "--pending-tint", 4.5, "--surface"),
    ("--amber", "--surface", 4.5, None),
    ("--green", "--surface", 4.5, None),
    ("--error", "--surface", 4.5, None),
    ("--pending", "--surface", 4.5, None),
]

# Токены, у которых значение — не цвет (числа, шрифты, тени, размеры).
NON_COLOR = re.compile(r"^--(r|r-|line|stripe|t|t-|w-|fs-|lh-|fw-|font-|act-a|bg-pattern|shadow|sb$|panel$)")


# ── Чтение ───────────────────────────────────────────────────────────────
def _block(text: str, selector: str) -> str:
    """Тело первого правила с данным селектором (без вложенных скобок)."""
    at = text.index(selector + " {")
    start = text.index("{", at) + 1
    return text[start:text.index("\n}", start)]


def _decls(body: str) -> dict[str, str]:
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", body)}


def load_current() -> dict[str, dict[str, str]]:
    text = TOKENS_FILE.read_text(encoding="utf-8")
    light = _decls(_block(text, ":root"))
    dark = _decls(_block(text, '[data-theme="dark"]'))
    return {"light": light, "dark": {**light, **dark}, "dark_own": dark}


def load_v2() -> dict:
    return json.loads(V2_FILE.read_text(encoding="utf-8"))


def v2_themes(v2: dict | None = None) -> dict[str, dict[str, str]]:
    v2 = v2 or load_v2()
    light = {k: e["light"] for k, e in v2["tokens"].items()}
    dark = {**light, **{k: e["dark"] for k, e in v2["tokens"].items() if e["dark"]}}
    return {"light": light, "dark": dark}


def color_tokens(names) -> list[str]:
    return [n for n in names if not NON_COLOR.match(n)]


# ── Контраст ─────────────────────────────────────────────────────────────
def _resolve(theme: dict[str, str], name: str) -> str:
    value = theme[name]
    seen = 0
    while value.startswith("var(") and seen < 5:
        value = theme[value[4:-1].split(",")[0].strip()]
        seen += 1
    return value


def check_pairs(theme: dict[str, str]) -> list[dict]:
    """Каждая пара → ratio. Пропущенные токены отмечаются, а не роняют проверку."""
    rows = []
    for fg, bg, need, under in PAIRS:
        if fg not in theme or bg not in theme or (under and under not in theme):
            rows.append({"fg": fg, "bg": bg, "need": need, "ratio": None, "ok": False,
                         "why": "нет токена"})
            continue
        base = _resolve(theme, under) if under else None
        back = _resolve(theme, bg)
        back = cu.flatten(back, base or _resolve(theme, "--surface"))
        front = cu.flatten(_resolve(theme, fg), back)
        ratio = cu.ratio(front, back)
        rows.append({"fg": fg, "bg": bg, "need": need, "ratio": round(ratio, 2),
                     "ok": ratio >= need, "why": ""})
    return rows


# ── Действия ─────────────────────────────────────────────────────────────
def cmd_map(_args) -> int:
    cur, v2 = load_current(), load_v2()
    print("| Токен | Светлая: было → станет | Тёмная: было → станет | Откуда | Заметка |")
    print("|---|---|---|---|---|")
    for name, e in v2["tokens"].items():
        old_l = " ".join(cur["light"].get(name, "—").split())
        old_d = cur["dark_own"].get(name, "") or "(как светлая)"
        new_d = e["dark"] or "(как светлая)"
        mark = " **новый**" if e.get("new") else ""
        same_l = "" if old_l != e["light"] else " (=)"
        print(f"| `{name}`{mark} | `{old_l}` → `{e['light']}`{same_l} | `{old_d}` → `{new_d}` "
              f"| {e['src']} | {e.get('note', '')} |")
    missing = [n for n in color_tokens(cur["light"]) if n not in v2["tokens"]]
    if missing:
        print("\n⚠️ Токены _tokens.html без строки в карте: " + ", ".join(missing))
    return 0


def cmd_contrast(args) -> int:
    themes = v2_themes() if args.source == "v2" else load_current()
    bad = 0
    for name in ("light", "dark"):
        print(f"\n## {args.source}, тема {name}\n")
        print("| Текст | Фон | Порог | Контраст | |")
        print("|---|---|---:|---:|---|")
        for r in check_pairs(themes[name]):
            mark = "✓" if r["ok"] else "✗ " + r["why"]
            bad += not r["ok"]
            ratio = "—" if r["ratio"] is None else f"{r['ratio']:.2f}"
            print(f"| `{r['fg']}` | `{r['bg']}` | {r['need']} | {ratio} | {mark} |")
    print(f"\nпровалов: {bad}")
    return 1 if bad else 0


FONT_FACES = """\
/* ── GOLOS TEXT и UNBOUNDED (редизайн 19.12.2026) ─────────────────────
   Golos Text — весь текст интерфейса, вес 500 (по плотности как прежний
   Montserrat 400). Unbounded 600 — заголовки, крупные цифры, названия
   карточек (`--font-display`). Оба переменные и обрезаны на два набора:
   кириллица и латиница, браузер качает только нужный по unicode-range.
   Лицензия SIL OFL: static/fonts/LICENSE.txt. `swap` — по той же причине,
   что и раньше: на медленной сети условие задачи видно сразу. */
@font-face{font-family:'Unbounded';font-style:normal;font-weight:500 600;font-display:swap;src:url("{% static 'fonts/unbounded-cyr.woff2' %}") format('woff2');unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:'Unbounded';font-style:normal;font-weight:500 600;font-display:swap;src:url("{% static 'fonts/unbounded-lat.woff2' %}") format('woff2');unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
@font-face{font-family:'Golos Text';font-style:normal;font-weight:400 600;font-display:swap;src:url("{% static 'fonts/golos-cyr.woff2' %}") format('woff2');unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:'Golos Text';font-style:normal;font-weight:400 600;font-display:swap;src:url("{% static 'fonts/golos-lat.woff2' %}") format('woff2');unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
"""

# Что шрифты меняют за пределами переменных: вес основного текста и семья
# заголовков. Ставится в конец блока стилей _tokens.html при применении и
# так же кладётся в накладку предпросмотра.
FONT_RULES = """\
body { font-weight: var(--fw-body, 500); }
h1, h2, h3, .stat-num, .font-display { font-family: var(--font-display); font-weight: 600; letter-spacing: -.01em; }
"""


def cmd_preview_css(args) -> int:
    """Накладка поверх живого сайта: новая палитра и шрифты без правки кода.

    Подставляется скриптом снимков (`screens.py --preview`). Шрифты берутся
    из static/fonts по адресу сервера, поэтому `{% static %}` заменён на путь.
    """
    v2 = v2_themes()
    faces = FONT_FACES.replace("{% static 'fonts/", "url-placeholder")
    faces = re.sub(r"url\(\"url-placeholder([^']+)' %}\"\)", rf'url("{args.static}fonts/\1")', faces)
    out = [faces, ":root {"]
    out += [f"  {k}: {v};" for k, v in v2["light"].items()]
    out += ["}", '[data-theme="dark"] {']
    own_dark = {k: e["dark"] for k, e in load_v2()["tokens"].items() if e["dark"]}
    out += [f"  {k}: {v};" for k, v in own_dark.items()]
    out += ["}", FONT_RULES]
    # узор: перекрашенные кусочки прямо в накладку, файлы на диске не трогаем
    for rel, layer in (("static/img/bg-pattern.svg", "before"), ("static/img/bg-pattern-bright.svg", "after")):
        svg = recolor_svg(rel)
        out.append(f'body::{layer}, .bg-pattern-host::{layer} {{ background-image: '
                   f'url("data:image/svg+xml,{quote(svg)}") !important; }}')
    sys.stdout.write("\n".join(out) + "\n")
    return 0


def recolor_svg(rel: str) -> str:
    svg = (ROOT / rel).read_text(encoding="utf-8")
    for old, new in load_v2()["svg_recolor"].get(rel, {}).items():
        svg = re.sub(re.escape(old), new, svg, flags=re.I)
    return svg


def _set_in_block(text: str, selector: str, values: dict[str, str], label: str) -> tuple[str, list]:
    """Меняет значения в блоке selector; недостающие дописывает в конец блока."""
    at = text.index(selector + " {")
    start = text.index("{", at) + 1
    end = text.index("\n}", start)
    body = text[start:end]
    changes, added = [], []
    for name, new in values.items():
        pat = re.compile(r"(^\s*%s\s*:\s*)([^;]+)(;)" % re.escape(name), re.M)
        hit = pat.search(body)
        if hit:
            if hit.group(2).strip() != new:
                changes.append((name, hit.group(2).strip(), new))
                body = body[:hit.start(2)] + new + body[hit.end(2):]
        else:
            added.append(name)
            changes.append((name, "—", new))
    if added:
        body += (f"\n  /* ── Редизайн 19.12.2026 ({label}): токены, которых в блоке не было.\n"
                 f"     Карта и происхождение значений: scripts/redesign/palette_v2.json. */\n")
        body += "".join(f"  {n}: {values[n]};\n" for n in added)
        body = body.rstrip("\n")
    return text[:start] + body + text[end:], changes


def cmd_apply(args) -> int:
    v2 = load_v2()
    text = TOKENS_FILE.read_text(encoding="utf-8")
    light = {k: e["light"] for k, e in v2["tokens"].items()}
    dark = {k: e["dark"] for k, e in v2["tokens"].items() if e["dark"]}
    text, ch_l = _set_in_block(text, ":root", light, "светлая")
    text, ch_d = _set_in_block(text, '[data-theme="dark"]', dark, "тёмная")
    # шрифты: блоки @font-face Montserrat → Golos/Unbounded; правила веса и заголовков
    if "golos-cyr.woff2" not in text:
        first = text.index("@font-face")
        last = text.index(":root {")
        text = text[:first] + FONT_FACES + text[last:]
    if "var(--fw-body" not in text:
        text = text.replace("\n</style>", "\n" + FONT_RULES + "</style>", 1)
    for theme, rows in (("светлая", ch_l), ("тёмная", ch_d)):
        print(f"\n{theme}: {len(rows)} изменений")
        for name, old, new in rows:
            print(f"  {name:28} {old:32} → {new}")
    svgs = [k for k in load_v2()["svg_recolor"] if not k.startswith("_")]
    print("\nузор: " + ", ".join(svgs))
    if args.write:
        TOKENS_FILE.write_text(text, encoding="utf-8")
        for rel in svgs:
            (ROOT / rel).write_text(recolor_svg(rel), encoding="utf-8")
        print(f"\nзаписано: {TOKENS_FILE.relative_to(ROOT)}")
        print("дальше: hardcoded.py --fix --write, снимки «после», DESIGN.md — docs/REDESIGN_PALETTE.md")
    else:
        print("\nсухой прогон: файл не тронут (запись — с --write)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map")
    c = sub.add_parser("contrast")
    c.add_argument("--source", choices=("v2", "current"), default="v2")
    p = sub.add_parser("preview-css")
    p.add_argument("--static", default="/static/")
    a = sub.add_parser("apply")
    a.add_argument("--write", action="store_true")
    args = ap.parse_args()
    return {"map": cmd_map, "contrast": cmd_contrast, "preview-css": cmd_preview_css,
            "apply": cmd_apply}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
