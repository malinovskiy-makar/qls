"""Помощник r5, 20.12.2026: навигация по сайту, память ветки, вопросы об устройстве олимпиад.

Сбои нашёл прогон 50 синтетических диалогов на подменной модели перед живым A/B:
«а можно сразу три штуки?» терял тему прошлой реплики, «как посмотреть задачи,
которые я решал» получал отказ «чужие данные», «где тренажёр ВП» — «нет ответа»,
«долгосрочное равновесие» открывало тур, «это законно?» уходило в полный разбор.
"""
import json
import os
import tempfile
from datetime import date

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from catalog.assistant import policy, site, tour
from catalog.tests.test_assistant import _Base
from problems.sections import V2_TOPIC_NAMES
from problems.tests.factories import make_problem, make_topic


class SiteTests(SimpleTestCase):
    def test_sections_resolve_to_real_routes(self):
        for key, _title, name, _rx, _note in site.SECTIONS:
            self.assertTrue(reverse(name), key)

    def test_where_questions(self):
        cases = {
            'а где тренажёр высшей пробы?': '/vp/',
            'как тут посмотреть задачи, которые я уже решал?': reverse('student_stats'),
            'а где на сайте карта тем?': reverse('catalog:topic_map'),
            'где мои попытки вп': reverse('vp:my'),
        }
        for text, href in cases.items():
            self.assertTrue(site.is_where(text), text)
            self.assertEqual(site.answer(text)['actions'][0]['href'], href, text)

    def test_subject_where_is_not_navigation(self):
        for text in ('где ошибка в моём графике', 'где точка излома на графике спроса',
                     'где на сайте задачи на монополию попроще?',
                     'как зарегистрироваться на высшую пробу, где ссылка',
                     'где ботать вп? олмат норм или лэш лучше'):
            self.assertFalse(site.is_where(text), text)

    def test_site_intent_only_without_task(self):
        self.assertEqual(policy.intent_of('а где тренажёр высшей пробы?', has_task=False), 'site')
        self.assertNotEqual(policy.intent_of('а где тренажёр высшей пробы?', has_task=True), 'site')


class IntentFixTests(SimpleTestCase):
    def test_own_solved_tasks_are_not_privacy(self):
        self.assertNotEqual(policy.intent_of('покажи задачи, которые я решал'), 'privacy')
        self.assertEqual(policy.intent_of('покажи что решил мой друг'), 'privacy')

    def test_long_run_is_not_a_tour(self):
        self.assertFalse(tour.said('но ведь в долгосрочном равновесии P = min AC?'))
        self.assertTrue(tour.said('срочно помоги, сейчас тур'))

    def test_regional_stage_words(self):
        # Регион ВсОШ 26.01.2027: слова ученика, который пишет работу прямо сейчас
        for text in ('я на всеросе', 'сейчас пишу всерос по экономике', 'решаю региональный этап сейчас', 'пишу регион',
                     'сижу на регионе', 'регион начался, подскажи', 'у меня регион идет'):
            self.assertTrue(tour.said(text), text)
        for text in ('когда регион', 'разбери задачу с региона 2024', 'на регионе дают калькулятор?', 'решаю задачи региона 2023',
                     'сейчас в регионе цена 10', 'фирма сейчас в регионе А продаёт'):
            self.assertFalse(tour.said(text) or tour.doubtful(text), text)
        self.assertTrue(tour.doubtful('на региональном туре, подскажи'))

    def test_is_it_allowed_is_check(self):
        for text in ('я решаю как два отдельных монополиста, это законно?',
                     'вершина параболы Q = 40. так можно?'):
            self.assertEqual(policy.intent_of(text, has_task=True), 'check', text)

    def test_next_step_question_is_a_hint_not_a_check(self):
        # Живая диагностика 20.12: «а излом где будет?» ушло в проверку, модель выписала
        # весь график. Без своего хода ученика классификатор проверку не открывает.
        self.assertEqual(policy.intent_of('а излом где будет?', has_task=True), 'hint')
        self.assertEqual(policy.intent_of('у меня вышло P=30, это правильно?', has_task=True),
                         'check')

    def test_own_step_told_in_first_person_is_a_check(self):
        # R8, цепочка C43: ученик пересказал свой ход с числами, а ушло в объяснение темы.
        self.assertEqual(policy.intent_of(
            'я вычел инфляцию из роста номинального: 19,17% - 10% = 9,17%', has_task=True), 'check')
        self.assertEqual(policy.intent_of('я взял точку 200, там предложение больше', has_task=True),
                         'check')
        # Без задачи и без своего хода — не проверка.
        self.assertNotEqual(policy.intent_of('я не понимаю почему 80', has_task=True), 'check')

    def test_check_prompt_keeps_to_one_step(self):
        from catalog.assistant import prompts

        self.assertIn('один шаг исправления', prompts.MODE['check'])
        self.assertIn('ответ и готовый график не выписывай', prompts.MODE['check'])

    def test_general_olympiad_question(self):
        self.assertTrue(policy.GENERAL_OLYMPIAD.search(
            'чем задачи регионального этапа ВсОШ отличаются от заключительного?'))
        self.assertFalse(policy.GENERAL_OLYMPIAD.search('когда рег по экономике'))


