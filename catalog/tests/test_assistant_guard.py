"""Проверка текста нового помощника перед показом: раскрытие, сноски, ссылки (22.12.2026)."""
from types import SimpleNamespace as NS

from django.test import SimpleTestCase

from catalog.assistant import guard


def problem(answer, statement='', parts=()):
    rows = [NS(label=str(i), statement=s, answer=a) for i, (s, a) in enumerate(parts)]
    return NS(pk=1, statement=statement, answer=answer, parts=NS(all=lambda: rows))


def run(gate, *pieces):
    out = []
    for p in pieces:
        out += gate.feed(p)
        if gate.bad:
            return out
    return out + gate.flush()


class KeysTests(SimpleTestCase):
    def test_numbers_of_the_reference(self):
        for answer, want in ((r'$P = 30$, $Q = 1\,200$', {'30', '1200'}), (r'$\frac{1}{3}$', {'1/3'}),
                             ('12,5 руб.', {'12.5'}), ('12{,}5', {'12.5'}), ('−40', {'40'}), ('да', set())):
            with self.subTest(answer):
                self.assertEqual(guard.numbers(answer), want)

    def test_part_answers_count_too(self):
        self.assertEqual(guard.keys_of(problem('', parts=[('а', '45'), ('б', '70')])), {'45', '70'})


