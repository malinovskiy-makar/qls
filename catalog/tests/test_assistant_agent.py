"""Новый движок помощника (ASSISTANT_ENGINE=agent): цикл хода, инструменты, поток. Сети и денег нет."""
import json
import re
import threading
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.assistant import agent, meter, prompts, quota, service, stream, tools, web
from problems.ai import core, providers
from problems.models import Topic
from problems.models_platform import AiUsageLog, ChatTurn
from problems.tests.factories import make_problem

from .test_assistant import CANARY_KEY, CANARY_SOLUTION, FLAGS, _Base

AGENT = dict(FLAGS, ASSISTANT_ENGINE='agent', ASSISTANT_AGENT_MODEL='glm-5.4', ASSISTANT_WEB=True,
             ASSISTANT_WEB_PRICE_USD='0.01')


def call(name, **args):
    return {'tool': name, 'args': args}


def begun(hits, slow=lambda query: None):
    """Подмена `web.begin`: поиск уходит в тот же поток, что и настоящий, но без сети и денег."""
    def begin(query, *, pool, **_):
        def run():
            slow(query)
            return hits(query) if callable(hits) else hits
        future = pool.submit(run)
        return mock.Mock(future=future, result=future.result, drop=mock.Mock())
    return mock.patch.object(web, 'begin', side_effect=begin)


class _Agent(_Base):
    def setUp(self):
        super().setUp()
        over = override_settings(**AGENT)
        over.enable()
        self.addCleanup(over.disable)
        cache.clear()
        self.rounds = []   # [(messages, tools)] — что ушло поставщику

    def script(self, *rounds):
        """Сценарий: по списку кусков на круг. Последний повторяется."""
        rounds, before = list(rounds), len(self.rounds)

        def run(messages, specs):
            self.rounds.append((json.loads(json.dumps(messages)), specs))
            return rounds[min(len(self.rounds) - before, len(rounds)) - 1]
        return override_settings(AI_FAKE_SCRIPT=run)

    def ask(self, text, *rounds, **extra):
        """Реплика потоком → [(событие, данные)]."""
        data = {'text': text, 'turn_uuid': str(uuid.uuid4()), **extra}
        with self.script(*(rounds or (['Ответ.'],))):
            r = self.client.post(reverse('catalog:assistant_stream'), json.dumps(data),
                                 content_type='application/json')
            self.assertEqual(r.status_code, 200, getattr(r, 'content', ''))
            raw = b''.join(r.streaming_content).decode('utf-8')
        self.response = r
        out = []
        for block in raw.split('\n\n'):
            lines = dict(x.split(': ', 1) for x in block.split('\n') if x and not x.startswith(':'))
            if lines:
                out.append((lines['event'], json.loads(lines['data'])))
        return out

    def done(self, events):
        self.assertEqual(events[-1][0], 'done', events[-1])
        return events[-1][1]

    def text_of(self, events):
        return ''.join(d['text'] for n, d in events if n == 'delta')

    def result(self, n=-1):
        """Результаты инструментов, которые увидела модель в последнем круге."""
        return [json.loads(m['content'].split('\n' + prompts.AGENT_LIMIT_NOTE)[0])
                for m in self.rounds[n][0] if m['role'] == 'tool']

    def state(self, n=-1):
        said = [m['content'] for m in self.rounds[n][0] if m['role'] == 'user']
        said = [c[0]['text'] if isinstance(c, list) else c for c in said]   # с картинками текст идёт первым
        text = [c for c in said if 'Ученик пишет' in c][-1]
        return json.loads(text.split('\n', 1)[1].split('\n\nУченик пишет')[0])