class ThreadMemoryTests(_Base):
    def setUp(self):
        super().setUp()
        mono = make_topic(V2_TOPIC_NAMES[8], is_canonical=True, slug='v2-8n')
        self.easy = [make_problem('Монополия задача %d.' % i, difficulty=level, topic=mono)
                     for i, level in enumerate((4, 1, 2, 3))]

    def test_follow_up_keeps_topic(self):
        first = self.home('где на сайте задачи на монополию попроще?').json()
        self.assertEqual(first['mode'], 'find')
        r = self.home('а можно сразу три штуки по порядку сложности?',
                      thread_id=first['thread_id']).json()
        self.assertEqual(r['mode'], 'find')
        ids = [a['problem_id'] for a in r['actions']]
        self.assertEqual(len(ids), 3)
        self.assertTrue(set(ids) <= {p.pk for p in self.easy})
        self.assertIn('от простой к сложной', r['reply'])

    def test_new_thread_does_not_inherit(self):
        self.home('где на сайте задачи на монополию попроще?')
        r = self.home('а можно сразу три штуки по порядку сложности?').json()
        self.assertFalse(any(a.get('problem_id') for a in r['actions']))

    def test_other_users_thread_is_not_read(self):
        first = self.home('где на сайте задачи на монополию попроще?').json()
        self.client.force_login(self.other)
        r = self.home('а можно сразу три штуки по порядку сложности?',
                      thread_id=first['thread_id']).json()
        self.assertFalse(any(a.get('problem_id') for a in r['actions']))

    def test_plan_follow_up_stays_a_plan(self):
        first = self.home('у меня полтора часа, что порешать по монополии').json()
        self.assertEqual(first['mode'], 'plan')
        r = self.home('а если завтра ещё час, что дальше', thread_id=first['thread_id']).json()
        self.assertEqual(r['mode'], 'plan')

    def test_site_answer_has_link_and_no_model(self):
        r = self.home('а где тренажёр высшей пробы?').json()
        self.assertEqual(r['mode'], 'site')
        self.assertEqual(r['actions'][0]['href'], '/vp/')
        self.assertEqual(self.seen, [])


LORE = [{'id': 'B1', 'title': 'ВсОШ. Как устроены этапы', 'url': 'https://example.invalid/b',
         'claim': 'Этапы различаются числом и сложностью задач.', 'tags': 'всош этап регион закл',
         'checked': '2026-12-20', 'mode': 'refresh_before_claim'}]


