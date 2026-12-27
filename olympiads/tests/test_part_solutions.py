"""27.12.2026: решения, записанные в пунктах, видны после сдачи.

У 53 открытых заданий основная часть разбора лежит в `ProblemPart.solution`,
а экраны выводили только общий `Problem.solution`: вместо решения ученик видел
вступление или служебную фразу.
"""
from django.test import TestCase, override_settings
from django.urls import reverse

from olympiads import training_engine as engine
from olympiads.criteria import part_solutions

from . import night_fixtures as fx

HEAD = 'Разбор задачи</span>'


@override_settings(OLYMPIADS_PUBLIC=True, OLYMPIAD_AI_CHECK=False)
class PartSolutionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vs')
        cls.kit = fx.kit(cls.olymp, fx.stage(cls.olymp), '2025/26', tour='1', tasks=2)
        cls.item = cls.kit.items.order_by('order').first()
        cls.problem = cls.item.problem
        cls.problem.solution = 'Общее вступление.\n\nПовтор пункта в.'
        cls.problem.save(update_fields=['solution'])
        cls.problem.parts.all().delete()
        for order, (label, text) in enumerate([
                ('а', 'Решение пункта а.'), ('б', ''), ('в', 'Повтор пункта в.')]):
            cls.problem.parts.create(label=label, order=order, statement='Найдите.',
                                     answer='1', solution=text)

    def url(self, name):
        return reverse('olympiads:' + name, args=['vs', self.kit.pk])

    def finish(self):
        self.client.post(self.url('training_start'), {'timer': '1'})
        self.client.post(self.url('training_finish'), {
            'solution_item_%d' % i.pk: 'моё' for i in engine.variant_items(self.kit)})
        return self.client.get(self.url('training_result')).content.decode()

    def test_only_filled_parts_not_repeated_in_general_solution(self):
        self.assertEqual(part_solutions(self.problem),
                         [{'label': 'а', 'text': 'Решение пункта а.'}])

    def test_result_page_shows_part_solution_in_both_designs(self):
        for v2 in (True, False):
            with self.subTest(v2=v2), override_settings(OLYMPIADS_V2=v2):
                html = self.finish()
                self.assertIn('Общее вступление.', html)
                self.assertIn('Решение пункта а.', html)
                self.assertEqual(html.count('Повтор пункта в.'), 1)

    def test_part_solution_shown_without_general_solution(self):
        self.problem.solution = ''
        self.problem.save(update_fields=['solution'])
        html = self.finish()
        self.assertEqual(html.count(HEAD), 2)
        self.assertIn('Решение пункта а.', html)

    def test_free_mode_shows_part_solution_only_after_submit(self):
        self.client.post(self.url('training_start'), {'timer': '0'})
        self.assertNotIn('Решение пункта а.',
                         self.client.get(self.url('training_take')).content.decode())
        item = next(i for i in engine.variant_items(self.kit)
                    if i.catalog_problem_id == self.problem.pk)
        self.client.post(self.url('training_item_submit'),
                         {'item_id': item.pk, 'solution_item_%d' % item.pk: 'моё'})
        self.assertIn('Решение пункта а.',
                      self.client.get(self.url('training_take')).content.decode())

    def test_hidden_review_hides_part_solutions_too(self):
        self.item.quality = 'flagged'
        self.item.quality_reasons = ['решение или критерии другой задачи']
        self.item.save()
        self.assertNotIn('Решение пункта а.', self.finish())
