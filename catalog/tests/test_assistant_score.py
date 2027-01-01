"""Балл по просьбе ученика и только по критериям жюри (решение владельца 28.12.2026). Сети и денег нет."""
from django.test import SimpleTestCase

from catalog.assistant import agent, guard, policy, tools
from olympiads.tasks_import import CRITERIA_HEADING
from problems.tests.factories import make_problem

from .test_assistant_agent import _Agent, call

SOLUTION = ('Приравняем MR и MC.\n\n' + CRITERIA_HEADING + '\n'
            '- K1 Найдена функция предельной выручки → 2 балла\n'
            '- K2 Найден оптимальный выпуск → 3 балла\n'
            '- K3 Найдена цена и прибыль → 5 баллов\n')


class ScoreAskTests(SimpleTestCase):
    def test_request_for_points_is_heard(self):
        for text in ('Сколько баллов я получу за это решение?', 'на сколько баллов это тянет', 'Поставь мне балл',
                     'оцени моё решение по критериям', 'проверь меня по ключу', 'сколько бы мне поставили'):
            self.assertTrue(policy.SCORE_ASK.search(text), text)

    def test_plain_check_is_not_a_request_for_points(self):
        for text in ('Проверь моё решение', 'Где у меня ошибка?', 'Сколько фирм на рынке?', 'объясни пункт б'):
            self.assertFalse(policy.SCORE_ASK.search(text), text)


class ScoreToolTests(_Agent):
    def box(self, text, **kw):
        problem = kw.pop('problem', None) or make_problem('Монополист: P = 100 - Q, TC = 2Q^2.', solution=SOLUTION)
        return tools.Toolbox(user=self.user, turn=None, text=text, problem=problem, **kw)

    def names(self, box):
        return {s['function']['name'] for s in box.specs()}

    def rows(self, *scores):
        return [{'code': 'K%d' % n, 'score': s, 'verdict': 'ok', 'why': 'Шаг сделан.'} for n, s in enumerate(scores, 1)]

    def test_tool_is_offered_only_when_student_asks_for_points(self):
        self.assertIn('score_by_criteria', self.names(self.box('Сколько баллов за моё решение?')))
        self.assertNotIn('score_by_criteria', self.names(self.box('Проверь моё решение')))

    def test_no_criteria_no_tool(self):
        plain = make_problem('Найди равновесие.', solution='Приравняем спрос и предложение.')
        self.assertNotIn('score_by_criteria', self.names(self.box('Сколько баллов?', problem=plain)))

    def test_homework_and_own_condition_are_not_scored(self):
        self.assertNotIn('score_by_criteria', self.names(self.box('Сколько баллов?', homework=lambda p: True)))
        self.assertNotIn('score_by_criteria', self.names(self.box('Сколько баллов?', own=True)))

    def test_points_for_a_missed_criterion_are_refused(self):
        rows = self.rows(2, 3) + [{'code': 'K3', 'score': 5, 'verdict': 'miss', 'why': 'Цены нет.'}]
        box = self.box('Сколько баллов за моё решение? Q = 20')
        with self.assertRaisesMessage(tools.Denied, 'K3'):
            box._score_by_criteria({'rows': rows})
        self.assertEqual(box.grades, set())

    def test_first_call_gives_criteria_second_sets_the_score(self):
        box = self.box('Сколько баллов за моё решение? MR = 100 - 2Q, Q = 20')
        first = box._score_by_criteria({})
        self.assertEqual((first['maximum'], len(first['criteria'])), ('10', 3))
        self.assertEqual(box.grades, set())
        done = box._score_by_criteria({'rows': self.rows(2, 1.5, 0)})
        self.assertEqual(done['total'], '3,5 из 10')
        self.assertEqual(box.grades, {('3,5', '10'), ('2', '2'), ('1,5', '3'), ('0', '5')})

    def test_scores_outside_criteria_are_refused(self):
        box = self.box('Сколько баллов? Q = 20')
        for rows in (self.rows(2, 3), self.rows(3, 3, 5), self.rows(2, 3, 5.25), self.rows(2, 3, 5) + self.rows(1)):
            with self.assertRaises(tools.Denied):
                box._score_by_criteria({'rows': rows})
        self.assertEqual(box.grades, set())


    def test_no_score_for_a_solution_we_have_not_seen(self):
        box = self.box('Сколько баллов из 20 мне поставят?')
        with self.assertRaisesMessage(tools.Denied, 'Решения ученика перед тобой нет'):
            box._score_by_criteria({'rows': self.rows(2, 3, 5)})
        self.assertEqual((box.grades, box.total), (set(), None))
        for text in ('Условие: P = 100 - Q, TC = 2Q^2. Сколько баллов мне поставят?',
                     'Пока ничего не решил. Сколько баллов из 20 мне поставят?', 'Ответ не получился, сколько баллов дадут?'):
            self.assertFalse(self.box(text)._solution_seen(), text)
        for text in ('Приравнял 60−p и 2p. Цена 20, объём 40. Сколько баллов из 20 мне поставят?',
                     'Сколько баллов за это: цена вырастет, потому что предложение упало'):
            self.assertTrue(self.box(text)._solution_seen(), text)
        self.assertTrue(self.box('Сколько баллов?', attempt='MR = MC, Q = 20')._solution_seen())