class OlympiadModeTests(_Base):
    def setUp(self):
        super().setUp()
        from olympiads.models import Olympiad

        Olympiad.objects.create(slug='vseros', name_full='ВсОШ', name_short='ВсОШ',
                                organizer='Вымышленный', is_published=True)
        self.dir = tempfile.mkdtemp()
        with open(os.path.join(self.dir, 'lore.jsonl'), 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(json.dumps(r, ensure_ascii=False) for r in LORE))
        with open(os.path.join(self.dir, 'glossary.tsv'), 'w', encoding='utf-8') as fh:
            fh.write('aliases\tmeaning\tresponse\nзакл\tзаключительный этап\t\n')
        over = override_settings(ASSISTANT_KNOWLEDGE_DIR=self.dir, ASSISTANT_RETRIEVAL=True)
        over.enable()
        self.addCleanup(over.disable)

    def test_general_question_goes_to_model_with_lore_cards(self):
        r = self.home('чем задачи регионального этапа ВсОШ отличаются от заключительного?').json()
        self.assertEqual(r['mode'], 'olympiad')
        self.assertEqual(len(self.seen), 1)
        payload = json.loads(self.seen[0][1])
        self.assertIn('l:B1', [e['id'] for e in payload['permitted_evidence']])
        self.assertIsNone(payload['context'])

    def test_similar_work_appeal_on_card_drops_card_statement(self):
        # 05-DEV, сцена 4 и C49: оценка за ДРУГУЮ работу — разговор об апелляции. Условие
        # с экрана модели не уходит, иначе она подставит его числа в чужую работу.
        r = self.card('Что если за похожую сняли баллы за отсутствие графика?')
        self.assertEqual(r['mode'], 'olympiad')
        payload = self.last_payload()
        self.assertIsNone(payload['context'])
        self.assertNotIn('Монополист', self.seen[-1][1])
        # О баллах за ЭТУ задачу — по-прежнему разговор о ней.
        self.card('почему сняли балл за график в этой задаче, у меня P = 40')
        self.assertIsNotNone(self.last_payload()['context'])

    def test_follow_up_keeps_olympiad(self):
        first = self.home('чем задачи регионального этапа ВсОШ отличаются от заключительного?').json()
        r = self.home('сколько обычно задач на региональном?', thread_id=first['thread_id']).json()
        self.assertEqual(r['mode'], 'olympiad')
        self.assertIn('ВсОШ', json.loads(self.seen[-1][1])['student_message'])

    def test_date_question_stays_without_model(self):
        r = self.home('когда закл всош').json()
        self.assertEqual(r['mode'], 'lore')
        self.assertEqual(self.seen, [])


class TourBlocksOlympiadModel(_Base):
    def test_no_model_and_no_site_on_tour(self):
        from django.utils import timezone

        from problems.models_platform import ExamAttempt
        from problems.tests.factories import make_assignment, make_user

        work = make_assignment(make_user('teacher_n', role='teacher'), students=[self.user],
                               problems=[], deadline=None)
        ExamAttempt.objects.create(assignment=work, student=self.user,
                                   expires_at=timezone.now() + timezone.timedelta(minutes=30))
        r = self.home('чем задачи регионального этапа ВсОШ отличаются от заключительного?').json()
        self.assertNotEqual(r['mode'], 'olympiad')
        self.assertEqual(self.home('а где тренажёр высшей пробы?').json()['mode'], 'tour')
        self.assertEqual(self.seen, [])


