"""Находки живого замера 22.12.2026: внутренняя кухня в ответе, чужие слова, лишние круги, медленные
страницы, «график не издан» и «других задач нет» без оснований.

Фразы придуманы для тестов: ни переписки, ни работ учеников здесь нет.
"""
import datetime
import json
import threading
import uuid
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings

from catalog.assistant import guard, knowledge, prompts, web
from olympiads.models import Olympiad, OlympiadEvent, OlympiadStage, current_academic_year
from problems.ai import core
from problems.models import Topic
from problems.sections import V2_TOPIC_NAMES
from problems.tests.factories import make_problem

from .test_assistant_agent import _Agent, begun, call


class TextBetweenRoundsTests(_Agent):
    """Текст перед вызовом инструмента это «пойду поищу», а не ответ."""

    def test_words_before_a_tool_are_taken_back(self):
        events = self.ask('сколько 2+2?', ['Сейчас посчитаю на калькуляторе. ', call('calculate', expression='2+2')],
                          ['Выходит четыре.'])
        self.assertEqual(self.done(events)['reply'], 'Выходит четыре.')
        names = [n for n, _ in events]
        self.assertNotIn('retract', names)       # на экран эти слова и не попали (27.12.2026)
        self.assertEqual(''.join(d['text'] for n, d in events if n == 'delta'), 'Выходит четыре.')

    def test_words_with_cards_are_the_answer(self):
        p = make_problem('Монополист выбирает объём.', answer='5', difficulty=2)
        out = self.done(self.ask('дай задачу про монополиста', [call('search_tasks', words=['монополист'])],
                                 ['Начни с этой задачи. ', call('show_tasks', items=[{'id': p.pk, 'why': 'Разминка'}])],
                                 ['Лишний круг.']))
        self.assertEqual(out['reply'], 'Начни с этой задачи.')
        self.assertEqual([t['problem_id'] for t in out['tasks']], [p.pk])
        self.assertEqual(len(self.rounds), 2)

    def test_refused_cards_do_not_end_the_answer(self):
        out = self.done(self.ask('дай задачу', ['Вот задача. ', call('show_tasks', items=[{'id': 999999, 'why': 'x'}])],
                                 ['Подходящей не нашлось.']))
        self.assertEqual(out['reply'], 'Подходящей не нашлось.')

    def test_question_is_not_preceded_by_thinking_aloud(self):
        out = self.done(self.ask('P = 100 - Q', ['Условие неполное. Спрошу. ', call(
            'ask_choice', question='Что найти?', options=['Монополию', 'Конкуренцию'])]))
        self.assertEqual(out['reply'], 'Что найти?')


class QuestionTests(_Agent):
    def test_no_second_question_in_a_row(self):
        thread = str(uuid.uuid4())
        self.ask('P = 100 - Q, MC = 20', [call('ask_choice', question='Что найти?', options=['Монополию', 'Конкуренцию'])],
                 thread_id=thread)
        self.ask('А если MC = 40?', ['Беру монополию.'], thread_id=thread)
        self.assertNotIn('ask_choice', {s['function']['name'] for s in self.rounds[-1][1]})
        self.ask('Ясно', ['Хорошо.'], thread_id=thread)
        self.assertIn('ask_choice', {s['function']['name'] for s in self.rounds[-1][1]})

    def test_long_question_is_cut_by_sentence(self):
        long = 'Что тебе сейчас нужнее? ' + 'Могу подобрать и без ответа, если нажимать неудобно. ' * 5
        out = self.done(self.ask('что решить?', [call('ask_choice', question=long, options=['Микс', 'Спрос'])]))
        self.assertLessEqual(len(out['choices']['question']), 160)
        self.assertRegex(out['choices']['question'], r'[.?]$')


