"""04.12.2026: сомнение только в разборе или критериях тур не закрывает.

Тур закрыт (только PDF), если хоть одна позиция под вопросом по УСЛОВИЮ,
пунктам, ответу или ключу. Позиция под вопросом только по разбору или
критериям тур не закрывает, но её разбор и критерии после сдачи не
показываются. Неизвестная причина закрывает тур.
"""
from django.test import TestCase, override_settings
from django.urls import reverse

from olympiads import navigator
from olympiads import training_engine as engine
from olympiads.models import TrainingAttempt

from . import night_fixtures as fx


class ReasonScopeTests(TestCase):
    def test_scopes(self):
        scope = navigator.reason_scope
        self.assertEqual(scope('утренняя очередь P2: дефект без правки (solution)'), 'review')
        self.assertEqual(scope('утренняя очередь P2: правка не принята (criteria)'), 'review')
        self.assertEqual(scope('в очереди проверки человеком: P2 дефект без правки (criteria); '
                               'P2 дефект без правки (solution)'), 'review')
        self.assertEqual(scope('решение — копия условия с дописанным текстом'), 'review')
        self.assertEqual(scope('пара с задачей банка на разметке человеком: P1 пара: та же задача?'),
                         'neutral')
        # Условие, ответ, смесь со statement, P1 и неизвестное — закрывают тур.
        self.assertEqual(scope('утренняя очередь P2: дефект без правки (statement)'), 'task')
        self.assertEqual(scope('в очереди проверки человеком: P2 дефект без правки (solution); '
                               'P2 правка не принята (statement)'), 'task')
        self.assertEqual(scope('в очереди проверки человеком: P1 Claude не проверил; '
                               'P2 дефект без правки (criteria)'), 'task')
        self.assertEqual(scope('утренняя очередь P2: рисунок не вырезан (solution)'), 'review')
        self.assertEqual(scope('тест без ключа'), 'task')
        self.assertEqual(scope('ключ составлен редакцией, не жюри'), 'neutral')
        self.assertEqual(scope('пункты в условии не совпали с пунктами задачи'), 'task')
        self.assertEqual(scope('что-то новое'), 'task')

    def test_blocks_solving(self):
        self.assertFalse(navigator.blocks_solving([]))
        self.assertFalse(navigator.blocks_solving(['решение — копия условия с дописанным текстом']))
        self.assertTrue(navigator.blocks_solving(['решение — копия условия с дописанным текстом',
                                                  'тест без ключа']))


@override_settings(OLYMPIADS_PUBLIC=True, OLYMPIAD_AI_CHECK=False)
class ReviewOnlyTourTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vs')
        cls.final = fx.stage(cls.olymp)
        cls.review = fx.kit(cls.olymp, cls.final, '2025/26', tour='1', tasks=2)
        cls.task = fx.kit(cls.olymp, cls.final, '2024/25', tour='1', tasks=2)
        first = cls.review.items.order_by('order').first()
        first.quality = 'flagged'
        first.quality_reasons = ['утренняя очередь P2: дефект без правки (solution)']
        first.save()
        cls.flagged_problem = first.problem_id
        other = cls.task.items.order_by('order').first()
        other.quality = 'flagged'
        other.quality_reasons = ['утренняя очередь P2: дефект без правки (solution)',
                                 'тест без ключа']
        other.save()

    def url(self, name, variant):
        return reverse('olympiads:' + name, args=['vs', variant.pk])

    def test_review_only_flag_keeps_tour_open_task_flag_closes(self):
        self.assertTrue(navigator.tour_info(self.review)['solvable'])
        self.assertFalse(navigator.tour_info(self.task)['solvable'])
        html = self.client.get(reverse('olympiads:detail', args=['vs']),
                               {'all': 1, 'open': 'c%d' % self.review.pk}).content.decode()
        self.assertIn('/variant/%d/?mode=free' % self.review.pk, html)

    def test_start_allowed_and_review_hidden_after_finish(self):
        self.client.post(self.url('training_start', self.review), {'timer': '1'})
        self.assertTrue(TrainingAttempt.objects.filter(variant=self.review).exists())
        items = engine.variant_items(self.review)
        data = {'solution_item_%d' % i.pk: 'решение' for i in items}
        self.client.post(self.url('training_finish', self.review), data)
        html = self.client.get(self.url('training_result', self.review)).content.decode()
        self.assertIn(navigator.REVIEW_PENDING_NOTE, html)
        # Разбор второго (чистого) задания на месте, первого — нет.
        self.assertEqual(html.count('Разбор задачи</span>'), 1)

    def test_free_mode_hides_review_of_flagged_item_only(self):
        self.client.post(self.url('training_start', self.review), {'timer': '0'})
        items = engine.variant_items(self.review)
        flagged = next(i for i in items if i.catalog_problem.pk == self.flagged_problem)
        number = items.index(flagged) + 1
        self.client.post(self.url('training_item_submit', self.review),
                         {'item_id': flagged.pk, 'solution_item_%d' % flagged.pk: 'моё'})
        html = self.client.get(self.url('training_take', self.review) + '?task=%d' % number)
        html = html.content.decode()
        self.assertIn(navigator.REVIEW_PENDING_NOTE, html)
        self.assertNotIn('Разбор задачи</span>', html)


@override_settings(OLYMPIADS_PUBLIC=True, OLYMPIAD_AI_CHECK=False)
class EditorialKeyNoteTests(TestCase):
    """Решение владельца 16.12: тур, где ключ составила редакция (у жюри
    ответов нет), открыт, но вступление и итог говорят об этом прямо."""

    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vs')
        cls.final = fx.stage(cls.olymp)
        cls.kit = fx.kit(cls.olymp, cls.final, '2008/09', tour='1', tasks=2)
        cls.plain = fx.kit(cls.olymp, cls.final, '2009/10', tour='1', tasks=2)
        first = cls.kit.items.order_by('order').first()
        first.quality = 'flagged'
        first.quality_reasons = [navigator.EDITORIAL_KEY_REASON]
        first.save()

    def test_tour_open_and_note_shown_only_where_keys_are_editorial(self):
        info = navigator.tour_info(self.kit)
        self.assertTrue(info['solvable'])
        self.assertEqual(info['editorial_note'], navigator.EDITORIAL_KEYS_NOTE)
        self.assertEqual(navigator.tour_info(self.plain)['editorial_note'], '')
        html = self.client.get(reverse('olympiads:training_intro',
                                       args=['vs', self.kit.pk])).content.decode()
        self.assertIn('ответы составлены редакцией', html)
        html = self.client.get(reverse('olympiads:training_intro',
                                       args=['vs', self.plain.pk])).content.decode()
        self.assertNotIn('составлены редакцией', html)
