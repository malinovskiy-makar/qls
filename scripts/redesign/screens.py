# -*- coding: utf-8 -*-
"""Снимки ВСЕХ экранов в обеих темах + замер контраста по живой странице.

Зачем. Перекраска меняет сразу все экраны, а «тесты зелёные» доказывают
разметку, не то, что видно. Скрипт снимает один и тот же набор до и после:
каждый экран из списка SCREENS × светлая/тёмная × 1440/390, и на каждом
снимке меряет контраст каждого видимого текста с тем, что реально под ним
нарисовано (замер из scripts/contrast_probe.py).

    # сервер уже поднят на 127.0.0.1:8002 с демо-данными (seed_demo, ensure_probe_users)
    python scripts/redesign/screens.py --tag before            # как сейчас
    python scripts/redesign/screens.py --tag preview --preview # НОВАЯ палитра накладкой, код не тронут
    python scripts/redesign/screens.py --tag after             # после apply --write
    python scripts/redesign/screens.py --compare before,after  # страница сравнения HTML
    python scripts/redesign/screens.py --coverage              # какие адреса сайта не в списке

Снимки: reports/redesign/shots/<tag>/<экран>-<тема>-<ширина>.png,
замер: reports/redesign/shots/<tag>/contrast.json и contrast.md.

⚠️ Под кем входить: демо-учётки seed_demo (student1, teacher1) — только
локальная копия базы, их пароли публичны и на бою погашены. Переопределяются
переменными SHOT_STUDENT, SHOT_TEACHER, SHOT_PASSWORD_STUDENT, SHOT_PASSWORD_TEACHER.
⚠️ Сервер для снимков поднимать с LEGAL_ENFORCEMENT_ENABLED=0 ONBOARDING_ENABLED=0
SCRAPE_GUARD_ENABLED=0: иначе вместо экранов снимется окно согласия или анкета.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

BASE = os.environ.get("SHOT_BASE", "http://127.0.0.1:8002")
ACCOUNTS = {
    "student": (os.environ.get("SHOT_STUDENT", "student1"), os.environ.get("SHOT_PASSWORD_STUDENT", "student12345")),
    "teacher": (os.environ.get("SHOT_TEACHER", "teacher1"), os.environ.get("SHOT_PASSWORD_TEACHER", "teacher12345")),
}
OUT = ROOT / "reports" / "redesign" / "shots"
WIDTHS = (1440, 390)

# (имя, адрес, под кем). {pid} и прочее подставляется из базы, см. params().
SCREENS = [
    # гость
    ("home-guest", "/", "guest"),
    ("login", "/login/", "guest"),
    ("register", "/register/", "guest"),
    ("password-forgot", "/password/forgot/", "guest"),
    ("catalog-guest", "/catalog/", "guest"),
    ("problem-guest", "/catalog/problem/{pid}/", "guest"),
    ("olympiads", "/olympiads/", "guest"),
    ("olympiads-calendar", "/olympiads/calendar/", "guest"),
    ("olympiads-compare", "/olympiads/compare/", "guest"),
    ("olympiad", "/olympiads/{olymp}/", "guest"),
    ("vp", "/vp/", "guest"),
    ("vp-variants", "/vp/variants/", "guest"),
    ("vp-format", "/vp/format/", "guest"),
    ("vp-intro", "/vp/{vp}/", "guest"),
    ("game-guest", "/game/", "guest"),
    ("game-daily", "/game/daily/", "guest"),
    ("legal", "/legal/", "guest"),
    ("textbook", "/textbook/", "guest"),
    ("not-found", "/net-takoi-stranicy/", "guest"),
    # ученик
    ("home-student", "/", "student"),
    ("catalog", "/catalog/", "student"),
    ("catalog-search", "/catalog/?q=%D1%81%D0%BF%D1%80%D0%BE%D1%81", "student"),
    ("problem", "/catalog/problem/{pid}/", "student"),
    ("catalog-map", "/catalog/map/", "student"),
    ("collection-new", "/catalog/collection/new/", "student"),
    ("student", "/student/", "student"),
    ("student-progress", "/student/progress/", "student"),
    ("student-assignment", "/student/assignment/{assignment}/", "student"),
    ("profile", "/profile/", "student"),
    ("profile-data", "/profile/?tab=data", "student"),
    ("profile-security", "/profile/?tab=security", "student"),
    ("profile-stats", "/profile/stats/", "student"),
    ("game", "/game/", "student"),
    ("game-stats", "/game/stats/", "student"),
    ("vp-my", "/vp/my/", "student"),
    ("calc2", "/calc2/", "student"),
    ("calendar", "/calendar/", "student"),
    ("password-change", "/password/change/", "student"),
    ("student-join", "/student/join/", "student"),
    ("student-submission", "/student/submission/{submission}/", "student"),
    ("welcome", "/welcome/", "student"),
    # учитель
    ("teacher", "/teacher/", "teacher"),
    ("teacher-groups", "/teacher/groups/", "teacher"),
    ("teacher-group", "/teacher/groups/{group}/", "teacher"),
    ("teacher-group-stats", "/teacher/groups/{group}/stats/", "teacher"),
    ("teacher-problems", "/teacher/problems/", "teacher"),
    ("teacher-problem-new", "/teacher/problems/new/", "teacher"),
    ("teacher-work", "/teacher/work/", "teacher"),
    ("teacher-game-sets", "/teacher/game-sets/", "teacher"),
    ("teacher-game-set-new", "/teacher/game-sets/new/", "teacher"),
    ("teacher-assignment", "/teacher/assignment/{assignment}/", "teacher"),
    ("styleguide", "/teacher/styleguide/", "teacher"),
    ("teacher-group-create", "/teacher/groups/create/", "teacher"),
    ("teacher-student-stats", "/teacher/students/{student}/stats/", "teacher"),
    ("teacher-student-progress", "/teacher/student/{student}/progress/", "teacher"),
    ("teacher-work-compose", "/teacher/work/compose/", "teacher"),
    ("teacher-assignment-create", "/teacher/assignment/create/", "teacher"),
    ("teacher-review", "/teacher/submission/{submission}/review/", "teacher"),
    ("catalog-map-preview", "/catalog/map/preview-demo/", "guest"),
]

# Адреса сайта, которые намеренно НЕ снимаются: служебные, POST, файлы,
# шаги внутри попытки (их не открыть без начатой попытки). --coverage
# печатает всё остальное, чего нет в SCREENS, — чтобы новый экран не
# прошёл мимо перекраски.
NOT_SCREENS = ("admin/", "api/", "/api/", "healthz", "health/", "csp-report", "robots", "sitemap",
               "callback", "logout", "/start/", "/time/", "/finish/", "/upload/", "/sheet",
               "/file/", ".svg", "/remove/", "/add/", "/reorder/", "/grant/", "/revoke/",
               "/accept/", "/follow/", "/data/", "/goal/", "/difficulty/", "/regenerate/",
               "/deadline/", "/band/", "/hook/", "/wall/", "/attachment/", "/avatar/",
               "/print/", "random/", "from-basket", "/dispute", "/done/", "/give/",
               "autosave", "/export", "/download", "data.json", "metrika.js", "/check/", "/save/",
               "media/", "smart-search", "practice-check")


def params() -> dict:
    """Живые id и слаги из локальной базы — ДО запуска браузера (ORM синхронный)."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from problems.models import Assignment, Problem, StudentGroup, Submission, User
    from olympiads.models import Olympiad
    from vp.models import VPVariant
    first = lambda qs, attr="pk": getattr(qs.first(), attr, None)  # noqa: E731
    return {
        "pid": first(Problem.objects.order_by("pk")),
        "assignment": first(Assignment.objects.order_by("pk")),
        "group": first(StudentGroup.objects.order_by("pk")),
        "submission": first(Submission.objects.order_by("pk")),
        "student": first(User.objects.filter(username=ACCOUNTS["student"][0])),
        "olymp": first(Olympiad.objects.order_by("pk"), "slug"),
        "vp": first(VPVariant.objects.order_by("pk"), "slug"),
    }


