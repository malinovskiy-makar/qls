"""Дефекты, которые нельзя перенести в новый движок (22.12.2026): своё условие, право на разбор,
один пункт, подбор по уровням и источнику, ответы не по вопросу.

Фразы придуманы для тестов: ни переписки, ни работ учеников здесь нет.
"""
import json
import uuid
from unittest import mock

from django.test import SimpleTestCase, TestCase

from catalog.assistant import finder, library, source_check, tools
from problems.models import Problem, ProblemPart, Source, SourceReference, Topic
from problems.sections import V2_TOPIC_NAMES
from problems.tests.factories import make_problem

from .test_assistant import CANARY_KEY, CANARY_SOLUTION
from .test_assistant_agent import _Agent, call


class FullSolutionRightTests(SimpleTestCase):
    """Авторское решение открывает только просьба о нём, а не упоминание."""

    ASKED = ('Дай, пожалуйста, полный разбор', 'Сдаюсь. Покажи решение целиком', 'Можешь разобрать задачу до конца?',
             'Хочу посмотреть решение полностью', 'Я пробовал сам, не вышло. Реши полностью',
             'Сам не справился, распиши решение от начала до конца', 'Проверь мой ответ и дай полное решение',
             'Нужен разбор всей задачи', 'Реши только пункт б', 'Разбери вторую', 'Давай уже всё решение',
             'Напиши полностью, как это решается', 'Полное решение, пожалуйста', 'Давай разбор', 'Решение покажи',
             'Можешь показать решение?', 'Дай уже ответ', 'Объясни всю задачу целиком', 'Полный разбор пункта а')
    NOT_ASKED = ('Полное решение я уже видел, непонятна вторая строка', 'У меня есть разбор целиком, откуда там двойка?',
                 'Не показывай решение целиком', 'Дорешаю до конца сам, проверь только начало',
                 'Почему ты сразу показал полное решение?', 'Зачем нужен полный разбор, если есть критерии?',
                 'Что делает кнопка «Реши полностью»?', 'Моё полное решение ниже, найди ошибку',
                 'Если попрошу решить целиком, ты сможешь?', 'Надо ли расписывать решение полностью на регионе?',
                 'Разбери мою строку', 'Распиши, что значит MR', 'Полный разбор пока не нужен',
                 'Можно без полного разбора, одну идею', 'Чем закончилось полное решение, я не помню',
                 'За полное решение сколько баллов дают?', 'Решение полностью совпало с твоим?',
                 'Хочу решить до конца самостоятельно', 'Учитель разобрал задачу целиком, а я не понял')

    def test_direct_request_opens(self):
        self.assertEqual([t for t in self.ASKED if not tools.full_asked(t)], [])

    def test_mention_does_not_open(self):
        self.assertEqual([t for t in self.NOT_ASKED if tools.full_asked(t)], [])


class OwnConditionTests(_Agent):
    """Ученик решает по своему листку: эталон карточки к его условию не относится."""

    def own(self, thread):
        self.ask('У меня на листке другое условие: Q = 2√L', [call('own_condition', on=True)], ['Решаем по твоему.'],
                 thread_id=thread, context_token=self.token())

    def token(self):
        from catalog.assistant import context
        return context.issue(self.user, self.problem)['context_token']

    def test_card_key_is_not_mixed_in_later(self):
        thread = str(uuid.uuid4())
        self.own(thread)
        for _ in range(4):   # поправка давно ушла из шести сообщений
            self.ask('понятно', ['Угу.'], thread_id=thread, context_token=self.token())
        before = len(self.rounds)
        out = self.done(self.ask('Дай полное решение', [call('task_solution', id=self.problem.pk)], ['Решаю.'],
                                 thread_id=thread, context_token=self.token(), explicit_action='solve'))
        sent = json.dumps(self.rounds[before:], ensure_ascii=False)
        self.assertNotIn(CANARY_KEY, sent)
        self.assertNotIn(CANARY_SOLUTION, sent)
        self.assertTrue(self.state()['own_condition'])
        self.assertTrue([n for n in out['notes'] if 'по твоему условию' in n], out['notes'])

    def test_back_to_the_card(self):
        thread = str(uuid.uuid4())
        self.own(thread)
        self.ask('Вернёмся к карточке', [call('own_condition', on=False)], ['Хорошо.'], thread_id=thread,
                 context_token=self.token())
        self.ask('Дай полное решение', [call('task_solution', id=self.problem.pk)], ['Вот.'], thread_id=thread,
                 context_token=self.token())
        self.assertNotIn('own_condition', self.state())
        self.assertIn(CANARY_SOLUTION, json.dumps(self.result(), ensure_ascii=False))

    def test_other_task_and_other_talk_start_clean(self):
        thread = str(uuid.uuid4())
        self.own(thread)
        self.ask('а тут что?', ['Да.'], context_token=self.token())
        self.assertNotIn('own_condition', self.state())
        self.problem = make_problem('Другая задача про издержки.', answer='3')
        self.ask('а тут что?', ['Да.'], thread_id=thread, context_token=self.token())
        self.assertNotIn('own_condition', self.state())