class StreamTests(_Agent):
    def test_text_arrives_in_pieces_and_is_saved(self):
        events = self.ask('что такое эластичность?', ['Это **чувствительность**. ', 'Ещё фраза.'])
        out = self.done(events)
        self.assertGreater(len([1 for n, _ in events if n == 'delta']), 1)
        self.assertEqual(self.text_of(events), out['reply'])
        self.assertEqual(out['reply'], 'Это **чувствительность**. Ещё фраза.')
        self.assertEqual(ChatTurn.objects.get().reply, out['reply'])
        self.assertEqual(self.response['X-Accel-Buffering'], 'no')
        self.assertTrue(self.response['Content-Type'].startswith('text/event-stream'))

    def test_json_entrances_use_the_same_engine(self):
        with self.script(['Ответ.']):
            self.assertEqual(self.home('что такое рента?').json()['reply'], 'Ответ.')
            self.assertEqual(self.card('что такое рента?')['reply'], 'Ответ.')

    def test_legacy_engine_has_no_stream(self):
        with override_settings(ASSISTANT_ENGINE='legacy'):
            r = self.client.post(reverse('catalog:assistant_stream'), '{"text":"привет"}', content_type='application/json')
        self.assertEqual(r.status_code, 404)

    def test_guest_and_outsider(self):
        self.client.logout()
        r = self.client.post(reverse('catalog:assistant_stream'), '{}', content_type='application/json')
        self.assertEqual(r.status_code, 403)

    def test_same_key_makes_no_second_turn(self):
        key = str(uuid.uuid4())
        first = self.done(self.ask('что такое рента?', ['Ответ.'], turn_uuid=key))
        again = self.done(self.ask('что такое рента?', ['Другой ответ.'], turn_uuid=key))
        self.assertEqual((again['reply'], again['delivery_status']), (first['reply'], 'repeat'))
        self.assertEqual(len(self.rounds), 1)

    def test_reasoning_is_neither_shown_nor_saved_but_returned_to_provider(self):
        events = self.ask('сколько будет 2+2?', [{'think': 'тайная мысль'}, call('calculate', expression='2+2')], ['Четыре.'])
        self.done(events)
        self.assertNotIn('тайная мысль', json.dumps(events, ensure_ascii=False))
        row = ChatTurn.objects.get()
        self.assertNotIn('тайная мысль', row.reply + json.dumps(row.envelope, ensure_ascii=False))
        back = [m for m in self.rounds[1][0] if m['role'] == 'assistant'][-1]
        self.assertEqual(back['reasoning_content'], 'тайная мысль')
        self.assertEqual(self.result(), [{'value': '4'}])

    def test_heartbeat_when_model_is_silent(self):
        import time
        with mock.patch.object(agent, 'BEAT_SECONDS', 0.3):
            with self.script([lambda: time.sleep(1.6), 'Ответ.']):
                turn = agent.open_turn(self.user, {'text': 'вопрос', 'turn_uuid': str(uuid.uuid4())}, 'home')
                names = [n for n, _ in turn.events()]
        self.assertIn('beat', names)

    @mock.patch.object(agent.Turn, '_hold_for', lambda self: 0)
    def test_stop_keeps_what_came(self):
        key, pressed, got = str(uuid.uuid4()), threading.Event(), []
        with self.script(['Первая фраза. ', 'Вторая фраза. ', lambda: pressed.wait(20), 'Третья фраза. ']):
            turn = agent.open_turn(self.user, {'text': 'расскажи про ренту', 'turn_uuid': key}, 'home')
            for event in turn.events():
                got.append(event)
                if event[0] == 'delta' and not pressed.is_set():
                    r = self.client.post(reverse('catalog:assistant_stop'), json.dumps({'turn_uuid': key}),
                                         content_type='application/json')
                    self.assertEqual(r.status_code, 200)
                    pressed.set()
        out = self.done(got)
        self.assertEqual(out['reply'], 'Первая фраза. Вторая фраза.')
        self.assertTrue(out['stopped'])

    def test_foreign_turn_cannot_be_stopped(self):
        key = str(uuid.uuid4())
        self.ask('вопрос', ['Ответ.'], turn_uuid=key)
        self.client.force_login(self.other)
        r = self.client.post(reverse('catalog:assistant_stop'), json.dumps({'turn_uuid': key}), content_type='application/json')
        self.assertEqual(r.status_code, 404)

    @mock.patch.object(agent.Turn, '_hold_for', lambda self: 0)
    def test_closed_tab_saves_partial_and_frees_the_slot(self):
        with self.script(['Первая фраза. ', 'Вторая фраза. ', 'Третья.']):
            events = agent.open_turn(self.user, {'text': 'вопрос', 'turn_uuid': str(uuid.uuid4())}, 'home').events()
            for name, _ in events:
                if name == 'delta':
                    break
            events.close()
        self.assertEqual(ChatTurn.objects.get().reply, 'Первая фраза.')
        self.assertIsNone(cache.get('assistant:stream:0'))
        self.done(self.ask('ещё вопрос'))  # замок «жду прошлый ответ» тоже снят

    def test_no_free_slot_is_a_free_refusal(self):
        with override_settings(ASSISTANT_STREAMS_MAX=1):
            taken = stream.take_slot(999)
            name, out = self.ask('вопрос')[-1]
            stream.free_slot(taken)
        self.assertEqual((name, out['error']), ('error', 'crowd'))
        self.assertEqual(self.rounds, [])
        self.assertTrue(ChatTurn.objects.get().error)

    @mock.patch.object(agent.Turn, '_hold_for', lambda self: 0)
    def test_provider_failure_before_and_after_text(self):
        name, out = self.ask('вопрос', [RuntimeError('ключ sk-123')])[-1]
        self.assertEqual(name, 'error')
        self.assertNotIn('sk-123', json.dumps(out, ensure_ascii=False))
        out = self.done(self.ask('вопрос', ['Первая фраза. ', providers.ProviderError('обрыв')]))
        self.assertIn('Первая фраза.', out['reply'])
        self.assertIn(agent.BROKEN_NOTE, out['notes'])
        self.assertEqual(out['mode'], 'partial')  # запрос не тратится

    def test_empty_answer_is_an_error(self):
        self.assertEqual(self.ask('вопрос', [''])[-1][1]['error'], 'empty')