def contrast_js(preview: bool) -> str:
    """Замер из contrast_probe.py; в предпросмотре знаки узора — новые цвета."""
    from contrast_probe import JS
    if not preview:
        return JS
    old = ("const marks = [{r: 0, g: 121, b: 122, a: tealAlpha},\n"
           "                 {r: 129, g: 181, b: 180, a: tealAlpha},\n"
           "                 {r: 214, g: 165, b: 37, a: amberAlpha}];")
    new = ("const marks = [{r: 0, g: 120, b: 191, a: tealAlpha},\n"
           "                 {r: 217, g: 136, b: 64, a: cssvar('--bg-pattern-bright-alpha', '0')}];")
    assert old in JS, "contrast_probe.py поменялся: поправь подмену знаков узора здесь"
    return JS.replace(old, new)


def login(page, role):
    user, password = ACCOUNTS[role]
    page.goto(f"{BASE}/login/", wait_until="networkidle")
    page.fill("input[name=username]", user)
    page.fill("input[name=password]", password)
    page.click("button[type=submit], input[type=submit]")
    page.wait_for_load_state("networkidle")
    if "/login" in page.url:
        raise SystemExit(f"вход {role} ({user}) не прошёл — seed_demo в локальной базе?")


def shoot(args) -> int:
    from playwright.sync_api import sync_playwright
    p = params()
    out = OUT / args.tag
    out.mkdir(parents=True, exist_ok=True)
    css = ""
    if args.preview:
        css = subprocess.run([sys.executable, str(HERE / "palette.py"), "preview-css"],
                             check=True, capture_output=True, text=True).stdout
    js = contrast_js(args.preview)
    only = {s for s in args.only.split(",") if s}
    widths = [int(w) for w in args.widths.split(",")]
    results, broken = {}, []
    with sync_playwright() as pw:
        # Свой Chromium (не тот, что ждёт установленный playwright) — переменной SHOT_CHROMIUM.
        exe = os.environ.get("SHOT_CHROMIUM")
        browser = pw.chromium.launch(**({"executable_path": exe} if exe else {}))
        for role in ("guest", "student", "teacher"):
            screens = [s for s in SCREENS if s[2] == role and (not only or s[0] in only)]
            if not screens:
                continue
            for width in widths:
                ctx = browser.new_context(viewport={"width": width, "height": 900 if width > 800 else 844},
                                          device_scale_factor=1, locale="ru-RU")
                # окно cookie закрыто заранее: иначе оно лежит поверх низа каждого снимка
                ctx.add_cookies([{"name": "weco_consent", "value": "necessary", "url": BASE}])
                page = ctx.new_page()
                if role != "guest":
                    login(page, role)
                for name, path, _ in screens:
                    try:
                        url = BASE + path.format(**p)
                    except (KeyError, TypeError):
                        broken.append(f"{name}: нет данных для {path}")
                        continue
                    for theme in ("light", "dark"):
                        page.add_init_script(
                            f"try{{localStorage.setItem('theme','{theme}')}}catch(e){{}};"
                            f"document.documentElement.setAttribute('data-theme','{theme}')")
                        try:
                            resp = page.goto(url, wait_until="networkidle", timeout=30000)
                        except Exception as exc:  # noqa: BLE001 — снимок важнее, отчёт скажет
                            broken.append(f"{name}/{theme}/{width}: не открылась — {exc}")
                            continue
                        page.evaluate(f"document.documentElement.setAttribute('data-theme','{theme}')")
                        if css:
                            page.add_style_tag(content=css)
                        page.evaluate("document.fonts.ready")
                        page.wait_for_timeout(350)
                        key = f"{name}-{theme}-{width}"
                        page.screenshot(path=str(out / f"{key}.png"), full_page=not args.first_screen)
                        rows = page.evaluate(js)
                        bad = sorted((r for r in rows if r["ratio"] < r["need"]), key=lambda r: r["ratio"])
                        results[key] = {"url": page.url, "status": resp.status if resp else None,
                                        "measured": len(rows), "fail": bad}
                        print(f"{key:40} {resp.status if resp else '-'}  текстов {len(rows):4}  провалов {len(bad)}")
                ctx.close()
        browser.close()
    (out / "contrast.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "contrast.md").write_text(contrast_md(args.tag, results, broken), encoding="utf-8")
    total = sum(len(r["fail"]) for r in results.values())
    print(f"\nснимков {len(results)}, провалов контраста {total}, не открылось {len(broken)}")
    for b in broken:
        print("  " + b)
    print(f"папка: {out.relative_to(ROOT)}")
    return 0


def contrast_md(tag, results, broken) -> str:
    L = [f"# Контраст по живым экранам, набор «{tag}»", "",
         "Каждый видимый текст против того, что под ним реально нарисовано (с узором фона).",
         "Порог 4,5, крупный текст 3,0.", "",
         "| Снимок | Код | Текстов | Провалов | Худший |", "|---|---:|---:|---:|---|"]
    for key, r in results.items():
        worst = r["fail"][0] if r["fail"] else None
        w = f"{worst['ratio']} «{html.escape(worst['text'][:30])}» {worst['fg']} на {worst['bg']}" if worst else ""
        L.append(f"| {key} | {r['status']} | {r['measured']} | {len(r['fail'])} | {w} |")
    if broken:
        L += ["", "## Не снялось", ""] + [f"- {b}" for b in broken]
    L += ["", "## Провалы подробно", ""]
    for key, r in results.items():
        for f in r["fail"][:12]:
            L.append(f"- `{key}` {f['ratio']} (нужно {f['need']}) `{f['sel']}` «{html.escape(f['text'])}» "
                     f"{f['fg']} на {f['bg']}")
    return "\n".join(L) + "\n"


def compare(args) -> int:
    """Страница «до | после» по парам снимков, для глаз владельца."""
    a, b = args.compare.split(",")
    da, db = OUT / a, OUT / b
    ca = json.loads((da / "contrast.json").read_text(encoding="utf-8")) if (da / "contrast.json").exists() else {}
    cb = json.loads((db / "contrast.json").read_text(encoding="utf-8")) if (db / "contrast.json").exists() else {}
    keys = sorted({p.stem for p in da.glob("*.png")} | {p.stem for p in db.glob("*.png")})
    rows = []
    for k in keys:
        fa, fb = len(ca.get(k, {}).get("fail", [])), len(cb.get(k, {}).get("fail", []))
        rows.append(f"<section><h2>{html.escape(k)} <small>провалов контраста: {fa} → {fb}</small></h2>"
                    f"<div class=pair><figure><figcaption>{a}</figcaption><img loading=lazy src='{a}/{k}.png'></figure>"
                    f"<figure><figcaption>{b}</figcaption><img loading=lazy src='{b}/{k}.png'></figure></div></section>")
    page = ("<!doctype html><meta charset=utf-8><title>Сравнение снимков</title><style>"
            "body{font:14px/1.4 system-ui;margin:16px;background:#f3f3f3}h2{font-size:15px;margin:24px 0 8px}"
            "small{color:#666;font-weight:400}.pair{display:grid;grid-template-columns:1fr 1fr;gap:12px}"
            "figure{margin:0}img{width:100%;border:1px solid #ccc;background:#fff}figcaption{color:#666}</style>"
            f"<h1>{a} → {b}: {len(keys)} снимков</h1>" + "".join(rows))
    target = OUT / f"compare_{a}_{b}.html"
    target.write_text(page, encoding="utf-8")
    print(f"страница: {target.relative_to(ROOT)}")
    return 0


def coverage(_args) -> int:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from django.urls import URLPattern, URLResolver, get_resolver

    def walk(patterns, prefix=""):
        for pat in patterns:
            if isinstance(pat, URLResolver):
                yield from walk(pat.url_patterns, prefix + str(pat.pattern))
            elif isinstance(pat, URLPattern):
                yield "/" + prefix + str(pat.pattern)

    covered = {s[1].split("?")[0] for s in SCREENS}
    missing = []
    for route in walk(get_resolver().url_patterns):
        if any(x in route for x in NOT_SCREENS) or route in ("/",):
            continue
        shape = route.replace("<int:pk>", "{pid}")
        if not any(c.split("{")[0].rstrip("/") == shape.split("<")[0].split("{")[0].rstrip("/") for c in covered):
            missing.append(route)
    print(f"экранов в списке: {len(SCREENS)}; адресов вне списка: {len(missing)}")
    for m in missing:
        print("  " + m)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tag", default="before")
    ap.add_argument("--preview", action="store_true", help="наложить новую палитру (palette.py preview-css)")
    ap.add_argument("--only", default="", help="имена экранов через запятую")
    ap.add_argument("--widths", default=",".join(map(str, WIDTHS)))
    ap.add_argument("--first-screen", action="store_true", help="только первый экран, а не страница целиком")
    ap.add_argument("--compare", default="", help="две метки через запятую: before,after")
    ap.add_argument("--coverage", action="store_true")
    args = ap.parse_args()
    if args.compare:
        return compare(args)
    if args.coverage:
        return coverage(args)
    return shoot(args)


if __name__ == "__main__":
    sys.exit(main())