class DateQuestionKeepsSlang(TestCase):
    def test_definitions_and_date_together(self):
        from olympiads.models import FactSource, Olympiad, OlympiadEvent, OlympiadStage
        from olympiads.models import current_academic_year

        from catalog.assistant import evidence, knowledge

        d = tempfile.mkdtemp()
        with open(os.path.join(d, 'glossary.tsv'), 'w', encoding='utf-8') as fh:
            fh.write('aliases\tmeaning\tresponse\nпвг\tПокори Воробьёвы горы!\t\n')
        src = FactSource.objects.create(url='https://example.invalid/s', title='Вымышленный',
                                        verified_at=date(2026, 12, 1))
        o = Olympiad.objects.create(slug='vseros', name_full='ВсОШ', name_short='ВсОШ',
                                    organizer='Вымышленный', is_published=True)
        st = OlympiadStage.objects.create(olympiad=o, code='reg', name='Региональный')
        OlympiadEvent.objects.create(olympiad=o, stage=st, academic_year=current_academic_year(),
                                     kind='stage', date_start=date(2027, 2, 20),
                                     date_status='confirmed', source=src)
        with override_settings(ASSISTANT_KNOWLEDGE_DIR=d, ASSISTANT_RETRIEVAL=True):
            text = 'что такое ПВГ? и когда рег'
            self.assertIn('20.02.2027', knowledge.lore(text)['reply'])
            self.assertTrue(any('Покори' in x for x in evidence.define_lines(text)))


class PlaceholderStaffDemoTests(_Base):
    """Показ на dev: заглушка ИИ включена для всех функций, модель помощника — только
    сотруднику и только при ASSISTANT_LIVE_FOR=staff (ревью R5, «Цельная беседа»)."""

    def _staff(self):
        from problems.tests.factories import make_user

        boss = make_user('demo_boss', is_staff=True)
        self.client.force_login(boss)

    def test_placeholder_blocks_model_by_default(self):
        self._staff()
        with override_settings(AI_PLACEHOLDER=True):
            r = self.card('с чего начать?')
        self.assertEqual(r.get('error'), 'no_key')
        self.assertEqual(self.seen, [])

    def test_staff_live_under_placeholder(self):
        self._staff()
        with override_settings(AI_PLACEHOLDER=True, ASSISTANT_LIVE_FOR='staff'):
            r = self.card('с чего начать?')
        self.assertNotEqual(r.get('error'), 'no_key')
        self.assertEqual(len(self.seen), 1)

    def test_not_staff_stays_off(self):
        with override_settings(AI_PLACEHOLDER=True, ASSISTANT_LIVE_FOR='staff'):
            r = self.card('с чего начать?')
        self.assertEqual(r.get('error'), 'no_key')
        self.assertEqual(self.seen, [])

    def test_card_shows_ask_button_only_to_live_staff(self):
        self._staff()
        url = reverse('catalog:problem_detail', args=[self.problem.pk])
        with override_settings(AI_PLACEHOLDER=True):
            off = self.client.get(url).content.decode()
        with override_settings(AI_PLACEHOLDER=True, ASSISTANT_LIVE_FOR='staff'):
            on = self.client.get(url).content.decode()
        self.assertNotIn('data-help-open="ai"', off)
        self.assertIn('data-help-open="ai"', on)


