"""Скорость помощника (26.12.2026): меньше кругов модели и никаких ожиданий по очереди. Сети и денег нет.

Замер 22.12.2026: круг модели 5,5 с, один поиск со страницами 8,9 с, два в одном круге 12 с, у подборки
третий круг уходил только на две фразы к карточкам.
"""
import datetime
import json
import socket
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings

from catalog.assistant import agent, guard, knowledge, policy, prompts, tools, web
from olympiads.models import Olympiad, OlympiadEvent, OlympiadStage, current_academic_year
from problems.ai import core, providers, talk
from problems.models import AiUsageLog, AssistantReservation, ProblemPart, Topic
from problems.models_platform import ChatTurn
from problems.sections import V2_TOPIC_NAMES
from problems.tests.factories import make_problem

from .test_assistant_agent import _Agent, begun, call
from .test_assistant_web import QUESTION, WEB_ON, Transport


def hit(url, official=False):
    return {'url': url, 'title': 'Страница', 'snippet': 'Текст', 'official': official, 'published': '',
            'host': web.host_of(url)}


def page(url, **_):
    return {'url': url, 'host': web.host_of(url), 'official': web.is_official(web.host_of(url)), 'title': 'Страница',
            'text': 'Ставка 15 %.'}


class _Staff(_Agent):
    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()


class HoldTests(_Agent):
    """Слова перед вызовом инструмента ученик не видит вовсе: раньше итог или приговор мелькал на экране и пропадал."""

    LAST = 'Выпуск равен 40, цена 60.'
    SUM = {'given': ['100 - 2Q = 20'], 'find': 'solve'}

    def on_screen(self, text, *rounds, **extra):
        events = self.ask(text, *rounds, **extra)
        self.done(events)
        return ''.join(d['text'] for n, d in events if n == 'delta'), [n for n, _ in events]

    def test_nothing_is_shown_before_the_first_sum(self):
        for text, said in (('Реши: монополист, P = 100 - Q, MC = 20.', 'Тогда $Q = 40$. ' * 30),
                           ('Я решил так: MR = 100 - Q, Q = 80. Норм?', 'Формула неверна. ' * 30),
                           ('когда финал высшей пробы по экономике?', 'Финал пройдёт 7 марта. ' * 30)):
            shown, names = self.on_screen(text, [said, call('calculate', **self.SUM)], [self.LAST])
            self.assertEqual(shown, self.LAST, text)
            self.assertNotIn('retract', names)

    def test_open_card_hint_and_check_are_held_even_after_the_sums(self):
        said = 'Тогда выпуск равен сорока, а цена шестидесяти. ' * 8
        for extra in ({'action': 'solve'}, {'action': 'hint'}, {'action': 'check'}, {'action': 'explain'}, {}):
            shown, names = self.on_screen('почему так?', [said, call('get_task', id=self.problem.pk)], [said, call('calculate', **self.SUM)],
                                          [said, call('calculate', expression='2+2')], ['Начни с выручки.'], problem_id=self.problem.pk, **extra)
            self.assertNotIn('сорока', shown, extra)
            self.assertNotIn('retract', names, extra)

    def test_words_without_numbers_are_held_too(self):
        said = 'Да, всё верно, ход правильный. ' * 10
        for text in ('я приравнял цену к предельным издержкам, верно?', 'посмотри моё решение', 'норм?', 'дай идею, но не решай',
                     'когда вышка?', 'объясни, почему у меня эластичность не сошлась'):
            shown, _ = self.on_screen(text, [said, call('own_condition')], [said, call('calculate', **self.SUM)], [self.LAST])
            self.assertEqual(shown, self.LAST, text)

    def test_model_is_told_that_the_text_was_not_seen(self):
        self.on_screen('посмотри моё решение', ['Сверяю строки по порядку. ' * 10, call('calculate', **self.SUM)], [self.LAST])
        self.assertEqual(self.rounds[-1][0][-1]['content'], prompts.AGENT_UNSEEN)

    def test_time_is_up_before_the_sums(self):
        def late():
            time.sleep(0.3)                      # показ идёт в другом потоке: пусть заберёт первые фразы
            turn.started -= agent.TURN_SECONDS

        with self.script(['Формула неверна. ', 'Дальше так. ', late, 'Хвост.', 'Хвост.']):
            turn = agent.open_turn(self.user, {'text': 'посмотри моё решение', 'turn_uuid': str(uuid.uuid4())}, 'home')
            for name, out in turn.events():
                self.assertNotEqual(name, 'delta')
        self.assertEqual((name, out['reply']), ('error', agent.UNCHECKED_TEXT))

    def test_short_words_before_a_call_are_not_shown_later_either(self):
        shown, _ = self.on_screen('Объясни эластичность и дай пример', [call('calculate', **self.SUM)],
                             ['Ещё раз проверю.', call('calculate', expression='2+2')], [self.LAST])
        self.assertEqual(shown, self.LAST)

    def test_theory_goes_out_without_waiting_for_the_end(self):
        said = ['Эластичность показывает, как спрос отвечает на цену. '] * 12
        events = self.ask('что такое эластичность?', said)
        self.assertEqual(self.done(events)['reply'].count('Эластичность'), 12)
        first = next(i for i, (n, _) in enumerate(events) if n == 'delta')
        self.assertLess(sum(n == 'delta' for n, _ in events[first:first + 5]), 12)
        self.assertGreater(sum(n == 'delta' for n, _ in events), 5)

    def test_long_text_before_a_late_call_is_taken_back(self):
        long = 'Эластичность показывает, как спрос отвечает на цену. ' * 12
        events = self.ask('что такое эластичность?', [long, call('calculate', expression='2+2')], ['Готово.'])
        self.assertEqual(self.done(events)['reply'], 'Готово.')
        self.assertIn('retract', [n for n, _ in events])


