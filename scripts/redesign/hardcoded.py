# -*- coding: utf-8 -*-
"""Зашитые цвета и шрифты вне токенов — опись и замена на токены.

Зачем. Смена значений в `_tokens.html` перекрашивает только то, что берёт
цвет из токена. Всё, где цвет вписан числом (`#00797a`, `#fffce6`), так и
останется бирюзово-кремовым посреди синего сайта, а в тёмной теме это
обычно и есть «ничего не видно». Скрипт находит каждое такое место в
файлах, которые реально отдаются браузеру, и раскладывает по корзинам:

  нейтральный — белый, чёрный, тени rgba(0,0,0,x): смену палитры переживут;
  токен       — значение РОВНО совпадает с нынешним токеном: меняется на
                var(--токен) автоматически (--fix), с пометкой, если токен
                совпал только светлым значением (тёмная тема изменится);
  похож       — близко к токену (ΔE < 6): предложение, решает человек;
  локальная   — объявление своей переменной (`--home-bg: #fff`): мини-палитра
                ветки, сводится по aliases_after_switch из palette_v2.json;
  прочий      — ни на что не похож: решает человек по снимкам.

Шрифты: каждое `font-family` / `font:` не через `var(--font-ui)` и любое
упоминание Montserrat.

Запуск:
    python scripts/redesign/hardcoded.py                    # отчёт reports/redesign/hardcoded_<дата>.md
    python scripts/redesign/hardcoded.py --fix              # сухой прогон замены «токен»
    python scripts/redesign/hardcoded.py --fix --write      # заменить (часть перекраски, шаг 3)

calc2 (`calc2/static/calc2/calc2.css`) — свой мир переменных; описывается
отдельным разделом, автоматической замене не подлежит. Письма
(`templates/email/`) — только встроенные цвета, почтовые программы
переменных не понимают; тоже только опись.
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from palette import load_current, color_tokens  # noqa: E402
from problems.tests import color_utils as cu  # noqa: E402

EXTS = (".html", ".css", ".js")
SKIP_DIRS = {"node_modules", "vendor", ".git", "__pycache__", "venv", "venv312", "venv313",
             "admin", "mockups", "tests", "fixtures"}
TOKEN_FILES = {"templates/_tokens.html", "templates/_tokens_o2.html"}
NO_AUTOFIX_PREFIX = ("calc2/", "templates/email/")
PRINT_FILES = ("teacher/templates/teacher/assignment_print.html",)

HEX = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b")
FUNC = re.compile(r"\brgba?\(\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*(?:,\s*[\d.%]+\s*)?\)", re.I)
COMMENT = re.compile(r"/\*[\s\S]*?\*/|<!--[\s\S]*?-->|\{#.*?#\}"
                     r"|\{%\s*comment\s*%\}[\s\S]*?\{%\s*endcomment\s*%\}|(?<![:\"'\\])//[^\n]*")
STYLE_BLOCK = re.compile(r"<style\b[^>]*>(.*?)</style>", re.S | re.I)
STYLE_ATTR = re.compile(r"style=\"([^\"]*)\"")
DECL = re.compile(r"(?:^|[{;\s])(-{0,2}[a-zA-Z][\w-]*)\s*:\s*([^;{}]*)$")
FONT_DECL = re.compile(r"\bfont(?:-family)?\s*:\s*([^;}\"]+)", re.I)

# Чем выбирать токен, если одно значение совпало с несколькими (#f4eed2 —
# и --bg, и --surface-2): по свойству, в котором оно стоит.
PREFER = {
    "color": ["--text", "--text2", "--text3", "--accent-ink", "--chip-text", "--amber-ink",
              "--green-ink", "--error-ink", "--on-accent", "--on-btn"],
    "background": ["--surface", "--bg", "--surface-2", "--accent", "--btn-bg", "--nav-bg",
                   "--accent-tint", "--chip-bg"],
    "border": ["--border", "--border-soft", "--accent", "--accent-ring"],
}


def walk():
    for base, dirs, files in os.walk(ROOT):
        rel_base = os.path.relpath(base, ROOT).replace("\\", "/")
        if rel_base.startswith(("claude", "reports", "data", "docs", "scripts", "deploy", "_incoming")):
            dirs[:] = []
            continue
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        if not ("templates" in rel_base.split("/") or "static" in rel_base.split("/")):
            continue
        for name in sorted(files):
            if name.endswith(EXTS) and not name.endswith(".min.js"):
                yield Path(base) / name


def _lab(value):
    rgb = cu.parse(value)

    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + .055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    x = (r * .4124 + g * .3576 + b * .1805) / .95047
    y = r * .2126 + g * .7152 + b * .0722
    z = (r * .0193 + g * .1192 + b * .9505) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > .008856 else 7.787 * t + 16 / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def norm(raw: str) -> str:
    raw = raw.strip().lower()
    if raw.startswith("#"):
        h = raw[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) == 8:
            a = int(h[6:], 16) / 255
            return "#" + h[:6] if a > .995 else "rgba(%d,%d,%d,%s)" % (
                int(h[:2], 16), int(h[2:4], 16), int(h[4:6], 16), ("%.2f" % a).rstrip("0").rstrip("."))
        return "#" + h
    nums = [p.strip() for p in raw[raw.index("(") + 1:-1].split(",")]
    r, g, b = (int(float(n)) for n in nums[:3])
    a = float(nums[3].rstrip("%")) / (100 if nums[3].endswith("%") else 1) if len(nums) > 3 else 1
    if a > .995:
        return "#%02x%02x%02x" % (r, g, b)
    return "rgba(%d,%d,%d,%s)" % (r, g, b, ("%.3f" % a).rstrip("0").rstrip("."))


def token_index():
    """Нормализованное значение → [(токен, тема)] по нынешним токенам."""
    cur = load_current()
    idx = defaultdict(list)
    for theme in ("light", "dark_own"):
        for name in color_tokens(cur[theme]):
            value = cur[theme][name]
            if value.startswith("var(") or not (value.startswith("#") or value.startswith("rgb")):
                continue
            try:
                idx[norm(value)].append((name, "light" if theme == "light" else "dark"))
            except (ValueError, IndexError):
                pass
    return idx


def is_neutral(v: str) -> bool:
    if v in ("#ffffff", "#000000"):
        return True
    m = re.match(r"rgba\((\d+),(\d+),(\d+),", v)
    return bool(m and len({m.group(1), m.group(2), m.group(3)}) == 1 and m.group(1) in ("0", "255"))


def css_ranges(text: str, ext: str):
    """Где в файле живёт CSS: весь файл для .css, <style> и style="" для .html."""
    if ext == ".css":
        return [(0, len(text))]
    if ext == ".html":
        return [(m.start(1), m.end(1)) for m in STYLE_BLOCK.finditer(text)] + \
               [(m.start(1), m.end(1)) for m in STYLE_ATTR.finditer(text)]
    return []


def scan_file(path: Path, idx):
    rel = path.relative_to(ROOT).as_posix()
    text = path.read_text(encoding="utf-8", errors="replace")
    masked = COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    ranges = css_ranges(masked, path.suffix)
    in_css = lambda pos: any(a <= pos < b for a, b in ranges)  # noqa: E731
    line_starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]

    def line_no(pos):
        lo, hi = 0, len(line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if line_starts[mid] <= pos else (lo, mid - 1)
        return lo + 1

    rows = []
    hits = [(m.start(), m.end(), m.group(0)) for m in HEX.finditer(masked)] + \
           [(m.start(), m.end(), m.group(0)) for m in FUNC.finditer(masked)]
    for start, end, raw in sorted(hits):
        if raw.startswith("#") and re.match(r"[\w-]", masked[start - 1:start] or " "):
            continue  # кусок адреса или id, не цвет
        try:
            value = norm(raw)
        except (ValueError, IndexError):
            continue
        ln = line_no(start)
        head = masked[line_starts[ln - 1]:start]
        decl = DECL.search(head)
        prop = decl.group(1) if decl else None
        css = in_css(start)
        in_url = "url(" in head[head.rfind(";") + 1:] if css else False
        if prop and prop.startswith("--"):
            kind, sugg = "локальная", prop
        elif is_neutral(value):
            kind, sugg = "нейтральный", ""
        elif value in idx:
            kind, sugg = "токен", pick(idx[value], prop)
        else:
            kind, sugg = near(value, idx)
        rows.append({"file": rel, "line": ln, "raw": raw, "value": value, "prop": prop or "",
                     "kind": kind, "token": sugg, "css": css and not in_url,
                     "span": (start, end),
                     "light_only": kind == "токен" and all(t[1] == "light" for t in idx.get(value, []))})
    fonts = []
    for m in FONT_DECL.finditer(masked):
        fam = m.group(1).strip()
        if "var(--font" in fam or fam.lower().startswith(("inherit", "initial")) or "katex" in fam.lower():
            continue
        fonts.append({"file": rel, "line": line_no(m.start()), "decl": m.group(0).strip()[:90]})
    for m in re.finditer(r"montserrat", masked, re.I):
        ln = line_no(m.start())
        if not any(f["line"] == ln and f["file"] == rel for f in fonts):
            fonts.append({"file": rel, "line": ln, "decl": masked[line_starts[ln - 1]:].split("\n")[0].strip()[:90]})
    return text, rows, fonts


def pick(cands, prop):
    names = [c[0] for c in cands]
    group = "color" if prop in ("color", "fill", "stroke", "caret-color") else \
        "border" if prop and prop.startswith(("border", "outline")) else "background"
    for pref in PREFER[group]:
        if pref in names:
            return pref
    return names[0]


def near(value, idx):
    if not value.startswith("#"):
        return "прочий", ""
    lab = _lab(value)
    best, dist = "", 99.0
    for v, cands in idx.items():
        if not v.startswith("#"):
            continue
        d = math.dist(lab, _lab(v))
        if d < dist:
            best, dist = cands[0][0], d
    return ("похож", f"{best} (ΔE {dist:.1f})") if dist < 6 else ("прочий", "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fix", action="store_true", help="заменить «токен» на var(--токен) (сухой прогон)")
    ap.add_argument("--write", action="store_true", help="вместе с --fix: записать файлы")
    ap.add_argument("--date", default=dt.date.today().strftime("%Y%m%d"))
    ap.add_argument("--out", default="", help="куда писать отчёт (по умолчанию reports/redesign/)")
    args = ap.parse_args()

    idx = token_index()
    all_rows, all_fonts, texts = [], [], {}
    for path in walk():
        rel = path.relative_to(ROOT).as_posix()
        if rel in TOKEN_FILES:
            continue
        text, rows, fonts = scan_file(path, idx)
        texts[rel] = (path, text)
        all_rows += rows
        all_fonts += fonts

    if args.fix:
        return do_fix(all_rows, texts, args.write)

    out = Path(args.out) if args.out else ROOT / "reports" / "redesign" / f"hardcoded_{args.date}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report(all_rows, all_fonts, args.date), encoding="utf-8")
    kinds = Counter(r["kind"] for r in all_rows)
    print(f"цветов: {len(all_rows)} в {len({r['file'] for r in all_rows})} файлах — " +
          ", ".join(f"{k} {v}" for k, v in kinds.most_common()))
    print(f"шрифтов мимо --font-ui: {len(all_fonts)}")
    print(f"отчёт: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return 0


def fixable(r):
    return (r["kind"] == "токен" and r["css"] and r["prop"]
            and not r["file"].startswith(NO_AUTOFIX_PREFIX) and r["file"] not in PRINT_FILES)


def do_fix(rows, texts, write) -> int:
    todo = defaultdict(list)
    for r in rows:
        if fixable(r):
            todo[r["file"]].append(r)
    total = 0
    for rel, items in sorted(todo.items()):
        path, text = texts[rel]
        for r in sorted(items, key=lambda r: -r["span"][0]):
            a, b = r["span"]
            text = text[:a] + f"var({r['token']})" + text[b:]
        print(f"{rel}: {len(items)}")
        for r in items:
            flag = "  ⚠️ тёмная тема изменится" if r["light_only"] else ""
            print(f"    стр. {r['line']:>4}  {r['prop']}: {r['raw']} → var({r['token']}){flag}")
        total += len(items)
        if write:
            path.write_text(text, encoding="utf-8")
    print(f"\nвсего замен: {total} в {len(todo)} файлах" + ("" if write else " (сухой прогон, файлы не тронуты)"))
    return 0


def report(rows, fonts, date) -> str:
    kinds = Counter(r["kind"] for r in rows)
    by_file = defaultdict(Counter)
    for r in rows:
        by_file[r["file"]][r["kind"]] += 1
    L = [f"# Зашитые цвета и шрифты вне токенов, {date[:4]}-{date[4:6]}-{date[6:]}", "",
         "Снято `scripts/redesign/hardcoded.py`. Только файлы, которые отдаются браузеру",
         "(templates/ и static/ приложений), без комментариев, без файлов токенов.", "",
         "| Корзина | Сколько | Что делать |", "|---|---:|---|",
         f"| токен | {kinds['токен']} | заменяется автоматически: `hardcoded.py --fix --write` "
         f"(из них {sum(fixable(r) for r in rows)} в CSS, остальные — в SVG-атрибутах/JS, руками) |",
         f"| похож | {kinds['похож']} | решить: взять токен или оставить |",
         f"| прочий | {kinds['прочий']} | решить по снимкам |",
         f"| локальная | {kinds['локальная']} | своя переменная файла: свести к общему токену |",
         f"| нейтральный | {kinds['нейтральный']} | белый/чёрный/тени — не трогать |", "",
         f"Шрифтов мимо `--font-ui`: **{len(fonts)}**.", "",
         "## По файлам (без нейтральных)", "",
         "| Файл | токен | похож | прочий | локальная |", "|---|---:|---:|---:|---:|"]
    for f, c in sorted(by_file.items(), key=lambda kv: -(sum(kv[1].values()) - kv[1]["нейтральный"])):
        if sum(c.values()) - c["нейтральный"] == 0:
            continue
        L.append(f"| `{f}` | {c['токен']} | {c['похож']} | {c['прочий']} | {c['локальная']} |")
    L += ["", "## Каждое место (без нейтральных)", "",
          "| Файл:строка | Свойство | Значение | Корзина | Предложение |", "|---|---|---|---|---|"]
    for r in rows:
        if r["kind"] == "нейтральный":
            continue
        note = r["token"] + (" · тёмная тема изменится" if r["light_only"] else "") + \
            ("" if r["css"] or r["kind"] != "токен" else " · не CSS, руками")
        L.append(f"| `{r['file']}:{r['line']}` | {r['prop']} | `{r['raw']}` | {r['kind']} | {note} |")
    L += ["", "## Шрифты мимо `--font-ui`", "", "| Файл:строка | Объявление |", "|---|---|"]
    for f in fonts:
        L.append(f"| `{f['file']}:{f['line']}` | `{f['decl'].replace('|', '/')}` |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    sys.exit(main())