class ForeignWordsTests(SimpleTestCase):
    BAD = ('Вузы их公布 к 1 ноября. ', 'Уменьшить competitor\'а он не может. ', 'Обратиться в Оргкомитет МОвШI можно. ',
           'В равновесии firms получают нулевую прибыль. ', 'Поэтому himself ведёт себя агрессивнее. ')
    GOOD = ('Экспорт из Excel-таблицы и Telegram-канала. ', 'Он *price taker* на этом рынке. ', 'Потери (deadweight loss) растут. ',
            'Сайт vos.olimpiada.ru открыт. ', 'Кривая $MR$ и функция $\\text{profit} = 5$ рядом. ', 'По данным BBC и IEO это так. ',
            'Это «consumer surplus» по-английски. ', 'Модель AD–AS и n-я фирма. ', 'Команда `print` здесь. ')

    def test_foreign_piece_is_not_shown_once(self):
        for piece in self.BAD:
            gate = guard.Gate()
            self.assertEqual((gate.feed(piece + 'Д'), gate.bad), ([], 'language'), piece)

    def test_usual_terms_pass(self):
        for piece in self.GOOD:
            gate = guard.Gate()
            self.assertEqual((''.join(gate.feed(piece + 'Д')), gate.bad), (piece, ''))

    def test_second_time_answer_is_not_cut(self):
        gate = guard.Gate()
        gate.feed(self.BAD[0] + 'Д')
        gate.retry()
        self.assertEqual(''.join(gate.feed(self.BAD[0] + 'Д')), 'Вузы их к 1 ноября. ')
        self.assertEqual(gate.bad, '')

    def test_student_may_quote_it(self):
        gate = guard.Gate(known='что значит 公布?')
        self.assertEqual(''.join(gate.feed('Слово 公布 значит «объявить». Д')), 'Слово 公布 значит «объявить». ')


class ForeignRetryTests(_Agent):
    def test_model_continues_and_a_leak_is_still_guarded(self):
        out = self.done(self.ask('что такое MR?', ['Это выручка. ', 'Она 公布 падает. '], ['Она падает.']))
        self.assertEqual(out['reply'].split(), 'Это выручка. Она падает.'.split())
        self.assertEqual(self.rounds[1][0][-1]['content'], prompts.AGENT_RETRY['language'])


    def test_one_phrase_is_said_in_russian_without_a_new_round(self):
        said = []

        def reply(system, text):
            said.append((system[0], text))
            return 'Она падает при Q = 5.'
        with override_settings(AI_FAKE_REPLY=reply):
            out = self.done(self.ask('что такое MR?', ['Это выручка. ', 'Она 公布 падает при Q = 5. ', 'Проверь край.']))
        self.assertEqual(out['reply'], 'Это выручка. Она падает при Q = 5. Проверь край.')
        self.assertEqual(said, [(prompts.RUSSIAN, 'Она 公布 падает при Q = 5.')])
        self.assertEqual(len(self.rounds), 1)

    def test_phrase_with_another_number_is_not_taken(self):
        with override_settings(AI_FAKE_REPLY=lambda system, text: 'Она падает при Q = 6.'):
            out = self.done(self.ask('что такое MR?', ['Это выручка. ', 'Она 公布 падает при Q = 5. '], ['Она падает.']))
        self.assertEqual((out['reply'].split(), len(self.rounds)), ('Это выручка. Она падает.'.split(), 2))


class PagesTests(_Agent):
    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()
        self.hits = [{'url': 'https://news.example/%d' % n, 'title': 'Новость %d' % n, 'snippet': 'Ставка', 'official': False,
                      'published': '', 'host': 'news.example'} for n in range(4)]

    def web(self, read, *rounds):
        with begun(self.hits), \
                mock.patch.object(web, 'read_url', side_effect=read) as self.read:
            return self.done(self.ask('какая ставка?', *rounds))

    @staticmethod
    def page(url, **_):
        return {'url': url, 'host': 'news.example', 'official': False, 'title': 'Новость', 'text': 'Ставка 15 %.'}

    def test_search_brings_two_first_pages_open(self):
        out = self.web(self.page, [call('web_search', query='ставка')], ['Ставка 15 % [1].'])
        got = json.loads(self.rounds[1][0][-1]['content'])
        self.assertEqual([p['source'] for p in got['opened']], [1, 2])
        self.assertIn('Ставка 15 %', got['opened'][0]['text'])
        self.assertEqual([s['url'] for s in out['sources']], ['https://news.example/0'])

    def test_dead_page_is_not_a_source(self):
        def dead(url, **_):
            raise web.Refused('timeout')
        out = self.web(dead, [call('web_search', query='ставка')], ['Ставка 15 % [1].'])
        self.assertEqual(json.loads(self.rounds[1][0][-1]['content'])['opened'], [])
        self.assertEqual(out['sources'], [])
        self.assertNotIn('[1]', out['reply'])

    def test_pages_of_one_round_open_together(self):
        meet = threading.Barrier(2, timeout=5)

        def slow(url, **kw):
            meet.wait()   # по очереди сюда второй не придёт, и барьер сломается
            return self.page(url)
        self.web(slow, [call('web_read', url='https://vos.olimpiada.ru/%d' % n, find='x') for n in range(2)], ['Готово.'])
        self.assertEqual([json.loads(m['content'])['source'] for m in self.rounds[1][0][-2:]], [1, 2])