class TasksAheadTests(_Agent):
    def setUp(self):
        super().setUp()
        self.found = [make_problem('Монополист выбирает выпуск, задача %d.' % n, answer='5', difficulty=n) for n in (1, 2, 3)]
        self.topic(8, *self.found)

    def test_plain_request_is_searched_before_the_model(self):
        ask = [call('show_tasks', intro='Две задачи про монополию.', items=[{'id': p.pk, 'why': 'главная тема'} for p in self.found[:2]])]
        out = self.done(self.ask('подбери 2 задачи на монополию', ask))
        ready = self.state(0)['search_tasks']
        self.assertGreaterEqual(len(ready['found']), 2)
        self.assertEqual((ready['asked_count'], len(out['tasks']), len(self.rounds)), (2, 2, 1))
        self.assertEqual(out['reply'], 'Две задачи про монополию.')

    def test_unclear_request_is_left_to_the_model(self):
        for text in ('подбери задачи', 'подбери задачу, похожую на монополию с налогом', 'дай ещё 2 задачи на монополию', 'что такое монополия?',
                     'когда регион и дай 2 задачи на монополию'):
            self.ask(text)
            self.assertNotIn('search_tasks', self.state(), text)

    def topic(self, number, *problems, **fields):
        topic = Topic.objects.get_or_create(name=V2_TOPIC_NAMES[number], defaults={'slug': 'v2-%d' % number})[0]
        for p in problems:
            p.topics.add(topic)
            for key, value in fields.items():
                setattr(p, key, value)
            p.save()
        return {p.pk for p in problems}

    def ahead(self, text):
        self.ask(text)
        ready = self.state().get('search_tasks')
        return ready and {t['id'] for t in ready['found']}

    def test_topic_name_is_not_searched_as_words(self):
        """Копия банка 27.12.2026: на «внешние эффекты» пришёл вклад, который «эффективнее»."""
        ours = self.topic(11, *[make_problem('Завод %d загрязняет реку.' % n, answer='1') for n in range(2)])
        make_problem('Какой вклад эффективнее?', answer='1')
        make_problem('В своём регионе завод один.', answer='1')
        self.assertEqual(self.ahead('подбери 2 задачи с региона на внешние эффекты'), ours)

    def test_narrow_word_stands_in_the_task(self):
        subsidy = self.topic(10, *[make_problem('Государство платит субсидию %d.' % n, answer='1') for n in range(3)])
        tax = self.topic(10, make_problem('Подоходный налог 13.', answer='1'))
        self.assertEqual(self.ahead('дай 3 задачи на субсидии'), subsidy)
        self.assertEqual(self.ahead('дай 4 задачи на субсидии'), subsidy | tax, 'не хватило: добираем темой')

    def test_no_tests_means_the_kind_of_task(self):
        kept = self.topic(6, *[make_problem('Издержки фирмы, номер %d.' % n, answer='1') for n in range(2)])
        self.topic(6, make_problem('Верно ли, что издержки растут?', answer='да'), problem_type='верно_неверно')
        self.assertEqual(self.ahead('дай 2 задачи на издержки без тестов'), kept)

    def test_minutes_without_a_number_start_from_the_short(self):
        self.topic(8, *[make_problem('Монополия, вариант %d.' % n, answer='1', difficulty=5) for n in range(2)])
        found = self.ahead('подбери задачи на монополию на 25 минут')
        self.assertEqual(found, {p.pk for p in self.found[:2]}, '8 и 12 минут, а не одна на 35')

    def test_ban_that_is_not_plain_goes_to_the_model(self):
        self.topic(8, *[make_problem('Монополия и ценовая дискриминация, номер %d.' % n, answer='1') for n in range(6)])
        for text in ('дай 3 задачи на монополию без ценовой дискриминации', 'дай 3 задачи на монополию, кроме дискриминации',
                     'дай 3 задачи на монополию, только не дискриминация', 'дай 3 задачи на монополию, не тесты',
                     'дай 3 задачи на монополию, дискриминацию уже решал', 'дай 3 задачи на монополию, дискриминации не надо',
                     'дай 3 задачи на монополию, дискриминация достала', 'дай 3 задачи на монополию, где дискриминация пройдена',
                     'дай 3 задачи на монополию и дискриминацию', 'дай 3 задачи на монополию без картинок', 'дай 3 задачи на торговлю без пошлин'):
            self.assertIsNone(self.ahead(text), text)
        self.assertEqual(self.ahead('дай 3 задачи на монополию без дискриминации'), {p.pk for p in self.found})

    def test_banned_word_in_a_part(self):
        tax = make_problem('Монополия без подвоха.', answer='1')
        ProblemPart.objects.create(problem=tax, label='в', statement='Введён Налог 5. Найдите цену.', answer='7')
        self.topic(8, tax)
        for _ in range(3):
            self.assertEqual(self.ahead('дай 3 задачи на монополию без налогов'), {p.pk for p in self.found})

    def test_need_with_number_and_adjective(self):
        self.topic(8, *self.found)
        self.assertEqual(self.ahead('нужны 3 простые задачи на монополию'), {p.pk for p in self.found})
        self.assertIsNone(policy._RX['find'].search('хочу решить эту задачу с тобой'))

    def test_too_few_found(self):
        self.ask('подбери 9 задач на монополию')
        self.assertNotIn('search_tasks', self.state())


