"""СТОРОЖ КАРТЫ ПЕРЕКРАСКИ (редизайн 19.12.2026, scripts/redesign/palette_v2.json).

Перекраска ещё не применена: `_tokens.html` живёт на бирюзе. Но карта
«старый токен -> новое значение» уже лежит в репозитории и ждёт команды
`palette.py apply --write`. За время ожидания параллельные ветки будут
добавлять токены — и каждый новый токен без строки в карте после
перекраски останется бирюзовым. Этот тест ловит это СРАЗУ, в той ветке,
которая токен добавила, а не в день перекраски.

Что проверяется, без браузера:
1. у каждого цветового токена `:root` из `_tokens.html` есть строка в карте;
2. все пары текст/фон новой палитры (`palette.PAIRS`) проходят порог в обеих темах;
3. оранжевый кнопок и янтарь «сложность» различимы (ΔE ≥ 30, как в test_palette_tokens);
4. ссылки `aliases_after_switch` ведут на токены, которые есть в карте;
5. файлы узора из `svg_recolor` существуют и содержат перекрашиваемый цвет
   (или уже новый — после применения).
"""
import importlib.util
import os

from django.conf import settings
from django.test import SimpleTestCase

from problems.tests.test_palette_tokens import _delta_e

BASE = str(settings.BASE_DIR)
_spec = importlib.util.spec_from_file_location(
    "redesign_palette", os.path.join(BASE, "scripts", "redesign", "palette.py"))
palette = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(palette)


class RedesignPaletteMapTests(SimpleTestCase):
    def setUp(self):
        self.v2 = palette.load_v2()
        self.themes = palette.v2_themes(self.v2)

    def test_every_color_token_has_a_mapping(self):
        current = palette.load_current()["light"]
        missing = [n for n in palette.color_tokens(current) if n not in self.v2["tokens"]]
        self.assertEqual(missing, [],
                         "Токены _tokens.html без строки в scripts/redesign/palette_v2.json — "
                         "после перекраски они останутся в старой палитре. Добавьте строку "
                         "(светлое и тёмное значение в новой палитре).")

    def test_pairs_pass_in_both_themes(self):
        for theme in ("light", "dark"):
            bad = [r for r in palette.check_pairs(self.themes[theme]) if not r["ok"]]
            self.assertEqual(bad, [], f"тема {theme}: пары ниже порога контраста")

    def test_brand_orange_differs_from_signal_amber(self):
        for theme in ("light", "dark"):
            t = self.themes[theme]
            de = _delta_e(t["--brand-amber"], t["--amber"])
            self.assertGreaterEqual(de, 30, f"{theme}: ΔE(--brand-amber, --amber) = {de:.1f}")

    def test_aliases_point_to_mapped_tokens(self):
        targets = {v for k, v in self.v2["aliases_after_switch"].items() if not k.startswith("_")}
        self.assertEqual(sorted(t for t in targets if t not in self.v2["tokens"]), [])

    def test_pattern_files_exist(self):
        for rel, swaps in self.v2["svg_recolor"].items():
            if rel.startswith("_"):
                continue
            text = open(os.path.join(BASE, rel), encoding="utf-8").read().lower()
            for old, new in swaps.items():
                self.assertTrue(old.lower() in text or new.lower() in text, f"{rel}: нет ни {old}, ни {new}")