class CatalogClaimTests(_Agent):
    def setUp(self):
        super().setUp()
        topic, _ = Topic.objects.get_or_create(name=V2_TOPIC_NAMES[8])
        for level in (1, 1, 2, 3, 4, 5, 5):
            make_problem('Монополист, уровень %d.' % level, answer='1', difficulty=level).topics.add(topic)

    def found(self, **args):
        self.ask('подбери три задачи на монополию', [call('search_tasks', topics=[8], count=3, **args)], ['Вот.'])
        return json.loads(self.rounds[-1][0][-1]['content'])

    def test_model_knows_what_else_is_there(self):
        self.assertEqual(self.found()['fits_by_level'], {'1': 2, '2': 1, '3': 1, '4': 1, '5': 2})

    def test_plain_request_gets_different_levels(self):
        levels = [t['difficulty'] for t in self.found()['found']]
        self.assertEqual(levels, sorted(levels))
        self.assertLessEqual(levels[0], 2)
        self.assertGreater(len(set(levels)), 2)


class DatesTests(TestCase):
    def facts(self, **event):
        olympiad = Olympiad.objects.filter(slug='vsosh').first() or Olympiad.objects.create(
            slug='vsosh', name_full='ВсОШ по экономике', name_short='ВсОШ', is_published=True)
        olympiad.is_published = True
        olympiad.save()
        olympiad.events.all().delete()
        stage = olympiad.stages.filter(code='reg').first() or OlympiadStage.objects.create(
            olympiad=olympiad, code='reg', name='Региональный этап', order=3)
        OlympiadEvent.objects.create(olympiad=olympiad, stage=stage, kind='stage', academic_year=current_academic_year(), **event)
        return knowledge.facts('ВсОШ', stage='региональный')

    def test_unknown_date_is_not_a_missing_order(self):
        got = self.facts(date_status='awaiting', approx_text='Январь. График ещё не издан.')
        self.assertIn('могли уже объявить', got['note'])

    def test_known_date_needs_no_note(self):
        got = self.facts(date_status='confirmed', date_start=datetime.date(2027, 1, 26))
        self.assertNotIn('note', got)


class EffortTests(_Agent):
    def test_answers_are_thought_through(self):
        with mock.patch.object(core, 'converse', side_effect=core.converse) as spy:
            self.ask('как работает потоварный налог?', ['Так.'])
        self.assertEqual(spy.call_args.kwargs['effort'], 'high')


class PagesRightsTests(_Agent):
    def test_pupil_opens_nothing(self):
        with mock.patch.object(web, 'read_url') as read:
            self.ask('открой страницу', [call('web_read', url='https://vos.olimpiada.ru/1', find='x')], ['Не могу.'])
        read.assert_not_called()

    def test_pages_of_one_answer_are_limited(self):
        self.user.is_staff = True
        self.user.save()
        with mock.patch.object(web, 'read_url', side_effect=PagesTests.page) as read:
            self.ask('открой', [call('web_read', url='https://vos.olimpiada.ru/%d' % n, find='x') for n in range(9)], ['Всё.'])
        self.assertEqual(read.call_count, 6)
        answers = [json.loads(m['content']) for m in self.rounds[1][0][-9:]]
        self.assertEqual([bool(a.get('error')) for a in answers], [False] * 6 + [True] * 3)