class SearchTogetherTests(_Staff):
    def test_searches_of_one_round_go_together(self):
        meet = threading.Barrier(2, timeout=5)      # по очереди второй сюда не придёт, и барьер сломается
        with begun(lambda q: [hit('https://news.example/%s' % q)], slow=lambda q: meet.wait()), \
                mock.patch.object(web, 'read_url', side_effect=page):
            self.done(self.ask('ставка?', [call('web_search', query='a'), call('web_search', query='b')], ['Готово.']))
        got = self.result()
        self.assertEqual([g['results'][0]['url'] for g in got], ['https://news.example/a', 'https://news.example/b'])
        self.assertEqual([len(g['opened']) for g in got], [1, 1])

    def test_one_refusal_does_not_spoil_the_other(self):
        def hits(query):
            if query == 'a':
                raise web.Refused('network_URLError')
            return [hit('https://news.example/b')]
        with begun(hits), mock.patch.object(web, 'read_url', side_effect=page):
            self.done(self.ask('ставка?', [call('web_search', query='a'), call('web_search', query='b')], ['Готово.']))
        self.assertIn('error', self.result()[0])
        self.assertEqual(len(self.result()[1]['opened']), 1)

    def test_query_is_compared_with_a_condition_read_in_the_same_round(self):
        with begun([]) as begin:
            self.ask('найди решение', [call('get_task', id=self.problem.pk),
                                       call('web_search', query='Монополист продаёт двум группам. Найди цену')], ['Нет.'])
        begin.assert_not_called()

    def test_pupil_searches_nothing(self):
        self.user.is_staff = False
        self.user.save()
        with begun([]) as begin:
            self.ask('ставка?', [call('web_search', query='a')], ['Нет.'])
        begin.assert_not_called()