class GateTests(SimpleTestCase):
    def gate(self, keys=('30',), known='', sources=0, **extra):
        return guard.Gate(keys=set(keys), known=known, sources=lambda: sources, **extra)

    def test_discrimination_in_the_answer_stops_the_monopoly_rule(self):
        """Задача банка 53922: о дискриминации говорит только ответ, и MR = спрос там верно."""
        gate = self.gate(keys=())
        gate.learn('Q^d = 200 - 4P, MC = 10')
        self.assertEqual(''.join(run(gate, 'При совершенной ценовой дискриминации каждый платит свою цену.\n', 'Поэтому $MR = 50 - 0{,}25Q$.\n')).count('MR'), 1)
        self.assertEqual(gate.bad, '')
        plain = self.gate(keys=())
        plain.learn('Q^d = 200 - 4P, MC = 10')
        run(plain, 'Фирма одна.\n', 'Поэтому $MR = 50 - 0{,}25Q$.\n')
        self.assertEqual(plain.bad, 'math')

    def test_wrong_sum_is_stopped_twice_and_then_named(self):
        gate = self.gate(keys=())
        for _ in range(guard.SLIPS_MAX):
            self.assertEqual(run(gate, 'Итак, $90/3 = 31$. ', 'Дальше.'), [])
            self.assertEqual(gate.bad, 'math')
            gate.retry()
        self.assertIn('31', ''.join(run(gate, 'Итак, $90/3 = 31$. ', 'Дальше.')))
        self.assertEqual(gate.bad, '')
        self.assertIn('30', gate.unproved[0][1])

    def test_thinking_aloud_is_stopped_twice(self):
        for piece in ('| Прибыль | $60\\cdot 15 = 900$? | см. ниже |\n', 'Итог 32 рубля против старой прибыли 40, то есть 60? ', 'Стоп, пересчитаю. ', 'Нет, проверь: к 40 добавляется 32. ',
                      'Нет, аккуратнее: q = 19. '):
            gate = self.gate(keys=())
            run(gate, 'При цене 18 покупают шестеро. ')
            for _ in range(2):
                run(gate, piece + 'Дальше')
                self.assertEqual(gate.bad, 'aloud', piece)
                gate.retry()
            run(gate, piece)
            self.assertEqual(gate.bad, '')
        for piece in ('Сколько выйдет при цене 18, то есть сколько штук из 6? ', 'Верен ли вывод? Нет, цена не меняется. ',
                      'Что выходит при выпуске 5? ', 'Нет, это не так. '):
            gate = self.gate(keys=())
            run(gate, 'При цене 18 покупают шестеро. ', piece)
            self.assertEqual(gate.bad, '', piece)

    def test_inner_kitchen_is_cut_out(self):
        text = ''.join(run(self.gate(keys=()), 'Всё верно, ответ 10 (серверную проверку строк не прикрепил). Дальше края.\n',
                           'Поле student_steps пустое. Проверь край.'))
        self.assertEqual(text, 'Всё верно, ответ 10. Дальше края.\n Проверь край.')

    def test_english_word_next_to_a_formula_is_seen(self):
        gate = self.gate(keys=())
        run(gate, 'Сдвиг на $MC$ lawful только при постоянных издержках. ')
        self.assertEqual(gate.bad, 'language')
        for piece in ('Вот это и есть «регионalная» часть. ', 'Потолок связывающий: monopoly price $P$ выше 45. ', 'Урожай ограничен, поэтому Optimization идёт сразу по двум рынкам. ',
                      'Долг растёт из-за elected-правительств. ', 'Доля -government заимствований растёт. '):
            gate = self.gate(keys=())
            run(gate, piece)
            self.assertEqual(gate.bad, 'language', piece)
        for piece in ('Сдвиг спроса, ceteris paribus, меняет цену. ', 'Фирма Boeing снижает цену. ', 'IT-компания и web-сайт платят налог. ', 'Точка-tie здесь ни при чём. '):
            gate = self.gate(keys=())
            run(gate, piece)
            self.assertEqual(gate.bad, '', piece)

    def test_clean_text_passes_byte_for_byte(self):
        text = 'Запиши $MR = 100 - 2Q$.\n\n1. Приравняй к $MC$.  \n2. Проверь\tграницу: $\\frac{a}{b}$!\n'
        for size in (1, 3, 7, 1000):
            with self.subTest(size):
                gate = self.gate()
                self.assertEqual(''.join(run(gate, *[text[i:i + size] for i in range(0, len(text), size)])), text)
                self.assertEqual(gate.bad, '')

    def test_key_never_reaches_the_screen(self):
        for leak in ('Выходит $P = 30$.', 'Цена равна 30 рублям.', 'P=30', 'получишь 30,0', r'$\boxed{30}$'):
            with self.subTest(leak):
                gate = self.gate()
                out = ''.join(run(gate, 'Начни с выручки. ', leak[:5], leak[5:], ' Проверь.'))
                self.assertEqual(out, 'Начни с выручки. ')
                self.assertEqual(gate.bad, 'key')

    def test_fraction_key(self):
        gate = self.gate(keys=('1/3',))
        run(gate, r'Доля равна $\frac{1}{3}$ рынка.')
        self.assertEqual(gate.bad, 'key')

    def test_number_the_student_wrote_or_saw_is_not_a_leak(self):
        gate = self.gate(known='MC = 30, у меня вышло 45')
        run(gate, 'У тебя MC = 30, это верно.')
        self.assertEqual(gate.bad, '')

    def test_number_inside_another_number_is_not_a_leak(self):
        gate = self.gate()
        run(gate, 'Возьми 130 и 30,5 и 1300.')
        self.assertEqual(gate.bad, '')

    def test_single_digit_key_needs_a_result_context(self):
        gate = self.gate(keys=('2',))
        run(gate, 'Шаг 2. Есть 2 фирмы.\n2. Дальше сам. ')
        self.assertEqual(gate.bad, '')
        for leak in ('Значит, $Q = 2$.', 'Ответ: 2.', 'Получается 2.'):
            gate = self.gate(keys=('2',))
            run(gate, leak)
            self.assertEqual(gate.bad, 'key', leak)

    def test_open_gate_shows_the_solution(self):
        gate = self.gate(closed=False)
        self.assertEqual(''.join(run(gate, 'Ответ: $P = 30$.')), 'Ответ: $P = 30$.')

    def test_grade_is_not_given(self):
        for text in ('Я бы поставил 7 баллов из 10.', 'Поставлю тебе 12.', 'Ты получишь 15 баллов.'):
            gate = self.gate(keys=())
            run(gate, text)
            self.assertEqual(gate.bad, 'score', text)
        gate = self.gate(keys=())
        run(gate, 'Для проверки второго тура нужно не меньше 40 баллов из 100.')
        self.assertEqual(gate.bad, '')

    def test_footnotes_without_a_source_are_removed(self):
        gate = self.gate(sources=2)
        self.assertEqual(''.join(run(gate, 'Ставка 15 % [1]. Прогноз [3] снижен [2]. $x_{[7]}$')),
                         'Ставка 15 % [1]. Прогноз снижен [2]. $x_{[7]}$')
        self.assertEqual(gate.cited, {1, 2})

    def test_invented_links_are_removed_known_ones_stay(self):
        gate = self.gate(links={'https://cbr.ru/key'})
        text = 'Смотри [сайт ЦБ](https://cbr.ru/key) и [тут](https://fake.example/x), https://bad.example/y.'
        self.assertEqual(''.join(run(gate, text)), 'Смотри [сайт ЦБ](https://cbr.ru/key) и тут, .')

    def test_long_text_without_a_boundary_is_not_held_forever(self):
        gate = self.gate()
        self.assertTrue(gate.feed('слово ' * 200))