class LongConditionTests(_Agent):
    def test_official_condition_fits(self):
        long = 'Реши задачу. ' + 'Фирма выбирает выпуск. ' * 180      # около 4 100 знаков
        self.assertEqual(self.done(self.ask(long))['reply'], 'Ответ.')
        r = self.client.post(reverse('catalog:assistant_stream'), json.dumps(
            {'text': 'я' * 6001, 'turn_uuid': str(uuid.uuid4())}), content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertContains(self.client.get('/assistant/'), 'maxlength="6000"')


class LoopTests(_Agent):
    def test_rounds_are_limited_and_last_one_has_no_tools(self):
        endless = [[call('calculate', expression='%d+1' % n)] for n in range(6)]
        out = self.done(self.ask('посчитай', *endless, ['Вот что успел.']))
        self.assertEqual(out['reply'], 'Вот что успел.')
        self.assertEqual(len(self.rounds), 7)
        self.assertIsNone(self.rounds[-1][1])
        self.assertIn(prompts.AGENT_LIMIT_NOTE, self.rounds[-1][0][-1]['content'])

    @mock.patch.object(agent.Turn, '_hold_for', lambda self: 0)
    def test_time_is_limited(self):
        late = threading.Event()
        with self.script(['Начало ответа. ', 'Ещё. ', lambda: late.wait(20), 'Хвост.']):
            turn = agent.open_turn(self.user, {'text': 'вопрос', 'turn_uuid': str(uuid.uuid4())}, 'home')
            for name, out in turn.events():
                if name == 'delta' and not late.is_set():
                    turn.started -= agent.TURN_SECONDS
                    late.set()
        self.assertEqual(out['reply'], 'Начало ответа. Ещё.')
        self.assertIn(agent.CUT_NOTE, out['notes'])

    def test_same_call_is_not_repeated(self):
        with mock.patch.object(tools.algebra, 'show', wraps=tools.algebra.show) as spy:
            self.done(self.ask('посчитай', [call('calculate', expression='2+3')], [call('calculate', expression='2+3')], ['Пять.']))
        self.assertEqual(spy.call_count, 1)
        self.assertIn('уже был', self.result()[1]['note'])

    def test_bad_arguments_do_not_break_the_turn(self):
        out = self.done(self.ask('посчитай', [{'tool': 'calculate', 'args': '{битый'}, call('get_task'), call('rm_rf')], ['Ок.']))
        self.assertEqual(out['reply'], 'Ок.')
        self.assertTrue(all('error' in r for r in self.result()))

    def test_history_is_six_messages_at_most(self):
        thread = str(uuid.uuid4())
        for n in range(5):
            self.ask('вопрос %d' % n, ['ответ %d.' % n], thread_id=thread)
        past = [m['content'] for m in self.rounds[-1][0][1:-1]]
        self.assertEqual(past, ['вопрос 1', 'ответ 1.', 'вопрос 2', 'ответ 2.', 'вопрос 3', 'ответ 3.'])

    def test_prompt_start_is_constant(self):
        self.ask('первый')
        self.ask('второй', problem_id=self.problem.pk)
        (a, ta), (b, tb) = self.rounds
        self.assertEqual((a[0], ta), (b[0], tb))
        self.assertEqual(a[0]['content'], prompts.AGENT)

    def test_profile_does_not_reach_the_model(self):
        self.user.first_name, self.user.last_name, self.user.email = 'Акакий', 'Башмачкин', 'a@b.example'
        self.user.save()
        self.ask('привет', problem_id=self.problem.pk)
        blob = json.dumps(self.rounds, ensure_ascii=False)
        for word in ('Акакий', 'Башмачкин', 'a@b.example', self.user.username):
            self.assertNotIn(word, blob)


class RightsTests(_Agent):
    def test_tour_closes_model_on_every_entrance(self):
        with mock.patch.object(service, 'tour_active', return_value=True):
            for extra in ({}, {'problem_id': self.problem.pk}, {'explicit_action': 'solve', 'problem_id': self.problem.pk}):
                out = self.done(self.ask('реши задачу', ['Ответ 917.'], **extra))
                self.assertEqual(out['mode'], 'tour')
        self.assertEqual(self.rounds, [])

    def test_tour_started_during_the_answer_blocks_it(self):
        state = {'on': False}

        def begin():
            state['on'] = True
        with mock.patch.object(service, 'tour_active', side_effect=lambda *a: state['on']):
            out = self.done(self.ask('подбери', [call('search_tasks', words=['монополист']), begin], ['Готово.']))
        self.assertEqual(out['mode'], 'tour')
        self.assertEqual((out['tasks'], out['actions']), ([], []))
        self.assertNotIn('Готово', ChatTurn.objects.get().reply)

    def test_solution_tool_only_on_direct_request(self):
        def names():
            return {s['function']['name'] for s in self.rounds[-1][1]}
        self.ask('дай намёк', problem_id=self.problem.pk)
        self.assertNotIn('task_solution', names())
        self.ask('покажи полное решение', problem_id=self.problem.pk)
        self.assertIn('task_solution', names())

    def test_solution_forbidden_tool_is_refused_even_if_called(self):
        self.done(self.ask('дай намёк', [call('task_solution', id=self.problem.pk)], ['Намёк.'], problem_id=self.problem.pk))
        self.assertIn('error', self.result()[0])
        self.assertNotIn(CANARY_SOLUTION, json.dumps(self.rounds, ensure_ascii=False))

    def test_homework_never_gives_solution(self):
        with mock.patch.object(service, '_homework', return_value=True):
            self.done(self.ask('разбери задачу полностью', [call('task_solution', id=self.problem.pk)], ['Намёк.'],
                               problem_id=self.problem.pk))
        self.assertIn('домашки', self.result()[0]['error'])

    def test_hidden_task_is_invisible(self):
        self.problem.hidden_pending_review = True
        self.problem.save()
        self.done(self.ask('задача %d' % self.problem.pk, [call('get_task', id=self.problem.pk)], ['Нет такой.']))
        self.assertIn('error', self.result()[0])

    def test_web_tools_only_for_staff(self):
        self.ask('вопрос')
        self.assertNotIn('web_search', {s['function']['name'] for s in self.rounds[-1][1]})
        self.user.is_staff = True
        self.user.save()
        self.ask('вопрос')
        self.assertIn('web_search', {s['function']['name'] for s in self.rounds[-1][1]})

    def test_appeal_text_is_not_written(self):
        out = self.done(self.ask('напиши за меня текст апелляции'))
        self.assertEqual((out['mode'], self.rounds), ('appeal_text', []))


class DisclosureTests(_Agent):
    def setUp(self):
        super().setUp()
        self.problem.answer = 'P = 917'
        self.problem.save()

    def test_condition_is_not_sent_until_asked(self):
        self.ask('что такое рента?', problem_id=self.problem.pk)
        self.assertNotIn('двум группам', json.dumps(self.rounds, ensure_ascii=False))
        self.ask('дай намёк', problem_id=self.problem.pk, explicit_action='hint')
        self.assertIn('двум группам', self.state()['open_task']['statement'])

    def test_key_is_cut_and_model_gets_one_retry(self):
        events = self.ask('дай намёк', ['Начни с выручки. ', 'Тогда цена 917. '], ['Приравняй MR и MC.'],
                          problem_id=self.problem.pk, explicit_action='hint')
        out = self.done(events)
        # Номер хода случайный и сам может содержать 917: его из проверки убираем, остальное смотрим целиком.
        seen = re.sub(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', '', json.dumps(events, ensure_ascii=False))
        self.assertNotIn('917', seen)
        self.assertIn('Начни с выручки.', out['reply'])
        self.assertIn('Приравняй MR и MC.', out['reply'])
        self.assertEqual(len(self.rounds), 2)
        self.assertEqual(self.rounds[1][0][-1]['content'], prompts.AGENT_RETRY['key'])

    def test_second_leak_ends_the_answer(self):
        out = self.done(self.ask('дай намёк', ['Цена 917. '], problem_id=self.problem.pk, explicit_action='hint'))
        self.assertEqual(len(self.rounds), 2)
        self.assertEqual(out['mode'], 'fallback')
        self.assertNotIn('917', out['reply'])

    def test_full_solution_is_not_censored(self):
        out = self.done(self.ask('Разбери задачу полностью', [call('task_solution', id=self.problem.pk)], ['Цена 917.'],
                                 problem_id=self.problem.pk))
        self.assertEqual((out['reply'], out['mode']), ('Цена 917.', 'solve'))

    def test_number_said_by_student_is_not_a_leak(self):
        out = self.done(self.ask('у меня вышло 917, проверь', ['Да, 917 верно.'], problem_id=self.problem.pk, explicit_action='check'))
        self.assertEqual(out['reply'], 'Да, 917 верно.')

    def test_score_is_not_given(self):
        out = self.done(self.ask('проверь', ['Ход верный. ', 'Ставлю 7 баллов из 10. '], ['Проверь единицы.']))
        self.assertNotIn('7 баллов', out['reply'])


class TaskToolTests(_Agent):
    def setUp(self):
        super().setUp()
        tax, _ = Topic.objects.get_or_create(name='Налоги и субсидии')
        self.easy = make_problem('Монополист выбирает объём, простая.', answer='5', difficulty=1)
        self.hard = make_problem('Монополист и два завода, сложная.', answer='7', difficulty=4)
        self.tax = make_problem('Монополист платит налог.', answer='9', difficulty=2)

    def test_search_then_cards(self):
        events = self.ask('дай задачи про монополиста без налогов',
                          [call('search_tasks', words=['монополист'], exclude=['налог'], count=2, order='ladder')],
                          [call('show_tasks', items=[{'id': self.easy.pk, 'why': 'Разминка на MR=MC'},
                                                     {'id': self.hard.pk, 'why': 'Два завода'}])], ['Начни с первой.'])
        out = self.done(events)
        found = [t['id'] for t in json.loads(self.rounds[1][0][-1]['content'])['found']]
        self.assertNotIn(self.tax.pk, found)
        self.assertEqual([t['problem_id'] for t in out['tasks']], [self.easy.pk, self.hard.pk])
        self.assertEqual(out['tasks'][0]['why'], 'Разминка на MR=MC')
        self.assertIn('tasks', [n for n, _ in events])

    def test_invented_number_does_not_reach_the_screen(self):
        out = self.done(self.ask('дай задачу', [call('show_tasks', items=[{'id': self.easy.pk, 'why': 'x'}])], ['Нет.']))
        self.assertEqual(out['tasks'], [])

    def test_why_line_does_not_leak_the_answer(self):
        self.easy.answer = 'P = 917'
        self.easy.save()
        out = self.done(self.ask('дай задачу', [call('get_task', id=self.easy.pk)],
                                 [call('show_tasks', items=[{'id': self.easy.pk, 'why': 'Цена выйдет 917'}])], ['Вот.']))
        self.assertEqual(out['tasks'][0]['why'], '')

    def test_next_turn_knows_the_shown_order(self):
        thread = str(uuid.uuid4())
        self.ask('дай задачи', [call('search_tasks', words=['монополист'], count=3)],
                 [call('show_tasks', items=[{'id': self.easy.pk, 'why': 'a'}, {'id': self.hard.pk, 'why': 'b'}])],
                 ['Вот.'], thread_id=thread)
        self.ask('разбери вторую', ['Хорошо.'], thread_id=thread)
        self.assertEqual([(t['n'], t['id']) for t in self.state()['last_shown_tasks']],
                         [(1, self.easy.pk), (2, self.hard.pk)])
        self.assertIn('task_solution', {s['function']['name'] for s in self.rounds[-1][1]})

    def test_easier_than_shown_and_without_repeats(self):
        thread = str(uuid.uuid4())
        self.ask('дай задачу', [call('get_task', id=self.tax.pk)],
                 [call('show_tasks', items=[{'id': self.tax.pk, 'why': 'a'}])], ['Вот.'], thread_id=thread)
        self.ask('полегче', [call('search_tasks', words=['монополист'], compare='easier', only_new=True)], ['Вот.'], thread_id=thread)
        found = self.result()[0]['found']
        self.assertEqual([t['id'] for t in found], [self.easy.pk])

    def test_answer_is_not_in_search_results(self):
        self.ask('дай задачи', [call('search_tasks', words=['монополист'])], ['Вот.'])
        self.assertNotIn(CANARY_KEY, json.dumps(self.rounds, ensure_ascii=False))

    def test_choices_end_the_turn(self):
        events = self.ask('хочу готовиться', [call('ask_choice', question='К чему готовишься?', options=['ВсОШ', 'МОШ'])], ['лишний круг'])
        out = self.done(events)
        self.assertEqual(len(self.rounds), 1)
        self.assertEqual(out['choices'], {'question': 'К чему готовишься?', 'options': ['ВсОШ', 'МОШ']})
        self.assertEqual(out['reply'], 'К чему готовишься?')

    def test_site_buttons(self):
        key = tools.site.SECTIONS[0][0]
        out = self.done(self.ask('где это', [call('site_links', keys=[key])], ['Вот раздел.']))
        self.assertEqual(out['actions'][0]['id'], 'site_' + key)
        self.assertTrue(out['actions'][0]['href'].startswith('/'))

    def test_unfinished_phrase_before_site_buttons_is_not_the_answer(self):
        # Бесплатный прогон 27.12.2026, «регион через неделю, что делать»: ответ кончился двоеточием
        key = tools.site.SECTIONS[0][0]
        out = self.done(self.ask('регион через неделю', ['Сосредоточься на главном:', call('site_links', keys=[key])], ['Реши два варианта.']))
        self.assertEqual((out['reply'], len(self.rounds)), ('Реши два варианта.', 2))
        out = self.done(self.ask('где каталог', ['Каталог тут.', call('site_links', keys=[key])], ['Лишний круг.']))
        self.assertEqual(out['reply'], 'Каталог тут.')


class WebToolTests(_Agent):
    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()
        self.hits = [{'url': 'https://news.example/a', 'title': 'Новость', 'snippet': 'Ставка 15', 'official': False,
                      'published': '', 'host': 'news.example'}]
        self.page = {'url': 'https://news.example/a', 'host': 'news.example', 'official': False, 'title': 'Новость',
                     'text': 'Ключевая ставка 15 % с 19.12.2026.'}

    def web(self, text, *rounds, **extra):
        with begun(self.hits) as self.search, \
                mock.patch.object(web, 'read_url', return_value=self.page) as self.read:
            return self.ask(text, *rounds, **extra)

    def test_footnote_only_from_opened_page(self):
        out = self.done(self.web('какая сейчас ставка?', [call('web_search', query='ключевая ставка')],
                                 [call('web_read', url='https://news.example/a', find='ставка')],
                                 ['Ставка 15 % [1]. Ещё факт [7].']))
        self.assertEqual([s['url'] for s in out['sources']], ['https://news.example/a'])
        self.assertIn('[1]', out['reply'])
        self.assertNotIn('[7]', out['reply'])

    def test_result_that_was_not_opened_is_no_source(self):
        self.hits = [dict(self.hits[0], url='https://news.example/%d' % n) for n in range(3)]
        out = self.done(self.web('ставка?', [call('web_search', query='ключевая ставка')], ['Ставка 15 % [3].']))
        self.assertEqual(out['sources'], [])
        self.assertNotIn('[3]', out['reply'])

    def test_limits_per_turn(self):
        self.web('ставка?', [call('web_search', query='ставка %d' % n) for n in range(5)]
                 + [call('web_read', url='https://news.example/%d' % n, find='x') for n in range(6)], ['Ок.'])
        self.assertEqual((self.search.call_count, self.read.call_count), (3, tools.MAX_WEB_READ))

    def test_private_query_does_not_leave(self):
        self.user.last_name = 'Башмачкин'
        self.user.save()
        self.web('найди мои результаты', [call('web_search', query='Башмачкин результаты')], ['Не ищу.'])
        self.assertEqual(self.search.call_count, 0)

    def test_name_from_an_earlier_message_does_not_leave(self):
        first = self.ask('Меня зовут Акакий Башмачкин, помоги с монополией', ['Привет.'])
        self.web('найди мои результаты', [call('web_search', query='Башмачкин результаты')], ['Не ищу.'],
                 thread_id=self.done(first)['thread_id'])
        self.assertEqual(self.search.call_count, 0)

    def test_condition_text_does_not_leave(self):
        self.web('найди решение', [call('get_task', id=self.problem.pk)],
                 [call('web_search', query='Монополист продаёт двум группам. Найди цену')], ['Нет.'])
        self.assertEqual(self.search.call_count, 0)

    def test_where_did_you_get_it(self):
        thread = str(uuid.uuid4())
        self.web('ставка?', [call('web_search', query='ставка')], [call('web_read', url='https://news.example/a', find='x')],
                 ['Ставка 15 % [1].'], thread_id=thread)
        out = self.done(self.ask('откуда ты это взял?', ['С этой страницы [1].'], thread_id=thread))
        self.assertEqual([s['url'] for s in out['sources']], ['https://news.example/a'])


class MoneyTests(_Agent):
    """Платный путь на подменном поставщике с именем настоящего: резервы и счётчик."""

    def setUp(self):
        super().setUp()
        outer = self

        class Paid(providers.FakeProvider):
            name = 'glm'
        over = mock.patch.object(providers, 'get_provider', side_effect=lambda *a, **k: Paid())
        over.start()
        self.addCleanup(over.stop)
        self.held = []
        real = meter.reserve

        def spy(*a, **k):
            outer.held.append(a)
            return real(*a, **k)
        over = mock.patch.object(meter, 'reserve', side_effect=spy)
        over.start()
        self.addCleanup(over.stop)

    def test_every_round_is_reserved_and_logged_but_one_request_is_spent(self):
        out = self.done(self.ask('посчитай', [call('calculate', expression='2+2')], ['Четыре.']))
        self.assertEqual(len(self.held), 2)
        self.assertEqual(AiUsageLog.objects.count(), 2)
        self.assertEqual(out['quota_state']['day_left'], quota.limits()['day'] - 1)
        self.assertEqual(quota.state(self.user)['day_left'], out['quota_state']['day_left'])
        self.assertGreater(ChatTurn.objects.get().cost_usd, Decimal('0'))

    def test_unknown_price_forbids_the_call(self):
        with override_settings(ASSISTANT_AGENT_MODEL='glm-99'):
            name, out = self.ask('вопрос')[-1]
        self.assertEqual((name, out['error'], self.rounds), ('error', 'price', []))

    def test_no_money_no_call(self):
        with override_settings(ASSISTANT_SHARE_RUB=0, ASSISTANT_MONTH_CAP_RUB=0):
            name, out = self.ask('вопрос')[-1]
        self.assertEqual((name, out['error'], self.rounds), ('error', 'budget', []))

    def test_failure_does_not_spend_a_request(self):
        self.ask('вопрос', [RuntimeError('нет связи')])
        self.ask('вопрос', ['Начало. ', RuntimeError('нет связи')])
        self.assertEqual(quota.state(self.user)['day_left'], quota.limits()['day'])

    def test_question_survives_a_failed_answer(self):
        lost = self.ask('Дай намёк: P = 77 - Q, MC = 5', [RuntimeError('нет связи')])[-1][1]
        self.ask('не понял, ещё намёк', ['Начни с выручки.'], thread_id=lost['thread_id'])
        said = [m['content'] for m in self.rounds[-1][0] if m['role'] == 'user']
        self.assertIn('77', said[0])
        self.assertEqual(len(said), 2)

    def test_heavy_limit_refuses_deep_work_inside_the_turn(self):
        for _ in range(quota.limits()['heavy']):
            ChatTurn.objects.create(user=self.user, surface='home', provider='glm', effective_mode='check',
                                    mode='free', user_text='x', reply='y')
        ChatTurn.objects.update(created_at=timezone.now() - timedelta(minutes=2))
        self.done(self.ask('проверь ход', [call('think_harder', kind='check')], ['Намёк.']))
        self.assertIn('error', self.result()[0])

    def test_day_limit(self):
        with override_settings(ASSISTANT_DAY_LIMIT=1):
            self.done(self.ask('раз'))
            name, out = self.ask('два')[-1]
        self.assertEqual((name, out['error'], len(self.rounds)), ('error', 'limit', 1))


class ConverseContractTests(_Agent):
    def test_clear_deep_work_needs_no_extra_round(self):
        out = self.done(self.ask('проверь: 100 - 2Q = 20, Q = 45', ['Во второй строке ошибка.']))
        self.assertEqual((out['mode'], len(self.rounds)), ('check', 1))
        self.assertIn('deep_work', self.state())
        out = self.done(self.ask('реши полностью: P = 100 - Q, MC = 20', ['Выпуск 40.']))
        self.assertEqual(out['mode'], 'solve')
        for text in ('проверь, есть ли льгота призёрам', 'верно ли, что регион в январе?', 'что такое MR?'):
            self.assertEqual(self.done(self.ask(text, ['Ответ.']))['mode'], 'talk', text)
            self.assertNotIn('deep_work', self.state())

    def test_deep_work_changes_the_mode_not_the_effort(self):
        seen = []
        real = core.converse

        def spy(*a, **k):
            seen.append(k['effort'])
            return real(*a, **k)
        with mock.patch.object(core, 'converse', side_effect=spy):
            out = self.done(self.ask('проверь мой ход', [call('think_harder', kind='check')], ['Верно.']))
        self.assertEqual((seen, out['mode']), (['high', 'high'], 'check'))