class SlowPageTests(TestCase):
    """Медленный сайт не держит ответ, если нужная страница уже открыта."""

    def opened(self, first, second, slow):
        box = tools.Toolbox(user=None, turn=None, text='ставка?')
        free = threading.Event()

        def read(url):
            if url == slow:
                free.wait(5)
            return page(url)
        pool = ThreadPoolExecutor(2)
        box._pages = {url: pool.submit(read, url) for url in (first, second)}
        started = time.monotonic()
        try:
            with mock.patch.object(tools, 'OPEN_GRACE', 0.05):
                got = box._opened([first, second], time.monotonic() + 1)
        finally:
            free.set()
            pool.shutdown()
        return [p['url'] for p in got], time.monotonic() - started

    def test_official_page_is_enough(self):
        good, slow = 'https://vos.olimpiada.ru/1', 'https://news.example/1'
        got, seconds = self.opened(good, slow, slow)
        self.assertEqual(got, [good])
        self.assertLess(seconds, 0.9)

    def test_official_page_is_waited_for(self):
        fast, slow = 'https://news.example/1', 'https://vos.olimpiada.ru/1'
        got, seconds = self.opened(slow, fast, slow)
        self.assertEqual(got, [fast])
        self.assertGreater(seconds, 0.9)


class ReadOnceTests(_Staff):
    """Замер 26.12.2026: страница, которая не открылась, держала круг 13 и 18 секунд, и её просили дважды."""

    URL = 'https://vos.olimpiada.ru/1'

    def test_slow_page_gives_up_in_time(self):
        free = threading.Event()
        with mock.patch.object(web, 'read_url', side_effect=lambda url, **_: free.wait(5)), \
                mock.patch.object(tools, 'READ_WAIT', 0.05):
            started = time.monotonic()
            self.ask('открой', [call('web_read', url=self.URL, find='x')], ['Не открылась.'])
            seconds = time.monotonic() - started
            free.set()
        self.assertIn('не ответил вовремя', self.result()[0]['error'])
        self.assertLess(seconds, 4)

    def test_dead_page_is_not_loaded_again(self):
        with mock.patch.object(web, 'read_url', side_effect=web.Refused('timeout')) as read:
            self.ask('открой', [call('web_read', url=self.URL, find='x')], [call('web_read', url=self.URL, find='y')], ['Нет.'])
        self.assertEqual(read.call_count, 1)
        self.assertTrue(all('error' in r for r in self.result()))

    def test_model_knows_when_the_page_is_whole(self):
        long = 'Строка про ставку.\n' * 400
        for text, whole in (('Ставка 15 %.', True), (long, False)):
            with begun([hit(self.URL, True)]), mock.patch.object(web, 'read_url', return_value=dict(page(self.URL), text=text)):
                self.ask('ставка?', [call('web_search', query='ставка')], ['Вот.'])
            self.assertIs(self.result()[0]['opened'][0]['whole'], whole)


class FootnoteTests(TestCase):
    """Сноска ставится на страницу, где число есть (замер 26.12.2026: порог 40 % сослался на чужой документ)."""

    PAGES = {1: 'Олимпиада № 40 в перечне, 2027 год', 2: 'Второй тур проверяют при 40 % и больше', 3: 'Норма 27 093 ₽'}

    def say(self, text):
        gate = guard.Gate(sources=lambda: 4, figures={n: guard.figures(t) for n, t in self.PAGES.items()})
        return ''.join(gate.feed(text) + gate.flush()), gate.cited

    def test_number_leads_to_its_own_page(self):
        self.assertEqual(self.say('Нужно не меньше 40 % [1].'), ('Нужно не меньше 40 % [2].', {2}))
        self.assertEqual(self.say('Это $27\\,093$ рубля [2].'), ('Это $27\\,093$ рубля [3].', {3}))

    def test_right_or_unknown_note_stays(self):
        for text, n in (('Нужно 40 % [2].', 2), ('Нужно 55 % [1].', 1), ('Правило из документа [3].', 3), ('Нужно 40 % [4].', 4)):
            self.assertEqual(self.say(text), (text, {n}))