class OnePartTests(_Agent):
    def setUp(self):
        super().setUp()
        self.task = make_problem('Спрос Q = 12 - P.', answer='', solution='Общий текст КАНАРЕЙКА-ВСЁ')
        for n, (label, answer) in enumerate((('а', '6'), ('б', '32'), ('в', '9'))):
            ProblemPart.objects.create(problem=self.task, label=label, statement='Пункт %s' % label, answer=answer,
                                       solution='КАНАРЕЙКА-%d' % n)

    def solution(self, text, **args):
        self.ask(text, [call('task_solution', id=self.task.pk, **args)], ['Вот.'])
        return self.result()[0]

    def test_only_the_asked_part(self):
        got = json.dumps(self.solution('Реши полностью пункт б', part='Б)'), ensure_ascii=False)
        self.assertIn('КАНАРЕЙКА-1', got)
        for other in ('КАНАРЕЙКА-0', 'КАНАРЕЙКА-2', 'КАНАРЕЙКА-ВСЁ'):
            self.assertNotIn(other, got)

    def test_missing_part_is_named(self):
        got = self.solution('Реши полностью пункт г', part='г')
        self.assertIn('а, б, в', got['error'])

    def test_whole_task_gives_all_parts(self):
        self.assertEqual(len(self.solution('Реши задачу полностью')['parts']), 3)


def _req(**extra):
    return dict({'count': 5, 'topics': [], 'terms': ['спрос'], 'must': [], 'avoid': [], 'order': '', 'grade': '',
                 'stage': '', 'olympiad': '', 'similar': False, 'level': None, 'broad': True}, **extra)