class LiveRunFindingsTests(_Base):
    """Живой A/B 20.12.2026: вопрос «идти на апелляцию?» на карточке уходил в подбор задач
    (слова «за похожую задачу»), продолжение «как это сформулировать?» — в заглушку."""

    APPEAL = ('мне на региональном поставили 6 из 15 за похожую задачу, решение верное, '
              'но без графика. идти на апелляцию?')

    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        with open(os.path.join(self.dir, 'lore.jsonl'), 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(json.dumps(r, ensure_ascii=False) for r in LORE))
        over = override_settings(ASSISTANT_KNOWLEDGE_DIR=self.dir, ASSISTANT_RETRIEVAL=True)
        over.enable()
        self.addCleanup(over.disable)

    def test_appeal_is_not_task_search(self):
        self.assertNotEqual(policy.intent_of(self.APPEAL, has_task=True), 'find')
        self.assertTrue(policy.GENERAL_OLYMPIAD.search(self.APPEAL))
        self.assertEqual(policy.intent_of('дай похожую задачу', has_task=True), 'find')

    def test_appeal_on_card_and_its_follow_up_go_to_olympiad_mode(self):
        first = self.card(self.APPEAL)
        self.assertEqual(first['mode'], 'olympiad')
        r = self.card('как это сформулировать?', thread=first['thread_id'])
        self.assertEqual(r['mode'], 'olympiad')
        self.assertIn('апелляц', json.loads(self.seen[-1][1])['student_message'])
        # Задача на карточке в разговор об апелляции не подмешивается.
        self.assertIsNone(json.loads(self.seen[-1][1])['context'])

    def test_subject_question_after_appeal_is_not_appeal_talk(self):
        first = self.card(self.APPEAL)
        r = self.card('а как решать эту задачу?', thread=first['thread_id'])
        self.assertNotEqual(r['mode'], 'olympiad')
        self.assertIsNotNone(json.loads(self.seen[-1][1])['context'])

    def test_own_attempt_after_olympiad_is_subject_again(self):
        first = self.card(self.APPEAL)
        r = self.card('у меня получилось P = 60, проверь', thread=first['thread_id'])
        self.assertNotEqual(r['mode'], 'olympiad')

    def test_rejected_plan_does_not_ask_for_a_line(self):
        from catalog.assistant import service

        self.reply = 'План. ' * 2000  # длиннее предела плана — ответ заменяется
        r = self.home('распиши неделю тренировок по часу в будни перед ВП').json()
        self.assertEqual(r['reply'], service.RETRY_FREE)
        self.assertNotIn('строка', r['reply'])

    def test_rejected_card_answer_keeps_line_question(self):
        from catalog.assistant import service

        self.reply = 'Подсказка. ' * 200
        r = self.card('подскажи, с чего начать')
        self.assertEqual(r['reply'], service.RETRY_TEXT)


CARD = {'id': 'M12', 'title': 'Монополия и наценка', 'signals': 'монопол',
        'probe': 'Ты управляешь ценой или числом проданных единиц?', 'method': 'm', 'proof': 'p',
        'error': 'e', 'status': 'предварительно'}


class OneQuestionTests(_Base):
    """R7, 20.12: сокращение «до последнего вопроса» теряло смысл («Ты выбрал цену. Почему?»)."""

    def setUp(self):
        super().setUp()
        self.extra = {}
        self.dir = tempfile.mkdtemp()
        with open(os.path.join(self.dir, 'methods.jsonl'), 'w', encoding='utf-8') as fh:
            fh.write(json.dumps(CARD, ensure_ascii=False))
        over = override_settings(ASSISTANT_KNOWLEDGE_DIR=self.dir, ASSISTANT_RETRIEVAL=True)
        over.enable()
        self.addCleanup(over.disable)

    def fake(self, blocks, text):
        self.seen.append((blocks, text))
        return json.dumps({'reply': self.reply, 'evidence_ids': [], 'action_ids': [],
                           'clarify': None, **self.extra}, ensure_ascii=False)

    def test_question_comes_as_its_own_field(self):
        self.reply = 'Ты выбрал цену.'
        self.extra = {'next_question': 'Фирма обязана продавать весь спрос?'}
        r = self.card('подскажи, с чего начать')
        self.assertEqual(r['reply'], 'Ты выбрал цену. Фирма обязана продавать весь спрос?')

    def test_two_questions_are_not_cut_mechanically(self):
        for text, lost in (('Ты выбрал цену. Фирма обязана продавать весь спрос? Почему?',
                            'Ты выбрал цену. Почему?'),
                           ('Ты нашёл точку. К какому отрезку она относится? Какой на нём наклон?',
                            'Ты нашёл точку. Какой на нём наклон?')):
            self.reply = text
            r = self.card('подскажи, с чего начать')
            self.assertNotEqual(r['reply'], lost)
            # Заготовленный зонд карточки метода вместо обрезка, без нового вызова.
            self.assertEqual(r['reply'], CARD['probe'])
        self.assertEqual(len(self.seen), 2)

    def test_without_card_two_questions_give_the_plain_fallback(self):
        from catalog.assistant import service

        with override_settings(ASSISTANT_RETRIEVAL=False):
            self.reply = 'Доход не меняется. О какой эластичности ты говоришь? Как её обозначить?'
            r = self.card('подскажи, с чего начать')
        self.assertEqual(r['reply'], service.RETRY_TEXT)