class OneConnectionTests(TestCase):
    def test_rounds_share_the_client(self):
        made = mock.Mock(side_effect=lambda **_: mock.Mock())
        first = providers._talk_client(made, 'k', 'https://x.example')
        self.assertIs(providers._talk_client(made, 'k', 'https://x.example'), first)
        self.assertEqual(made.call_count, 1)
        self.assertEqual(made.call_args.kwargs['max_retries'], 0)


class HangUpTests(SimpleTestCase):
    """Оборванный круг не отдаёт свой номер сокета следующему, пока его поток ещё читает (28.12.2026)."""

    def stream(self, closed=False):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        line = mock.Mock(**{'get_extra_info.return_value': ours})
        return ours, mock.Mock(response=mock.Mock(is_closed=closed, extensions={'network_stream': line}))

    def test_reader_wakes_and_the_socket_is_still_its_own(self):
        ours, stream = self.stream()
        seen, done = {}, threading.Event()

        def make(opened):
            opened(stream)
            yield 'начало'
            number = ours.fileno()
            seen['data'], seen['same'] = ours.recv(1), ours.fileno() == number
            done.set()

        pieces = talk.pump(make, tick=0.05)
        self.assertEqual(next(pieces), 'начало')
        self.assertEqual(next(pieces)[0], 'tick')           # поток уже ждёт в чтении
        pieces.close()
        self.assertTrue(done.wait(3), 'поток остался висеть в чтении')
        self.assertEqual(seen, {'data': b'', 'same': True})
        stream.close.assert_not_called()

    def test_finished_stream_is_left_alone(self):
        ours, stream = self.stream(closed=True)
        with mock.patch.object(talk.socket.socket, 'shutdown') as cut:
            talk.hang_up(stream)
        cut.assert_not_called()


@override_settings(**WEB_ON)
class MoneyOfSearchTests(TestCase):
    def setUp(self):
        env = mock.patch.dict('os.environ', {'GLM_API_KEY': 'test-key-not-real'})
        env.start()
        self.addCleanup(env.stop)

    def test_search_in_its_own_thread_is_paid_once(self):
        with ThreadPoolExecutor(1) as pool:
            started = web.begin(QUESTION, transport=Transport(), pool=pool)
            self.assertEqual(AssistantReservation.objects.filter(closed=False).count(), 1)
            self.assertTrue(started.result())
            started.drop()
        self.assertFalse(AssistantReservation.objects.filter(closed=False).exists())
        self.assertEqual(AiUsageLog.objects.filter(kind='assistant_web', ok=True).count(), 1)

    def test_abandoned_search_leaves_no_open_reserve(self):
        with ThreadPoolExecutor(1) as pool:
            web.begin(QUESTION, transport=Transport(), pool=pool).drop()
        self.assertFalse(AssistantReservation.objects.filter(closed=False).exists())
        row = AiUsageLog.objects.get(kind='assistant_web')
        self.assertEqual((str(row.cost_usd.normalize()), row.ok), ('0.01', False))


class FewerRoundsTests(_Staff):
    def show(self, intro, *after):
        items = [{'id': self.problem.pk, 'why': 'Разминка'}]
        return self.done(self.ask('дай задачу', [call('get_task', id=self.problem.pk)],
                                  [call('show_tasks', intro=intro, items=items)], *after))

    def test_words_to_the_cards_need_no_third_round(self):
        out = self.show('Начни с этой: тут чистая монополия.', ['Лишний круг.'])
        self.assertEqual(out['reply'], 'Начни с этой: тут чистая монополия.')
        self.assertEqual([t['problem_id'] for t in out['tasks']], [self.problem.pk])
        self.assertEqual(len(self.rounds), 2)

    def test_words_that_leak_the_answer_are_not_shown(self):
        out = self.show('Цена тут выйдет 917.', ['Вот задача.'])
        self.assertEqual(out['reply'], 'Вот задача.')

    def test_no_words_no_change(self):
        self.assertEqual(self.show('', ['Вот задача.'])['reply'], 'Вот задача.')

    def names(self, n):
        return {s['function']['name'] for s in self.rounds[n][1]}

    def test_buttons_cost_no_round_after_the_internet(self):
        with begun([]):
            self.ask('какая сейчас ставка?', [call('web_search', query='ставка')], ['15 %.'])
        self.assertIn('site_links', self.names(0))
        self.assertNotIn('site_links', self.names(1))

    def test_buttons_stay_when_asked_where(self):
        with begun([]):
            self.ask('где на сайте календарь и какая ставка?', [call('web_search', query='ставка')], ['Вот.'])
        self.assertIn('site_links', self.names(-1))


