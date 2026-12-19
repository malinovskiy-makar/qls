"""Варианты одного тура (решение владельца 19.12.2026).

Отборочный МОШ выдаёт участнику один из вариантов. Пакет лежал одним PDF, и
тур выглядел как 30 заданий и 300 баллов. Миграция 0019 делит такой комплект
на «…-v1», «…-v2», «…-v3», навигатор показывает их «Вариант 1 / 2 / 3» и
считает клетку по одному варианту.
"""
import importlib
from decimal import Decimal

from django.apps import apps
from django.test import TestCase
from django.utils import timezone

from olympiads import navigator
from olympiads.models import (OlympiadVariant, OlympiadVariantGrade,
                              OlympiadVariantItem, TrainingAttempt)
from olympiads.tests import night_fixtures as nf

split = importlib.import_module('olympiads.migrations.0019_split_task_variants')


def _alts(olymp, stg, season='2025/26', n=3, tasks=4):
    out = []
    for i in range(1, n + 1):
        out.append(nf.kit(olymp, stg, season, tour='', grades=(9,), tasks=tasks,
                          score=10, variant_label='v%d' % i))
    return out


class LabelsTests(TestCase):
    def setUp(self):
        self.o = nf.olympiad('mo')
        self.s = nf.stage(self.o, code='qual', minutes=120, max_score=None)

    def test_alternatives_are_variants(self):
        kits = _alts(self.o, self.s)
        labels = navigator.tour_labels(kits)
        self.assertEqual([labels[k.pk][0] for k in kits],
                         ['Вариант 1', 'Вариант 2', 'Вариант 3'])
        self.assertEqual(len({labels[k.pk][1] for k in kits}), 1)

    def test_single_kit_keeps_old_label(self):
        kit = nf.kit(self.o, self.s, '2025/26', tour='', variant_label='v1')
        self.assertEqual(navigator.tour_labels([kit])[kit.pk][0], 'Тур')

    def test_numbered_tours_untouched(self):
        a = nf.kit(self.o, self.s, '2025/26', tour='1', variant_label='1')
        b = nf.kit(self.o, self.s, '2025/26', tour='2', variant_label='2')
        labels = navigator.tour_labels([a, b])
        self.assertEqual((labels[a.pk][0], labels[b.pk][0]), ('1 тур', '2 тур'))

    def test_tour2_kit_names_both_tours(self):
        a = nf.kit(self.o, self.s, '2018/19', tour='', variant_label='v1')
        b = nf.kit(self.o, self.s, '2018/19', tour='', variant_label='tour2')
        labels = navigator.tour_labels([a, b])
        self.assertEqual((labels[a.pk][0], labels[b.pk][0]), ('1 тур', '2 тур'))


class CellTests(TestCase):
    def setUp(self):
        self.o = nf.olympiad('mo')
        self.s = nf.stage(self.o, code='qual', minutes=120, max_score=None)
        self.kits = _alts(self.o, self.s)

    def _cell(self, attempts=None):
        kits = list(navigator._annotated(OlympiadVariant.objects.filter(
            pk__in=[k.pk for k in self.kits])).order_by('pk'))
        return navigator._cell(kits, (9,), 1, attempts or {})

    def test_cell_counts_one_variant(self):
        cell = self._cell()
        self.assertEqual(cell['tasks'], 4)
        self.assertEqual(cell['variants_label'], '3 варианта')
        self.assertTrue(cell['has_variants'])

    def test_one_solved_variant_solves_the_tour(self):
        attempt = TrainingAttempt.objects.create(
            variant=self.kits[1], session_key='s', with_timer=False,
            submitted_at=timezone.now(), score=Decimal(30), max_score=Decimal(40))
        cell = self._cell({self.kits[1].pk: [attempt]})
        self.assertEqual(cell['state'], {'status': 'done', 'label': '30 из 40'})

    def test_siblings_skip_other_variants(self):
        tour2 = nf.kit(self.o, self.s, '2025/26', tour='', grades=(9,),
                       variant_label='tour2')
        self.assertEqual(navigator.sibling_tours(self.kits[0]), [tour2])
        self.assertEqual(navigator.tour_label(self.kits[0]), '1 тур, вариант 1')


class _Apps:
    """`apps` миграции поверх настоящих моделей."""

    def get_model(self, app, name):
        return apps.get_model(app, name)


class SplitMigrationTests(TestCase):
    def setUp(self):
        o = nf.olympiad('mo')
        s = nf.stage(o, code='qual')
        self.kit = nf.kit(o, s, '2025/26', tour='', grades=(5, 6), tasks=0,
                          variant_label='v1')
        self.kit.kit_key = 'mo-2026-qualifying-5-6-v1'
        self.kit.save()
        for tv in ('1', '2', '3'):
            for n in range(1, 4):
                OlympiadVariantItem.objects.create(
                    variant=self.kit, problem=nf.problem(), number=str(n),
                    order=n, task_variant=tv, ref_key='k%s-%d' % (tv, n),
                    max_score=Decimal(7))

    def test_forward_and_back(self):
        split.forward(_Apps(), None)
        twins = OlympiadVariant.objects.filter(kit_key__startswith='mo-2026-').order_by('kit_key')
        self.assertEqual([t.kit_key for t in twins],
                         ['mo-2026-qualifying-5-6-v1', 'mo-2026-qualifying-5-6-v2',
                          'mo-2026-qualifying-5-6-v3'])
        for n, twin in enumerate(twins, start=1):
            self.assertEqual(set(twin.items.values_list('task_variant', flat=True)), {str(n)})
            self.assertEqual(twin.problem_count, 3)
            self.assertEqual(sorted(OlympiadVariantGrade.objects.filter(variant=twin)
                                    .values_list('grade', flat=True)), [5, 6])
        split.forward(_Apps(), None)  # повторно — ничего нового
        self.assertEqual(OlympiadVariant.objects.filter(kit_key__startswith='mo-2026-').count(), 3)

        split.backward(_Apps(), None)
        self.assertEqual(list(OlympiadVariant.objects.filter(kit_key__startswith='mo-2026-')
                              .values_list('kit_key', flat=True)), ['mo-2026-qualifying-5-6-v1'])
        self.kit.refresh_from_db()
        self.assertEqual(self.kit.items.count(), 9)
        self.assertEqual(self.kit.problem_count, 9)

    def test_letters_are_parts_not_variants(self):
        OlympiadVariantItem.objects.filter(task_variant='2').update(task_variant='а')
        split.forward(_Apps(), None)
        self.assertEqual(OlympiadVariant.objects.filter(kit_key__startswith='mo-2026-').count(), 1)