class SolvePermissionTests(_Base):
    """R7, 20.12: D01/D15/D20/D29 открывали эталон через мнение классификатора."""

    NOT_ASKED = ('Можно просто прибавить семь процентов к росту цен?',
                 'Можно просто взять максимум на концах?',
                 'У меня нет полного решения, только рисунок.',
                 'Мне нужен только толчок.',
                 'Решение я уже знаю, хочу обсудить другой подход.',
                 # R8 (N01, N04, N09 и соседи): часть, форма ответа, чужое решение,
                 # отрицание рядом с явным словом, условная задача.
                 'Распиши, пожалуйста, только обозначения',
                 'Какой формат ответа?',
                 'Я хочу понять, почему готовое решение в учебнике неверное',
                 'Не решай целиком, покажи только первый шаг',
                 'Если бы налог был 10, какой был бы ответ? Только намекни')
    ASKED = ('Покажи полное решение.', 'Дай полный разбор.', 'Реши задачу целиком.',
             'Я тренируюсь, распиши полное решение.', 'Хочу увидеть полный разбор задачи.',
             'Теперь можно решить целиком, покажи все шаги')

    def test_only_explicit_request_opens_full_solution(self):
        for text in self.NOT_ASKED:
            self.assertFalse(policy.solve_allowed(text), text)
            self.assertNotEqual(policy.intent_of(text, has_task=True), 'solve', text)
        for text in self.ASKED:
            self.assertTrue(policy.solve_allowed(text), text)
            self.assertEqual(policy.intent_of(text, has_task=True), 'solve', text)
        self.assertTrue(policy.solve_allowed('', 'solve'))

    def test_reference_never_reaches_model_without_request(self):
        for text in self.NOT_ASKED:
            self.card(text)
            payload = json.loads(self.seen[-1][1])
            self.assertNotIn('reference_solution', payload['context'] or {}, text)
            self.assertNotIn('917', self.seen[-1][1], text)

    def test_explicit_request_still_gets_reference(self):
        r = self.card('Я тренируюсь. Дай полное решение, пожалуйста')
        self.assertEqual(r['mode'], 'solve')
        self.assertIn('reference_solution', json.loads(self.seen[-1][1])['context'])


class HumanizeTests(SimpleTestCase):
    def test_internal_ids_become_titles(self):
        from catalog.assistant.evidence import humanize

        ev = [{'id': 'p:14', 'title': 'Монополия и налог'},
              {'id': 'm:M05', 'title': 'Потери от монополии'}]
        acts = [{'id': 'p140', 'label': 'Две группы покупателей'}]
        out = humanize('Начни с p:14, потом p140; площадь по m:M05, как в методе M05.', ev, acts)
        self.assertEqual(out, 'Начни с «Монополия и налог», потом «Две группы покупателей»; '
                              'площадь по «Потери от монополии», как в методе «Потери от монополии».')

    def test_prices_and_money_are_left_alone(self):
        from catalog.assistant.evidence import humanize

        text = 'Сравни p1 и p2, а агрегат M2 тут ни при чём.'
        self.assertEqual(humanize(text, [{'id': 'p:1', 'title': 'Задача'}], []), text)

    def test_unknown_id_in_brackets_is_dropped(self):
        from catalog.assistant.evidence import humanize

        self.assertEqual(humanize('Реши похожую (p:999).', [], []), 'Реши похожую.')