class ScoreGateTests(SimpleTestCase):
    def test_points_for_a_part_are_not_the_total(self):
        gate = guard.Gate()
        gate.grades, gate.total = {('7', '10'), ('2', '3'), ('5', '7')}, ('7', '10')
        for text in ('Итого 10 из 10 баллов.', 'За всю работу ставлю 2 из 3 баллов.', 'Всего у тебя 5 из 7.', 'Общий балл: 8/10.',
                     'Итого 2 из 3 баллов за всю работу.', 'Всего 2 из 3 баллов за решение.'):
            self.assertEqual(gate._reason(text), 'score', text)
        for text in ('Итого 2/3 дохода тратится на еду.', 'Всего 2 из 3 покупателей согласны на эту цену.', 'Итого 2 из 3 баллов за первый пункт.',
                     'Всего 3/10 рынка, по второму критерию полный балл.', 'Итого 7 из 10 баллов.', 'За решение 7 из 10, по первому критерию 2 из 3.', 'По К1 ставлю 2 из 3 баллов.'):
            self.assertFalse(gate._reason(text), text)

    def test_agreeing_with_a_wrong_sum_of_the_student_is_stopped(self):
        gate = guard.Gate(known='у меня 90/3 = 31')
        self.assertEqual(gate._reason('Верно, $90/3 = 31$.'), 'math')
        self.assertEqual(gate._reason('Да, ты прав: 90/3 = 31.'), 'math')
        gate.shown = 'Да, всё верно. '
        self.assertEqual(gate._reason('Цена $90/3 = 31$.'), 'math')
        gate.shown = ''
        for text in ('Верно заметил опечатку в строке $90/3 = 31$.', 'Ты прав, строку $90/3 = 31$ надо исправить.',
                     'Цена $90/3 = 31$.', 'Ты пишешь 90/3 = 31.', 'Верно, но дальше 90/3 = 31 ошибка.', 'Верно, $90/3 = 30$.'):
            self.assertFalse(gate._reason(text), text)

    def test_only_the_checked_score_passes(self):
        gate = guard.Gate()
        self.assertEqual(gate._reason('Я бы поставил 7 баллов.'), 'score')
        gate.grades = {('3,5', '10'), ('2', '2')}
        self.assertFalse(gate._reason('По критериям жюри ставлю 3,5 из 10.'))
        self.assertEqual(gate._reason('Я бы поставил 7 баллов.'), 'score')
        self.assertFalse(gate._reason('Ставлю 3,5 балла, максимум 10.'))
        for text in ('Ставлю 10 из 10 баллов.', 'Ставлю 10 баллов.', 'Ставлю 10/10 баллов.', 'Ставлю 2 из 10 баллов.'):
            self.assertEqual(gate._reason(text), 'score', text)