class SelectTests(TestCase):
    def many(self, n, difficulty):
        Problem.objects.bulk_create([Problem(statement='Спрос на товар %d.' % i, difficulty=difficulty,
                                             status=Problem.Status.PUBLISHED) for i in range(n)])

    def test_ladder_takes_every_level(self):
        self.many(15, 1)
        for level in (2, 3, 4, 5):
            make_problem('Спрос, уровень %d.' % level, difficulty=level)
        found, _, _ = finder.select(_req(order='ladder'))
        self.assertEqual([p.difficulty for p in found], [1, 2, 3, 4, 5])

    def test_ladder_sees_levels_behind_the_slice(self):
        self.many(420, 1)
        make_problem('Спрос посложнее.', difficulty=5)
        found, _, _ = finder.select(_req(order='ladder', count=2))
        self.assertEqual([p.difficulty for p in found], [1, 5])

    def test_harder_than_shown_is_found_behind_the_slice(self):
        self.many(401, 1)
        hard = make_problem('Спрос посложнее.', difficulty=5)
        shown = Problem.objects.filter(difficulty=1).first()
        found, _, notes = finder.select(_req(order='hard'), shown={shown.pk: 1})
        self.assertEqual([p.pk for p in found], [hard.pk], notes)

    def test_plan_without_a_topic_skips_other(self):
        """«Полтора часа, что решить?»: тема «Другое» (площади прямоугольников) в план не идёт сама."""
        other, demand = (Topic.objects.create(name=V2_TOPIC_NAMES[n], slug='t%d' % n) for n in (29, 3))
        make_problem('Площади прямоугольников.').topics.add(other)
        right = make_problem('Спрос и предложение.')
        right.topics.add(demand)
        found, _, _ = finder.select(_req(count=3, terms=[], broad=True))
        self.assertEqual([p.pk for p in found], [right.pk])

    def test_same_task_from_two_sources_comes_once(self):
        text = 'Монополист продаёт билеты в театр, спрос задан функцией, найдите цену, выпуск, прибыль театра%s'
        first = make_problem(text % '', difficulty=2)
        twin = make_problem(text % ' и поясните', difficulty=3)
        other = make_problem('Спрос на рынке монополиста упал: сравните излишки покупателей до и после рекламы.', difficulty=4)
        found, _, _ = finder.select(_req(order='ladder', terms=['монополист'], count=2))
        self.assertEqual(len(found), 2)
        self.assertIn(found[0].pk, (first.pk, twin.pk), 'равные перемешаны: любая из двух, но одна')
        self.assertEqual(found[1].pk, other.pk)

    def test_topic_ladder_ends_with_a_joint_task(self):
        demand, tax = (Topic.objects.create(name=V2_TOPIC_NAMES[n], slug='j%d' % n) for n in (3, 5))
        for i in range(12):
            make_problem('Спрос и предложение, рынок номер %d.' % i, difficulty=1 + i % 5).topics.add(demand)
        joint = make_problem('Спрос и предложение на рынке, где вводят налог и квоту.', difficulty=5)
        joint.topics.add(demand, tax)
        found, _, _ = finder.select(_req(order='ladder', terms=[], topics=[3]))
        self.assertEqual((len(found), found[-1].pk), (5, joint.pk))
        self.assertEqual(len({p.pk for p in found}), 5)

    def test_stage_and_grade_are_exact_when_marked(self):
        vsosh = Source.objects.create(name='Всероссийская олимпиада')
        plain = [make_problem('Спрос, задача без отметки %d.' % i) for i in range(3)]
        right = make_problem('Спрос на регионе.')
        SourceReference.objects.create(problem=right, source=vsosh, stage='Региональный этап', grade='9')
        # Класс от одной привязки, этап от другой: вместе они нужного не означают.
        mixed = plain[0]
        SourceReference.objects.create(problem=mixed, source=vsosh, stage='Региональный этап', grade='11')
        SourceReference.objects.create(problem=mixed, source=vsosh, stage='Школьный этап', grade='9')
        found, _, notes = finder.select(_req(count=3, olympiad='Всерос', stage='регион', grade='9'))
        self.assertEqual([p.pk for p in found], [right.pk])
        self.assertTrue([n for n in notes if 'отметк' in n.lower()], notes)


class OffTopicAnswerTests(SimpleTestCase):
    """Проверка по источнику отвечает только на то, что в пункте написано."""

    def test_mos_rule_is_silent_on_other_questions(self):
        for q in ('мош 2026/27, сколько человек в моем классе пишет', 'мош 2026/27, сколько времени ехать до площадки',
                  'мош 2026/27, проверь мою задачу про монополию', 'мош 2026/27, когда проверка документов',
                  'мош 2026/27, кто подает апелляцию', 'мош 2026/27, какой калькулятор взять в 9 класс'):
            self.assertEqual(source_check._mos_rule(q)[2], '', q)

    def test_mos_rule_still_answers_its_own(self):
        for q, point in (('8 из 20 в первом туре мош, проверят второй?', '3.7.2'), ('сколько длится второй тур финала мош', '3.8'),
                         ('могут ли снизить балл на апелляции мош', '3.20')):
            self.assertEqual(source_check._mos_rule(q)[1], point, q)
        self.assertIn('Класс участия', source_check._mos_rule('можно ли на мош писать за 11 класс')[2])

    def test_spring_school_is_not_a_summer_one(self):
        rows = {'lore.jsonl': [
            {'id': '1', 'title': 'Летняя школа', 'tags': 'школа регистрация летняя', 'claim': 'x', 'url': 'https://a.ru'},
            {'id': '2', 'title': 'Весенняя школа', 'tags': 'школа весенняя', 'claim': 'y', 'url': 'https://b.ru'}]}
        with mock.patch.object(library.evidence, '_jsonl', lambda name: rows.get(name, [])), \
                mock.patch.object(library.evidence, 'enabled', return_value=True), \
                mock.patch.object(library.evidence, 'glossary', return_value=[]), \
                mock.patch.dict(library._CACHE, clear=True):
            found = library.search('регистрация на весеннюю школу', 'olympiad')
        self.assertEqual([f['title'] for f in found], ['Весенняя школа'])