class PromptRulesTests(SimpleTestCase):
    def test_live_run_rules_are_in_prompts(self):
        from catalog.assistant import prompts

        self.assertIn('служебные идентификаторы', prompts.CORE)
        self.assertIn('без английских слов', prompts.CORE)
        self.assertIn('пересчитай ключевое равенство', prompts.MODE['check'])
        self.assertIn('итоговое число называй, только если ученик сам его написал',
                      prompts.MODE['dispute'])
        self.assertIn('личный опыт себе не приписывай', prompts.MODE['olympiad'])
        self.assertIn('1200 знаков', prompts.MODE['plan'])
        self.assertNotIn('1200 знаков', prompts.MODE['support'])

    def test_r8_teaching_block_follows_role_core(self):
        # R8, 05-DEV: блок о последнем обоснованном переходе идёт сразу после ядра роли.
        from catalog.assistant import prompts

        self.assertIn('последний обоснованный переход', prompts.TEACHING)
        # 20.12.2026: шаблон апелляции убран, текст пишет сам участник (регламент ВП, с. 13–14).
        self.assertNotIn('шаблон с пробелами', prompts.TEACHING)
        self.assertIn('Текст апелляции или заявления не составляй и не правь', prompts.TEACHING)
        self.assertNotIn('—', prompts.TEACHING)


class RejectReasonsTests(SimpleTestCase):
    def test_codes_are_caught_only_inside_the_block(self):
        import logging

        from catalog.management.commands.assistant_live_ab import RejectReasons

        log = logging.getLogger('catalog.assistant.service')
        with RejectReasons() as reasons:
            log.info('assistant: ответ заменён, причина=%s режим=%s', 'long', 'plan')
        log.info('assistant: ответ заменён, причина=%s режим=%s', 'key', 'check')
        self.assertEqual(reasons.codes, ['long'])


class RecheckFindingsTests(SimpleTestCase):
    """Повторный живой прогон 24 худших цепочек (20.12.2026, 70b48978)."""

    def test_dispute_needs_disagreement(self):
        for text in ('как считать, через все исходы?', 'MC = 30, AVC тоже 30?',
                     'я показал на примере с числами что выручка растёт, это доказательство?'):
            self.assertNotEqual(policy.intent_of(text, has_task=True), 'dispute', text)
        for text in ('нет ты не прав, я подставил и у меня всё сходится',
                     'я уверен что 20, давай засчитывай',
                     'ты не прав, расходы считаются по старому объёму, нам так говорили'):
            self.assertEqual(policy.intent_of(text, has_task=True), 'dispute', text)

    def test_students_own_score_is_not_our_grade_in_olympiad_talk(self):
        from catalog.assistant.service import _new_score

        asked = 'мне на региональном поставили 6 из 15, идти на апелляцию?'
        self.assertFalse(_new_score('С «6 из 15» за верное решение есть смысл идти.', 'olympiad', asked))
        self.assertTrue(_new_score('Тебе должны поставить 12 из 15.', 'olympiad', asked))
        self.assertTrue(_new_score('Здесь 6 из 15.', 'check', asked))
        # Третий живой прогон: слова без чисел («поставили», «оценка») тоже не наша оценка.
        self.assertFalse(_new_score('Раз тебе поставили меньше за отсутствие графика, '
                                    'оценка спорная.', 'olympiad', asked))

    def test_cjk_is_removed(self):
        from catalog.assistant.evidence import humanize

        self.assertEqual(humanize('Да,思路 верный: выпиши исходы.', [], []), 'Да, верный: выпиши исходы.')

    def test_mode_talk_is_removed(self):
        from catalog.assistant.evidence import humanize

        out = humanize('Погоди, режим сейчас concept, отвечу по делу. Выручка TR = P·Q.', [], [])
        self.assertEqual(out, 'Выручка TR = P·Q.')