class FactsAheadTests(_Agent):
    def setUp(self):
        super().setUp()
        olympiad = Olympiad.objects.filter(slug='vsosh').first() or Olympiad.objects.create(
            slug='vsosh', name_full='ВсОШ по экономике', name_short='ВсОШ', is_published=True)
        Olympiad.objects.filter(pk=olympiad.pk).update(is_published=True, is_placeholder=False)
        stage = olympiad.stages.filter(code='reg').first() or OlympiadStage.objects.create(
            olympiad=olympiad, code='reg', name='Региональный этап', order=3)
        olympiad.events.all().delete()
        OlympiadEvent.objects.create(olympiad=olympiad, stage=stage, kind='stage', academic_year=current_academic_year(),
                                     date_status='confirmed', date_start=datetime.date(2027, 1, 26))

    def test_dates_are_already_before_the_model(self):
        self.ask('когда регион по ВсОШ?', ['26 января [1].'])
        self.assertIn('26.01.2027', json.dumps(self.state()['olympiad_facts'], ensure_ascii=False))

    def test_same_call_is_not_repeated(self):
        self.ask('когда регион по ВсОШ?', [call('olympiad_facts', olympiad='ВсОШ')], ['26 января [1].'])
        self.assertIn('уже был', self.result()[0]['note'])

    def test_other_questions_get_no_facts(self):
        for text in ('что такое эластичность?', 'дай задачу с ВсОШ на налоги'):
            self.ask(text, ['Ответ.'])
            self.assertNotIn('olympiad_facts', self.state(), text)

    def test_benefit_question_asks_for_the_coming_year(self):
        with mock.patch.object(knowledge, 'facts', return_value={'found': True}) as facts:
            self.ask('что даёт диплом ВсОШ при поступлении?', ['БВИ.'])
        self.assertGreaterEqual(facts.call_args.kwargs['year'], datetime.date.today().year)


class FreshCardTests(_Agent):
    """Карточку сверили со страницей на днях: отвечаем по ней со сноской, круг в интернет не нужен."""

    CARD = {'id': 'L1', 'title': 'Финал Высшей пробы по экономике', 'claim': 'Экономика 7 февраля 2027 в 10:00.', 'status': 'проверено',
            'url': 'https://olymp.hse.ru/mmo/timetable2', 'tags': 'когда финал высшая проба вышка экономика', 'season': current_academic_year(),
            'mode': 'refresh_before_claim'}
    ASK = 'когда финал высшей пробы по экономике?'

    def card(self, text=ASK, reply='Финал 7 февраля 2027 [1].', days=0, **changes):
        card = dict(self.CARD, checked=(datetime.date.today() - datetime.timedelta(days=days)).isoformat(), **changes)
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'lore.jsonl').write_text(json.dumps(card, ensure_ascii=False) + '\n', encoding='utf-8')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder):
                out = self.done(self.ask(text, [reply]))
        return out, self.state()['olympiad_reference']['found'][0]

    def test_fresh_card_answers_with_its_source(self):
        out, card = self.card()
        self.assertEqual((card['source'], len(self.rounds)), (1, 1))
        self.assertIn('web_search не нужен', card['trust'])
        self.assertEqual([(s['url'], s['status'], s['checked_at']) for s in out['sources']],
                         [(self.CARD['url'], 'сверено со страницей', datetime.date.today().isoformat())])

    def test_other_cards_still_need_the_page(self):
        for changes in ({'season': '2025/26'}, {'season': None}, {'days': 8}, {'days': -1}, {'status': 'предварительно'}, {'status': 'проверено, срок спорный'}, {'mode': 'historical'}, {'url': ''}):
            card = self.card(reply='Не уверен.', **changes)[1]
            self.assertNotIn('source', card, changes)
            self.assertNotIn('fresh', card, changes)

    def test_moving_question_goes_to_the_page(self):
        for text in ('финал высшей пробы по экономике не перенесли?', 'финал высшей пробы по экономике отменили?',
                     'финал высшей пробы по экономике сдвинули?', 'финал высшей пробы по экономике точно в эту дату?', 'есть новая дата финала высшей пробы по экономике?',
                     'когда был финал высшей пробы по экономике в прошлом году?', 'когда финал высшей пробы по экономике в 2027/28?',
                     'посмотри в интернете, когда финал высшей пробы по экономике'):
            self.assertNotIn('source', self.card(text, 'Не уверен.')[1], text)