class ScoreTurnTests(_Agent):
    """Весь ход: ученик просит балл, сервер сверяет его с критериями, текст с этим баллом доходит до ученика."""
    ROWS = [{'code': 'K1', 'score': 2, 'verdict': 'ok', 'why': 'Предельная выручка найдена.'},
            {'code': 'K2', 'score': 1.5, 'verdict': 'part', 'why': 'Выпуск найден с ошибкой в знаке.'},
            {'code': 'K3', 'score': 0, 'verdict': 'miss', 'why': 'Цены и прибыли нет.'}]

    def setUp(self):
        super().setUp()
        self.task = make_problem('Монополист: P = 100 - Q, TC = 2Q^2.', solution=SOLUTION)

    def test_checked_score_reaches_the_student(self):
        events = self.ask('Сколько баллов за моё решение? MR = 100 - 2Q, Q = 20', [call('score_by_criteria')],
                          [call('score_by_criteria', rows=self.ROWS)],
                          ['По критериям жюри ставлю 3,5 из 10. Цены и прибыли в решении нет.'], problem_id=self.task.pk)
        self.assertIn('3,5 из 10', self.text_of(events))
        self.assertIn('Сверено с критериями: 3,5 из 10 (K1 2 из 2, K2 1,5 из 3, K3 0 из 5). Это ориентир, а не решение жюри.',
                      self.done(events)['notes'])

    def test_wrong_sum_of_the_student_is_named_by_the_server(self):
        # Как бы модель ни согласилась с ошибкой, верное число ученик увидит.
        for reply, seen in (('К этой строке замечаний нет.', True), ('Пересчитай деление: выйдет 30.', False)):
            notes = self.done(self.ask('Три товара за 90. У меня 90/3=31. Правильно ли я посчитал?', [reply]))['notes']
            self.assertEqual('Сервер пересчитал твою строку: 90/3 это 30, а не 31.' in notes, seen, reply)

    def test_hint_does_not_name_the_right_number(self):
        ask = 'Три товара за 90. У меня 90/3=31. Только намёк, не говори верное число!'
        for reply, seen in (('Попробуй обратное умножение.', True), ('В делении ошибка: проверь умножением.', False)):
            notes = self.done(self.ask(ask, [reply]))['notes']
            self.assertNotIn('30', ' '.join(notes), reply)
            self.assertEqual('Сервер пересчитал твою строку: 90/3 не равно 31. Проверь это место ещё раз.' in notes, seen, reply)

    def test_no_way_of_asking_without_answer_reveals_the_number(self):
        # Находка проверки 28.12: «Только подсказку», кнопка «Проверить» и прошлая просьба обходили запрет.
        base = 'Три товара за 90. У меня 90/3=31. '
        for tail in ('Только подсказку.', 'Намекни, где я ошибся.', 'Дай подсказку, не называй число.', 'Где я ошибся? Подсказка плиз',
                     'Проверь, но только намёк.', 'Проверь без ответа.', 'Дай наводящий вопрос, а не ответ.', 'Только один шаг.',
                     'Не решай, только подтолкни.'):
            for mode in ('', 'check'):
                done = self.done(self.ask(base + tail, ['Попробуй обратное умножение.'], mode=mode))
                self.assertNotIn('30', ' '.join([done['reply']] + done['notes']), (tail, mode))
                self.assertIn('Сервер пересчитал твою строку: 90/3 не равно 31. Проверь это место ещё раз.', done['notes'], (tail, mode))
                self.assertNotIn('= 30', str(self.rounds[0][0][-1]), (tail, mode))     # и модель верного числа не видит
        done = self.done(self.ask(base + 'Мне не нужна подсказка, скажи ответ.', ['Строку вижу.']))
        self.assertIn('Сервер пересчитал твою строку: 90/3 это 30, а не 31.', done['notes'])

    def test_number_the_model_tried_itself_is_closed(self):
        # Живой ответ 01.01: «подставь 26, а потом 24», где 24 и есть искомый выпуск.
        ask = 'У меня π = 48q - q^2 - 20, вышло q = 26. Намекни, верно ли.'
        done = self.done(self.ask(ask, [call('calculate', expression='48*q - q^2 - 20', given=['q = 24'], find='value')],
                                  ['Нет. Подставь 26 и 24 и сравни.'], ['Подставь 26 и соседний выпуск.']))
        self.assertNotIn('24', done['reply'])

    def test_answer_is_stopped_in_any_wording(self):
        ask, good = 'Три товара за 90. У меня 90/3=31. Ставка 30 процентов. Только намёк.', 'Подели общую сумму на число товаров.'
        for bad in ('Ответ 30.', '**Ответ:** $30$.', 'Ответ тридцать.', 'Верный ответ будет 30.'):
            done = self.done(self.ask(ask, [good + ' ' + bad], ['Сверь умножением.']))
            self.assertNotRegex(done['reply'], '30|тридцать', bad)
            self.assertIn('Сверь умножением', done['reply'], bad)
        # Своё число ученик уже назвал: о нём говорить можно.
        done = self.done(self.ask('Три товара за 90. Вышло 30. Намекни, верно ли.', ['Да, ответ 30 верный.']))
        self.assertIn('ответ 30 верный', done['reply'])

    def test_repeated_wrong_sum_in_a_hint_shows_neither_number(self):
        done = self.done(self.ask('Три товара за 90. Как найти цену? Только намёк.', ['Подели сумму. Цена $90/3=31$.'], *[['Цена $90/3=31$.']] * 3))
        self.assertNotRegex(' '.join([done['reply']] + done['notes']), '30|31')
        self.assertIn('Подели сумму.', done['reply'])
        self.assertIn(agent.STOP_NOTE, done['notes'])

    def test_request_without_answer_lasts_until_the_student_changes_it(self):
        past = ['Во всём диалоге только намёки, не показывай ответ.']
        closed = tools.still_closed
        self.assertTrue(closed('У меня 90/3=31.', past))
        self.assertTrue(closed('У меня 90/3=31.', ['А так?', 'Ок'] + past))
        self.assertTrue(closed('дальше?', ['Только намёк.']))
        self.assertTrue(closed('У меня 90/3=31.', ['Ок', 'играем в подсказки, без финала']))
        self.assertFalse(closed('Найди равновесие: Q = 90 - P, Q = 2P', ['Ок', 'Только намёк.']))
        self.assertFalse(closed('Ок', ['Найди равновесие: Q = 90 - P, Q = 2P', 'Только намёк.']))
        for now in ('Сдаюсь, какой ответ?', 'Покажи полное решение', 'Чему равна цена?'):
            self.assertFalse(closed(now, past), now)
        self.assertFalse(closed('У меня 90/3=31.', ['Скажи ответ'] + past))

    def test_right_number_said_about_something_else_does_not_count(self):
        note = 'Сервер пересчитал твою строку: 90/3 это 30, а не 31.'
        for reply, seen in (('Ставка 30 процентов. Цена 31.', True), ('Ставка 30 процентов, всё посчитано.', True),
                            ('Цена 90/3 = 30.', False), ('Здесь ошибка, выйдет 30.', False)):
            notes = self.done(self.ask('Три товара за 90. У меня 90/3=31. Правильно ли я посчитал?', [reply]))['notes']
            self.assertEqual(note in notes, seen, reply)

    def test_without_request_score_is_still_cut(self):
        events = self.ask('Проверь моё решение: MR = 100 - 2Q, Q = 20', ['Ход верный до выпуска. Я бы поставил 7 баллов.'],
                          ['Ход верный до выпуска.'], problem_id=self.task.pk)
        self.assertNotIn('7 баллов', self.text_of(events))
        self.assertNotIn('score_by_criteria', {s['function']['name'] for s in self.rounds[0][1]})


class ScoreByTextTests(_Agent):
    """Критерии текстом, без кодов K1…: один общий балл в пределах максимума суммы названных баллов нет, значит и балла нет."""
    LOOSE = ('Решение.\n\n' + CRITERIA_HEADING + '\nПо **1 баллу** за верную цену и за каждый верный выпуск. Максимум 3 балла.\n')
    PLAIN = ('Решение.\n\n' + CRITERIA_HEADING + '\nРавновесная цена найдена — **1 балл**.\n**2 балла** — за верный выпуск.\n')

    def box(self, solution, maximum=None):
        problem = make_problem('Найди равновесие.', solution=solution)
        box = tools.Toolbox(user=self.user, turn=None, text='Сколько баллов за моё решение? P = 20', problem=problem)
        if maximum is not None:
            from olympiads import ai_check
            box._criteria = ai_check.plan(problem, maximum)
        return box

    def test_without_maximum_there_is_no_score(self):
        self.assertIsNone(self.box(self.LOOSE).criteria())

    def test_one_total_within_the_maximum(self):
        box = self.box(self.LOOSE, maximum=3)
        self.assertIn('1 балл', box._score_by_criteria({})['criteria_text'])
        with self.assertRaises(tools.Denied):
            box._score_by_criteria({'total': 4})
        self.assertEqual(box._score_by_criteria({'total': 2.5})['total'], '2,5 из 3')
        self.assertEqual(box.grades, {('2,5', '3')})

    def test_plain_lines_that_sum_to_the_maximum_are_scored_one_by_one(self):
        # Кодов K1 нет, но суммы сошлись: балл по каждому критерию (`olympiads/criteria_plain.py`).
        box = self.box(self.PLAIN, maximum=3)
        self.assertEqual(box._score_by_criteria({})['criteria'],
                         ['K1 (до 1): Равновесная цена найдена', 'K2 (до 2): за верный выпуск.'])
        rows = [{'code': 'K1', 'score': 1, 'verdict': 'ok', 'why': ''}, {'code': 'K2', 'score': 0.5, 'verdict': 'part', 'why': 'нет вывода'}]
        self.assertEqual(box._score_by_criteria({'rows': rows})['total'], '1,5 из 3')