class TimingTests(_Agent):
    def test_long_thinking_ends_with_an_answer(self):
        """Живой замер 28.12.2026: на трудной задаче рассуждение съедало все 90 секунд, и ученик не получал ничего."""
        with mock.patch.object(agent.Turn, '_left', lambda self: 20):
            events = self.ask('реши трудную задачу: Q=100-P', [{'think': 'уже видно, что r = 1,5'}, call('calculate', expression='2+2')], ['Ответ: 0,1.'])
        self.assertIn('0,1', self.text_of(events))
        self.assertEqual(len(self.rounds), 2)
        self.assertIn('уже видно, что r = 1,5', json.dumps(self.rounds[1][0][-1], ensure_ascii=False))
        self.assertIsNone(self.rounds[1][1] or None)
        row = ChatTurn.objects.get()
        self.assertEqual(row.envelope['timing'][0]['cut'], 'late')
        self.assertNotIn('уже видно', json.dumps(row.envelope, ensure_ascii=False) + self.text_of(events))

    def test_draft_is_written_without_thinking(self):
        # glm-5.4 рассуждение не выключает: второй круг на ней тоже ушёл в раздумье, и ответа не было (финал ВсОШ, dev, 28.12.2026).
        real, used = core.converse, []

        def spy(profile, messages, specs, user, provider, model, limit, **kw):
            used.append((model, kw['effort']))
            return real(profile, messages, specs, user, provider, model, limit, **kw)
        with mock.patch.object(agent.Turn, '_left', lambda self: 20), mock.patch.object(core, 'converse', spy), \
                mock.patch.object(providers.FakeProvider, 'CAN_SKIP_THINKING', ('glm-5.2',), create=True):
            self.ask('реши трудную задачу: Q=100-P', [{'think': 'r = 1,5'}, call('calculate', expression='2+2')], ['Ответ: 0,1.'])
        self.assertEqual(used[1], (agent.DRAFT_WRITER, 'none'))
        self.assertNotEqual(used[0][1], 'none')

    def test_task_with_many_parts_gets_more_time_and_a_short_second_thought(self):
        # Пять пунктов за 90 секунд не помещались: сначала та же модель коротко додумывает по черновику, потом пишет вторая.
        real, used, seconds = core.converse, [], []

        def spy(profile, messages, specs, user, provider, model, limit, **kw):
            used.append((model == agent.DRAFT_WRITER, kw['effort']))
            return real(profile, messages, specs, user, provider, model, limit, **kw)

        def fake_left(turn):
            seconds.append(turn.seconds)
            return 60 if len(used) < 2 else 20
        think = [{'think': 'e = 40'}, call('calculate', expression='2+2')]
        with mock.patch.object(agent.Turn, '_left', fake_left), mock.patch.object(core, 'converse', spy), \
                mock.patch.object(providers.FakeProvider, 'CAN_SKIP_THINKING', ('glm-5.2',), create=True):
            events = self.ask('Реши: Q=100-P. а) Найди цену. б) Найди объём. в) Найди излишек.', think, think, ['Ответ: 0,1.'])
        self.assertIn('0,1', self.text_of(events))
        self.assertEqual(used, [(False, used[0][1]), (False, 'low'), (True, 'none')])
        self.assertEqual(max(seconds), agent.LONG_SECONDS)

    def test_seconds_of_every_round_are_kept_and_not_sent(self):
        events = self.ask('2+2?', [{'think': 'тайная мысль'}, call('calculate', expression='2+2')], ['Четыре.'])
        first, last = ChatTurn.objects.get().envelope['timing']
        self.assertEqual(set(first), {'first', 'think', 'all', 'tools'})
        self.assertEqual(set(last), {'first', 'text', 'all'})
        self.assertNotIn('timing', self.done(events))
