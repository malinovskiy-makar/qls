"""Точная алгебра помощника и проверка его собственного счёта перед показом (27.12.2026)."""
import json
import tempfile
import time
from fractions import Fraction
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from catalog import checks
from catalog.assistant import agent, algebra, calc, context, entry, guard, library, prompts, tools
from problems.models_platform import ChatTurn
from problems.tests.factories import make_problem

from .test_assistant_agent import _Agent, call


def solved(rows, *find):
    return [{k: algebra.show(v) for k, v in s.items()} for s in algebra.solve(rows, find)['solutions']]


class AlgebraTests(SimpleTestCase):
    def best(self, goal, var='Q', given=(), **edges):
        got = algebra.extremum(goal, var, algebra.definitions(list(given))[0], **edges)
        return [algebra.show(x) for x in got['at']], algebra.show(got['value']) if got['value'] is not None else None

    def test_equilibrium_with_tax(self):
        got = solved(['Pb = Ps + 6', 'Qs = 2Ps - 10', 'Qd = 50 - Pb', 'Qd = Qs'])
        self.assertEqual(got, [{'Pb': '24', 'Ps': '18', 'Qd': '26', 'Qs': '26'}])

    def test_letters_stay_letters(self):
        self.assertEqual(solved(['q1 = (a-c-b*q2)/(2b)', 'q2 = (a-c-b*q1)/(2b)']),
                         [{'q1': '(a - c)/(3*b)', 'q2': '(a - c)/(3*b)'}])
        got = solved(['P = a - bQ', 'MR = a - 2bQ', 'MC = c', 'MR = MC'], 'Q', 'P')[0]
        self.assertEqual((got['Q'], got['P']), ('(a - c)/(2*b)', '0,5*a + 0,5*c'))

    def test_quantity_may_be_a_word(self):
        rows = ['P = a - bQ', 'MR = a - 2bQ', 'MC = c', 'MR = MC', 'profit = PQ - cQ', 'Q_total = 2Q']
        got = solved(rows, 'Q', 'P', 'profit', 'Q_total')[0]
        self.assertEqual(got['profit'], solved(['x = (a - c)^2/(4b)'], 'x')[0]['x'])
        self.assertEqual(got['Q_total'], '(a - c)/b')

    def test_two_roots_and_no_roots(self):
        self.assertEqual(solved(['x + y = 10', 'x*y = 21']), [{'x': '7', 'y': '3'}, {'x': '3', 'y': '7'}])
        self.assertEqual(solved(['x*y = 0', 'x + y = 5']), [{'x': '5', 'y': '0'}, {'x': '0', 'y': '5'}])
        self.assertEqual(solved(['x = 1', 'x = 2']), [])

    def test_root_that_kills_denominator_is_dropped(self):
        self.assertEqual(solved(['(Q^2 - 4)/(Q - 2) = 4']), [])

    def test_cubic_root_is_marked_approximate(self):
        self.assertEqual(solved(['P^3 = 2P + 5']), [{'P': '≈2,0946'}])

    def test_both_optima_of_piecewise_cost(self):
        # P02 из живых ответов 20.12.2026: помощник отбросил верный выпуск 6.
        at, value = self.best('PQ - TC', given=['P = 10 - Q/3', 'TC = min(Q^2/2; 25+(Q-5)^2/2)'], high='30')
        self.assertEqual((at, value), (['6', '9'], '30'))

    def test_corner_beats_vertex(self):
        self.assertEqual(self.best('50Q - Q^2', high='10'), (['10'], '400'))
        self.assertEqual(self.best('PQ - 60Q', given=['P = 40 - Q'], high='40'), (['0'], '0'))

    def test_whole_units(self):
        self.assertEqual(self.best('10√L - 2L', 'L', high='100', whole=True)[0], ['6'])
        self.assertEqual(self.best('7Q - Q^2', whole=True), (['3', '4'], '12'))

    def test_growth_without_bound(self):
        self.assertEqual(self.best('5Q'), ([], None))

    def test_minimum_of_average_cost(self):
        got = algebra.extremum('TC/Q', 'Q', algebra.definitions(['TC = 2Q^2+10Q+50'])[0], '1', '100', least=True)
        self.assertEqual(([algebra.show(x) for x in got['at']], algebra.show(got['value'])), (['5'], '30'))

    def test_total_cost_is_area(self):
        # C31: TC из MC = 2Q это Q², а не 2Q·Q.
        self.assertEqual(algebra.show(algebra.integral('2Q', 'Q', {}, '0', 'Q')), 'Q^2')
        self.assertEqual(algebra.show(algebra.integral('100-Q-60', 'Q', {}, '0', '40')), '800')

    def test_joined_letters(self):
        self.assertEqual(algebra.names(algebra.parse('PQ - bQ')), {'P', 'Q', 'b'})
        self.assertEqual(algebra.names(algebra.parse('MC + Qd + q1 + px + MR1')), {'MC', 'Qd', 'q1', 'px', 'MR1'})

    def test_derivative_as_the_model_writes_it(self):
        # Живой вызов 27.12.2026: модель прислала MR = d(TR)/dQ вместо готовой формулы.
        got = solved(['P = 100 - Q', 'TC = 2Q^2 + 10Q + 50', 'TR = P*Q', 'MR = d(TR)/dQ', 'MC = dTC/dQ', 'MR = MC'])[0]
        self.assertEqual((got['Q'], got['P'], got['MC']), ('15', '85', '70'))
        self.assertEqual(algebra.show(algebra.exact(algebra.unfold(algebra.parse('d((a-bQ)Q)/dQ'), {}))), '-2*Q*b + a')
        with self.assertRaises(calc.CalcError):
            solved(['MR = d(TR)/dQ', 'MR = 20'])

    def test_function_is_not_a_product(self):
        self.assertEqual(self.best('TR(Q) - TC(Q)', given=['TR(Q) = 100Q - Q^2', 'TC(Q) = 20Q']), (['40'], '1600'))
        for vague in ('P(5) + 1', 'TC(0)', 'P(Q)*Q'):
            with self.assertRaises(calc.CalcError):
                algebra.parse(vague)
        self.assertEqual(algebra.show(algebra.exact(algebra.parse('2(3+1) + min(2; 3)'))), '10')

    def test_limits(self):
        for bad in ('(a+b+c+d+f+g)^12', 'x' * 400, '9^12^12', '__import__("os")'):
            with self.assertRaises(calc.CalcError):
                algebra.exact(algebra.parse(bad))
        with self.assertRaises(calc.CalcError):
            algebra.solve(['x = %d' % n for n in range(30)])


class SlipTests(SimpleTestCase):
    def test_finds_wrong_sums(self):
        self.assertEqual(calc.slips('$120/4 = 40$'), [('120/4', '40', '30')])
        # Сумма округлённых слагаемых: последний знак плывёт законно, ошибка больше округления остаётся ошибкой.
        self.assertEqual(calc.slips('$-100 + 54{,}55 + 49{,}59 = 4{,}13$'), [])
        self.assertEqual(calc.slips(r'$\frac{500}{121} = -100 + 54{,}55 + 49{,}59$'), [])
        self.assertTrue(calc.slips('$-100 + 54{,}55 + 49{,}59 = 4{,}16$'))
        self.assertEqual(calc.slips(r'$$Q = 100 - 2 \cdot 30 = 50$$')[0][1:], ('50', '40'))

    def test_keeps_silent(self):
        for text in ('$10/3 = 3{,}33$', '$100/3 = 33$', r'$\frac{1}{2} \cdot 20 \cdot 40 = 400$', '$0{,}2 = 20\\%$',
                     r'$2\frac{1}{2} = 2{,}5$', r'$\text{20\% от }500 = 100$', '$P = 30, Q = 40$', '120/4 = 40',
                     r'$\frac{7}{3} \approx 2{,}3$', r'$1\,600 = 40 \cdot 40$', '$TC(0) = 36$', '$Q_d(0) = 100$', '$MR(0) = P(0) = 100$', '$U(0) = 5$',
                     '$f(0) = 3$', '$q_1 = q_2 = 5$'):
            self.assertEqual(calc.slips(guard.plain(text)), [], text)

    def test_plain_text_sums(self):
        # Бесплатный прогон 27.12.2026: «50 - 24 = 30» без долларов прошло мимо проверки
        for text, wrong in (('Q = Qd = 50 - Pd = 50 - 24 = 30', [('50 - 24', '30', '26')]),
                            ('Q = 2×18 - 10 = 36 - 10 = 30', [('36 - 10', '30', '26')]),
                            ('Q = 2P - 10 = 36 - 10 = 30', [('36 - 10', '30', '26')]),
                            ('Сборы: 6 × 30 = 190.', [('6 × 30', '190', '180')])):
            self.assertEqual(calc.plain_slips(text), wrong, text)
        for text in ('Q = 50 - 24 = 26', 'P - 5 - 3 = 2', '15 000 × 2 = 30 тыс.', '20 - 5% = 19', '10/3 = 3,33', '3Q - 5 = 10',
                     'задача 3 - 5 = Q', 'п. 2 = 3', '1) 5 = 5', '2 × 3 = 6, 4 - 1 = 3', '(40 - 2*10) + (30 - 10) = 20 + 20 = 40',
                     '1 000 - 400 = 600', '0,5 * 6 * 4 = 12', 'MR = 10 - 2*5 = 0', '2^3 - 1 = 7', '5 + 3 = 8 руб.', '-5 + 3 = -2'):
            self.assertEqual(calc.plain_slips(text), [], text)
        # Верные записи glm-5.4, которые обрывали ответ (экзамен 27.12.2026)
        for text in ('π1 = 19·171 = 3249', 'π(20) = 50·(240·20 − 6·400) = 120 000', 'Q_СЦ(9) = 40 − 36 = 4', 'Прибыль фирмы 1 = 50·20 − 400 = 600',
                     'НДФЛ 2025 = 0,3 + 0,4 = 0,7', 'Выручка 120·90 = 10.800', '10.800 / 2 = 5400', '1.125 * 8 = 9'):
            self.assertEqual(calc.plain_slips(text), [], text)
        for text in ('Прибыль фирмы 1 = 50·20 − 400 = 700', 'Выручка 120·90 = 10.900'):
            self.assertEqual(len(calc.plain_slips(text)), 1, text)

    def test_foreign_ways_to_write_numbers(self):
        """Записи из решений банка, которые проверка считала неверным счётом (прогон 27.12.2026)."""
        for text in (r'$153*100=15 \ 300$', r'$500 \cdot 1500 = 750{,}000$', 'НДФЛ $2024=5*0,13+(15-5)*0,15$', '$160*840 = 134,4$ тыс. руб.',
                     '($45$ мин $*9$ руб/мин) $+20=405+20=425$', '75 + 124 – $146 = 53$', '$(700/300)/(-295/395) = 2,333/(-0,747)$',
                     r'при $x = 39{,}2 : \frac{14000 - 250 \cdot 39{,}2}{200} = 21$', '$0,33*300 = 100$', '$8000*160=1$ млн $280$ тыс.', r'$R = 1/5 = 200$ млрд'):
            self.assertEqual(calc.slips(text), [], text)
        for text in ('2%*12*4000=960', r'1600\*(44-34)/100=160', 'Ц*2000 – 209000 – 100000 = 0', 'Pн2/4=1', '1144х4 + 6500 = 11076', '10∙5+5+15∙15+10=290',
                     '200 — 15 * 5 = 125', '1⁄2 + 1/3 = 5/6', '98 / 1,87$^2$ = 98 / 3,4969', r'100 % $\times$ (0,2 – 0) = 20', '$S_L$ = 400 + 4*500',
                     '20000 : 5 x 3 = 12000', '1000*2 = 2 тыс.', '1000 облигаций * (990 – 980) = 150 000', '1279 422,84 + 1 = 1279 423,84', r'цена \$700 = 7*100', r'\( 20{,}5 \cdot 2 = 41 \)', r'итого 20{,}5 * 2 = 41'):
            self.assertEqual(calc.plain_slips(text), [], text)
        for text in (r'\( 20{,}5 \cdot 2 = 42 \)', r'$153*100=15 \ 400$', r'$500 \cdot 1500 = 760{,}000$', '$2,333/0,747 = 3,5$', '$0,5*24 = 13$', 'итог $120/4 = 40$.', '$24*2 = 50$ *Ответ*', '$24*2 = 50$ Проценты',
                     r'$\frac{100}{1 + 1} = 53,33$ тыс.', '$120 : 4 = 40$', 'При $Q = 10$: $24*2 = 50$', r'на $3,2\%$ : $100-103,2=3,2$', r'$118\ 224 \times 0,13 = 15\ 733,12$'):
            self.assertEqual(len(calc.slips(text)), 1, text)
        for text in (r'итого 20{,}5 * 2 = 42', '**6 × 30 = 190**', '10∙5+5 = 65', '1144х4 = 4577', 'сборы 2 * (3 + 4) = 15', '1000 * 0,13 = 126', '200*1,05 = 211', '24*2 = 50\nP = 5', '24*2 = 50. Q=3',
                     '12*5 = 70 тыс. руб.', '120 : 4 = 40 и 24*2 = 50',
                     'При Q = 10: 24*2 = 50', 'При $Q = 10$: 24*2 = 50', 'Пункт 2: 24*2 = 50', 'Прибыль (в рублях): 24*2 = 50'):
            self.assertEqual(len(calc.plain_slips(text)), 1, text)

    def test_one_strange_line_does_not_stop_the_check(self):
        ahead = tools.Toolbox.formulas_ahead
        for text in ('1) P = 100 − 2Q\n2) MR = 100 − 2Q\n3) MC = 20\n4) 100 − 2Q = 20\n5) Q = 40', 'P = 100 - 2Q\n100-2Q=)20\nMR = 100 - 2Q',
                     'P = 100 - 2Q. MR = 100 - 2Q.\nБ) Если введут налог 10, то MC = 30.'):
            self.assertEqual(len(ahead(text)), 1, text)
        for q in ('Q_d', 'Q^d', 'Q^{D}', 'Qd'):
            self.assertEqual((len(ahead('Спрос $%s=100-P$, $MR=100-Q$' % q)), ahead('Спрос $%s=100-P$, $MR=100-2Q$' % q)), (1, []), q)
        for text in ('Две фирмы, P = 100 - Q, TC = 10Q, MR = 100 - 2Q - 10', 'Совершенная дискриминация: P = 100 - Q, MR = 100 - Q',
                     'P = 100 - Q. У второй фирмы MR = 60 - Q', '$TC=Q^2$, $MC=2Q$. При $Q = 3$ имеем $TC = 9$', 'MC=0,4Q+10, TC = 3300', 'TC = Q^2 + 60Q, при Q = 5 MC = 70', 'Если спрос вырос: P = 100 - Q, MR = 100 - Q', 'P = 100 - 2Q\nMR = 100 - 4Q'):
            self.assertEqual(ahead(text), [], text)

    def test_label_before_equals_is_not_a_sum(self):
        for text in ('получим 15 % от 400 = 60', 'Год 1 = 30, Год 2 = 40', 'прибыль 3*3000 = 9 тысяч'):
            self.assertEqual([x['verdict'] for x in algebra.steps(algebra.written(text) or ['1 = 1'])['lines'] if x['verdict'] == 'неверно'], [], text)
        self.assertEqual(algebra.written('Фирма 1 = 50*20 - 400 = 600'), ['50*20 - 400 = 600'])
        self.assertEqual(algebra.written('40 = 100 - 60'), ['40 = 100 - 60'])
        for text in ('50-0.5L=5+0.5L: L=45', r'U_1^0 = 10 \cdot 5 = 50', r'\pi^{\text{И}}_2 = 25 \cdot 2=50', r'C = \frac{11{,}000}{1.1} = 10{,}000', '- 10 *3000=30000', 'МР (5) = 21', 'Потребление (100) – Импорт (10) = 90', '4) 100 - 2*40 = 20'):
            self.assertEqual([x['verdict'] for x in algebra.steps(algebra.written(text))['lines'] if x['verdict'] == 'неверно'], [], text)

    def test_students_own_mistake_may_be_quoted(self):
        gate = guard.Gate(known='у меня вышло 120/4 = 40')
        self.assertTrue(gate.feed('Равенство $120/4 = 40$ стоит в третьей строке. Дальше'))
        self.assertEqual(guard.Gate().feed('Проверь: $120/4 = 40$ не сходится. Дальше')[:1], ['Проверь: $120/4 = 40$ не сходится. '])


class StepsTests(SimpleTestCase):
    """Выкладки ученика: верные пути не ругаем, останавливаемся на первой ошибке."""

    def verdicts(self, lines, *given):
        got = algebra.steps(lines, given)
        return [x['verdict'] for x in got['lines']], got['first_error'], got['lines'][-1].get('must')

    def test_school_notation_from_the_bank(self):
        # Живые записи решений банка (замер 27.12.2026 на 9 362 решениях): сервер называл их ошибкой
        for line in (r'500 \cdot 1{,}05^3 = 578{,}81', r'15/1{,}1 + 15/1{,}21 = 26{,}03', '1{,}25^8 = 5{,}9605',
                     '980 000 / 980 = 1000', r'125\,000 + 61\,000 = 186\,000'):
            self.assertEqual(self.verdicts([line])[0], ['верно'], line)
        self.assertEqual(self.verdicts(['980 000 / 980 = 100'])[0], ['неверно'])
        self.assertEqual(self.verdicts([r'70/3 = 23\frac{1}{3}'])[0], ['не разобрал'])
        self.assertEqual(algebra.show(algebra.exact(algebra.parse(r'\frac{1{,}5}{3}'))), '0,5')
        self.assertNotIn('не сходится', self.verdicts(['p_f = 60', 'π(q_f) = p_f*q_f - q_f^2/2', 'q_f = p_f'])[0])

    def test_wrong_means_wrong_on_its_own(self):
        # Второй прогон на банке: 216 из 338 «неверно» были чистыми строками о другой фирме или другом дне
        self.assertEqual(self.verdicts(['Q = 5', '120 - 4Q = 0'])[0], ['новое', 'не сходится'])
        self.assertEqual(self.verdicts(['Q = 5', '2*3 = 7'])[0], ['новое', 'неверно'])
        self.assertEqual(self.verdicts(['i=2=0,5(8-4)=4'])[0], ['неверно'])
        self.assertEqual(self.verdicts(['108 + 116,64 + 125,97 = 350,61%'])[0], ['не разобрал'])
        self.assertEqual(self.verdicts(['1,667/0,333 ≈ 5'])[0], ['верно'])
        self.assertEqual(self.verdicts(['1,667/0,333 ≈ 6'])[0], ['неверно'])
        self.assertEqual(self.verdicts([r'12\ 937\ 600 - 12  000  000 = 937\ 600'])[0], ['верно'])
        self.assertEqual(self.verdicts(['H = 2', 'HH = 3*1/9'])[1], None, 'HH это имя, а не H·H')
        self.assertEqual(self.verdicts(['E (7,5) = 3'])[0], ['не разобрал'])

    def test_torn_formula_is_not_judged(self):
        for text, rows in (
                ('510 000,00 руб. × 1,15 = 586500,00', []), ('(мин 30 руб/мин) + 20 = 405 + 20 = 425', []),
                ('TR = 5 руб × 3 = 15', []), ('Вариант 3: S + 1044 - 600 = S + 444', ['S + 1044 - 600 = S + 444']),
                ('R = 9х^2 + 16х^2 = 25х^2, а P = 5', ['R = 9x^2 + 16x^2 = 25x^2', 'P = 5']),
                ('-2Q = -10', ['-2Q = -10']), ('Прибыль: -5 + 10 = 5', ['-5 + 10 = 5']),
                ('Спрос Q = 100 - P, предложение Q = 2P. Цена - 5', ['Q = 100 - P', 'Q = 2P']),
                ('Значит, P = 30 руб. - это цена', ['P = 30'])):
            self.assertEqual(algebra.written(text), rows, text)

    def test_right_monopoly(self):
        got = self.verdicts(['MR = 100 - 2Q', '100 - 2Q = 20', 'Q = 40', 'P = 60'], 'P = 100 - Q', 'MC = 20')
        self.assertEqual(got, (['верно', 'новое', 'верно', 'верно'], None, None))

    def test_second_error_is_named_but_not_a_consequence(self):
        got = algebra.steps(['MR = 100 - Q', '100 - Q = 20', 'Q = 80', '80*20 = 1700'], ['P = 100 - Q', 'MC = 20'])
        self.assertEqual((got['first_error'], got['later']), (1, ['80*20 = 1700']))
        self.assertIn('80*20 = 1700', tools.Toolbox._steps_said(got)['later_errors'])
        got = algebra.steps(['MR = 100 - Q', '100 - Q = 20', 'Q = 80', '500*1500 = 750,000', '90250/15 = 6017', '2=60', '1,08*2+0,14=2,3 1,4',
                             '(Y-Y^*)/Y^* = -0.1'], ['P = 100 - Q', 'MC = 20'])     # следствия первой ошибки, тысячи, округление, неясная запись
        self.assertEqual(got['later'], [])
        self.assertNotIn('later_errors', tools.Toolbox._steps_said(got))

    def test_first_error_stops(self):
        got = self.verdicts(['MR = 100 - 2Q', '100 - 2Q = 20', 'Q = 45', 'P = 55'], 'P = 100 - Q', 'MC = 20')
        self.assertEqual(got, (['верно', 'новое', 'не сходится'], 3, 'Q = 40'))

    def test_wrong_marginal_revenue_and_cost(self):
        self.assertEqual(self.verdicts(['MR = 100 - Q'], 'Q = 100 - P', 'MC = 20')[1], 1)
        self.assertEqual(self.verdicts(['TC = 2Q*Q'], 'MC = 2Q')[1], 1)
        self.assertEqual(self.verdicts(['TC = Q^2 + 5'], 'MC = 2Q')[1], None)

    def test_tax_moves_the_supply_and_this_is_not_an_error(self):
        lines = ['Qd = 50 - P', 'Qs = 2P - 10', 'Qs = 2(P - 6) - 10 = 2P - 22', '50 - P = 2P - 22', 'P = 24', 'Qd = 26', 'T = 6*26 = 156']
        self.assertEqual(self.verdicts(lines), (['новое', 'новое', 'переписано', 'новое', 'верно', 'верно', 'новое'], None, None))

    def test_price_equal_to_cost_is_named(self):
        got = algebra.steps(['MC = 2Q + 20', '100 - Q = 2Q + 20'], ['P = 100 - Q', 'TC = Q^2 + 20Q'])
        self.assertIn('ценополучателя', got['lines'][1]['rule'])
        got = algebra.steps(['MR = 100 - 2Q', '100 - 2Q = 2Q + 20'], ['P = 100 - Q', 'TC = Q^2 + 20Q'])
        self.assertNotIn('rule', got['lines'][1])

    def test_price_that_does_not_clear_the_market(self):
        lines = ['1) Qd = 100 - P: новое', 'Qs = P - 20', 'P = 50', 'Q = 50']
        got = algebra.steps(lines)['lines']
        self.assertEqual(got[0]['line'], 'Qd = 100 - P')
        self.assertIn('спрос 50, а предложение 30', got[2]['rule'])
        self.assertNotIn('rule', algebra.steps(lines[:2] + ['P = 60'])['lines'][2])

    def test_equilibrium(self):
        given = ('Qd = 100 - P', 'Qs = P - 20')
        self.assertEqual(self.verdicts(['Qd = Qs', 'P = 50'], *given), (['новое', 'не сходится'], 2, 'P = 60'))
        self.assertEqual(self.verdicts(['100 - P = P - 20', 'P = 60', 'Qs = 40'], *given)[1], None)

    def test_rounding_and_strange_lines_are_not_errors(self):
        self.assertEqual(self.verdicts(['3Q = 100', 'Q = 33,3', "TR' = 5", 'P = 66,7'], 'P = 100 - Q')[0],
                         ['новое', 'верно', 'не разобрал', 'верно'])
        self.assertEqual(self.verdicts(['3Q = 100', 'Q = 33,9'], 'P = 100 - Q')[1], 2)

    def test_lines_as_people_write_them(self):
        got = algebra.steps(['$90 - 3P = 20 \\Rightarrow P^* = \\frac{70}{3}, Q^* = 20$', 'Q^d = 90 - 3P', 'T = \\frac{3125}{7} \\approx 446.4'])
        self.assertEqual([x['verdict'] for x in got['lines']], ['новое', 'верно', 'новое', 'новое', 'новое'])
        self.assertEqual(self.verdicts(['T = 3125/7 ≈ 450'])[1], 1)
        self.assertEqual(self.verdicts(['Pr(1+2) = 20', 'Pr = 7'])[0], ['не разобрал', 'новое'])

    def test_second_root_is_allowed(self):
        self.assertEqual(self.verdicts(['Q^2 = 16', 'Q = 4', 'P = 96'], 'P = 100 - Q')[1], None)


class ToolTests(_Agent):
    def count(self, **args):
        box = tools.Toolbox(user=self.user, turn=None, text='')
        return box._calculate(args)

    def test_whole_model_in_one_call(self):
        out = self.count(find='max', expression='P*Q - TC', given=['P = 100 - Q', 'TC = 2Q^2 + 10Q + 50'], variable='Q')
        self.assertEqual((out['at'], out['value'], out['there']), ({'Q': '15'}, '625', {'P': '85', 'TC': '650'}))

    def test_empty_search_is_not_repeated_for_ever(self):
        box = tools.Toolbox(user=self.user, turn=None, text='дай задачу про пингвинов')
        for word in ('пингвин', 'императорский', 'антарктида'):
            self.assertEqual(box._search_tasks({'words': [word], 'must': [word]})['found'], [])
        with self.assertRaises(tools.Denied):
            box._search_tasks({'words': ['лёд'], 'must': ['лёд']})

    def test_old_way_still_works(self):
        self.assertEqual(self.count(expression='(120-20)/2')['value'], '50')
        self.assertEqual(self.count(expression='100-2Q=20')['solutions'], [{'Q': '40'}])
        self.assertEqual(self.count(expression='120/4 = 40', find='same')['equal'], False)

    def test_value_under_system(self):
        out = self.count(expression='P*Q', given=['Q = 100 - P', 'Q = P - 20'])
        self.assertEqual(out['solutions'][0]['Ans'], '2400')

    def test_steps_tool(self):
        out = self.count(lines=['100 - P = P - 20', 'P = 50'], given=['Qd = 100 - P', 'Qs = P - 20'])
        self.assertEqual(out['first_error'], 2)
        self.assertEqual(out['lines'][1], '2) P = 50: не сходится. Из прежних строк: P = 60')

    def test_names_instead_of_expression(self):
        out = self.count(find='solve', expression='Q, P', given=['Q = 100 - P', 'Q = P - 20'])
        self.assertEqual(out['solutions'], [{'P': '60', 'Q': '40'}])

    def test_wrong_sum_is_not_shown(self):
        events = self.ask('посчитай выручку', ['Цена 30. Выручка: $30 \\cdot 40 = 1300$. Это всё.'],
                          ['Выручка: $30 \\cdot 40 = 1200$.'])
        out = self.done(events)
        self.assertNotIn('1300', out['reply'])
        self.assertIn('1200', out['reply'])
        self.assertIn('1200', self.rounds[1][0][-1]['content'])
        self.assertEqual(self.rounds[1][0][-1]['content'].split('(')[0], prompts.AGENT_RETRY['math'].split('(')[0])
        cut, _ = ChatTurn.objects.get().envelope['timing']
        self.assertEqual(cut['cut'], 'math')

    def test_second_wrong_sum_does_not_cut_the_answer(self):
        out = self.done(self.ask('посчитай', ['Вот $2 + 2 = 5$. Конец.'], ['Вот $2 + 2 = 6$. Конец.']))
        self.assertIn('Конец.', out['reply'])

    def test_counted_result_is_closed_in_a_hint(self):
        model = call('calculate', find='max', expression='P*Q-20Q', given=['P = 120 - Q'], variable='Q')
        out = self.done(self.ask('Дай намёк, не ответ: монополист, P = 120 - Q, MC = 20', [model],
                                 ['Сравни MR и MC. Тогда выпуск 50. Дальше сам.'], ['Приравняй MR к 20.']))
        self.assertNotIn('50', out['reply'])
        self.assertIn('Приравняй MR к 20', out['reply'])
        out = self.done(self.ask('Реши: монополист, P = 120 - Q, MC = 20', [model], ['Выпуск 50.']))
        self.assertIn('50', out['reply'])

    def test_check_without_the_solution_keeps_the_answer(self):
        model = call('calculate', find='solve', expression='100 - P = P - 20', unknowns=['P'])
        out = self.done(self.ask('Спрос Qd = 100 - P, предложение Qs = P - 20. Я получил P = 50. Проверь мой ход, '
                                 'решение целиком не показывай.', [model], ['Верная цена 60, а не 50.'],
                                 ['При цене 50 предложение равно 30, а спрос 50.']))
        self.assertNotIn('60', out['reply'])
        self.assertIn('30', out['reply'])

    def test_written_steps_are_checked_before_the_model(self):
        self.ask('Проверь:\nСпрос Qd = 50 - P, предложение Qs = 2P - 10.\n50 - P = 2P - 10\n3P = 60\nP = 30', ['Последняя строка.'])
        got = self.state()['student_steps']
        self.assertEqual(got['first_error'], 5)
        self.assertEqual(got['lines'][0], '1) Qd = 50 - P: новое')
        self.assertIn('P = 20', got['lines'][4])
        self.assertIn('его же словами', got['cite'])          # номера ставит сервер, на экране их нет
        self.ask('проверь: фирма 1: Q = 10, P = 5. фирма 2: Q = 20, P = 4', ['Верно.'])
        self.assertNotIn('student_steps', self.state())
        self.ask('проверь: 2 + 2 = 4', ['Верно.'])
        self.assertNotIn('student_steps', self.state())

    def test_students_sums_are_checked_before_the_model(self):
        self.ask('проверь: Q = 40, 120/4 = 40, TC(0) = 36', ['Смотри вторую запись.'])
        self.assertEqual(self.state()['server_checked'], ['сервер проверил: неверно: 120/4 = 30, а не 40'])
        self.ask('что такое MR?', ['Предельная выручка.'])
        self.assertNotIn('server_checked', self.state())
        self.ask('Спрос Q = 60 - 2P, MC = 10. Мой ход: MR = 60 - 4Q. Проверь.', ['MR берут от P(Q).'])
        self.assertEqual(self.state()['server_checked'],
                         ['сервер проверил: формула «MR = 60 - 4Q» спорит с определением: MR = -Q + 30'])
        for text in ('P = 100 - Q, MR = 100 - 2Q, TC = Q^2, MC = 2Q', 'P = 100 - Q, введён налог 5, MR = 95 - 2Q', 'MC1 = 2Q, MC2 = 3Q'):
            self.assertEqual(tools.Toolbox.formulas_ahead(text), [], text)

    def test_hint_is_one_step_not_the_plan(self):
        # Бесплатный прогон 27.12.2026: на «дай намёк» приходил план по всем пунктам
        self.problem = make_problem('Монополист продаёт в двух городах, спрос Q = 36 - P и Q = 12 - 0,5P.', answer='18')
        card = {'context_token': context.issue(self.user, self.problem)['context_token']}
        first = 'Начни с одного города: какие предельные издержки у монополиста с учётом доставки?'
        for rest in ('\n2. Приравняй MR и MC.\n3. Найди тариф.', '\n\n**Часть б)** Теперь тариф общий.', '\n\nВторая задача:\nТариф общий.',
                     '\n' + 'Потом сравни цены. ' * 40):
            out = self.done(self.ask('дай намёк', ['1. ' + first + rest], **card))
            self.assertTrue(out['reply'].startswith('1. ' + first), out['reply'])
            self.assertTrue(out['reply'].endswith(agent.HINT_END))
            self.assertNotIn('Приравняй', out['reply'])
            self.assertNotIn('общий', out['reply'])
            self.assertLess(len(out['reply']), 700)
        out = self.done(self.ask('дай намёк', [first], **card))
        self.assertEqual(out['reply'], first)
        # Условие в самом вопросе, карточки нет: тоже один шаг
        out = self.done(self.ask('P = 100 - Q, MC = 20, монополия. С чего начать?', [first + '\n\nЗатем приравняй MR к MC.']))
        self.assertNotIn('приравняй', out['reply'])
        plan = '1. ' + first + '\n2. Приравняй MR и MC.'
        self.assertNotIn('Приравняй', self.done(self.ask('не понял, дай ещё намёк', [plan]))['reply'])
        for text in ('объясни, как это решать', 'реши полностью'):
            self.assertIn('Приравняй', self.done(self.ask(text, [plan], **card))['reply'])

    def test_who_asks_for_a_hint(self):
        for text in ('ещё намёк', 'подскажи первый шаг', 'с чего начать? решение не показывай'):
            self.assertTrue(tools.hint_asked(text), text)
        for text in ('реши полностью', 'проверь мой ход, решение не показывай', 'что такое MR?', 'дальше',
                     'подскажи, чему равна прибыль при Q = 5'):
            self.assertFalse(tools.hint_asked(text), text)

    def test_fraction_kept(self):
        self.assertEqual(algebra.value_of(algebra.exact(algebra.parse('1/3 + 1/6'))), Fraction(1, 2))


class AskedTests(_Agent):
    """Что ученик попросил: весь разбор, намёк или ход без ответа."""

    def test_condition_is_read_before_the_solution(self):
        task = 'монополист, P = 120 - Q, MC = 20'
        self.ask('Реши полностью: ' + task, ['Выпуск 50.'])
        self.assertIn('пример с числами', self.state()['read_condition'])
        self.ask('Дай намёк, не ответ: ' + task, ['Приравняй MR к 20.'])
        self.assertNotIn('read_condition', self.state())

    def test_solve_but_keep_the_answer(self):
        for text in ('Реши, но ответ не называй', 'реши задачу, ответ не говори', 'реши, только ответ не раскрывай', 'реши, но не называй ответ'):
            self.assertFalse(tools.full_asked(text), text)
            self.assertTrue(tools.hint_asked(text), text)
        self.assertTrue(tools.full_asked('реши полностью и назови ответ'))

    def test_method_without_final_numbers(self):
        task = 'P = 100 - Q, MC = 20'
        for text in ('как решать такую задачу?', 'Как решить: ' + task, 'Подскажи, как найти выпуск: ' + task, 'подскажи: ' + task):
            self.assertTrue(tools.method_asked(text), text)
        self.assertTrue(tools.method_asked('подскажи с задачей', task=True))
        for text in ('подскажи, чему равна прибыль при Q = 5', 'подскажи, когда регион', 'как решать задачи на Курно', 'реши полностью: ' + task,
                     'подскажи, где ошибка: ' + task, 'что такое MR?'):
            self.assertFalse(tools.method_asked(text), text)
        out = self.done(self.ask('Как решить: ' + task, [call('calculate', find='solve', given=['100 - 2Q = 20'])],
                                 ['Приравняй MR к MC. Тогда Q = 40.'], ['Приравняй MR к MC и найди выпуск.']))
        self.assertIn('MR к MC', out['reply'])
        self.assertNotIn('40', out['reply'])
        self.assertIn('ход', self.state()['wants_method'])


class EntryTests(_Agent):
    """Запись, в которой модель зовёт счёт: ясный смысл считаем сразу, отказ стоит лишнего круга."""

    def count(self, **a):
        return tools.Toolbox(user=self.user, turn=None, text='')._calculate(a)

    def test_gini_counts_the_shares_itself(self):
        self.assertEqual(self.count(find='gini', expression='40 : 10; 40 : 40; 20 : 50')['gini'], '0,42')
        got = self.count(find='gini', expression='0,4 : 0,1; 0,4 : 0,4')           # третья группа ушла: доли от оставшихся
        self.assertEqual((got['gini'], got['lorenz']), ('0,3', ['(0; 0)', '(0,5; 0,2)', '(1; 1)']))
        self.assertEqual(self.count(find='gini', expression='1 : 3; 1 : 1')['gini'], '0,25', 'порядок групп не важен')
        for bad in ('40 : 10', '40, 10; 40, 40', '0 : 10; 1 : 1'):
            with self.assertRaises(tools.Denied):
                self.count(find='gini', expression=bad)

    def test_what_the_model_really_wrote(self):
        self.assertEqual(self.count(find='value', given=['Q2 = 30 - P'], expression='Q2 when P=25')['value'], '5')
        self.assertEqual(self.count(find='value', given=['Q = 10 - P - t'], expression='Q при P = 3 и t = 2')['value'], '5')
        got = self.count(find='value', expression='π1, π2', given=['q1 = 40', 'q2 = 20', 'P = 100 - q1 - q2', 'π1 = P*q1 - 20*q1',
                                                                   'π2 = P*q2 - 20*q2'])
        self.assertEqual(got['values'], {'pi1': '800', 'pi2': '400'})
        got = self.count(find='solve', given=['w = 10 + L', 'MRP = 70 - L', "MRC = w + w'*L = 10 + 2L"], expression='MRC = MRP')
        self.assertEqual(got['solutions'], [{'L': '20', 'MRC': '50', 'MRP': '50', 'w': '30'}])
        got = self.count(find='solve', given=['EBT = 100 - x', 'EBT = 40'])
        self.assertEqual(got['solutions'], [{'EBT': '40', 'x': '60'}], 'незнакомое слово слева это имя, а не E·B·T')
        self.assertEqual(self.count(find='solve', given=['λ = 2x', 'x + λy = 10', 'y = 3'])['solutions'][0]['λ'], '20/7')
        self.assertEqual(self.count(find='value', given=['Q* = 30'], expression='Q*/2')['value'], '15')
        self.assertEqual(self.count(find='solve', given=['Q* = 30', 'P* = 100 - Q*'], expression='TR = P* * Q*')['solutions'][0]['TR'], '2100')
        self.assertEqual(self.count(find='value', given=['Q = 3'], expression='Q**2')['value'], '9')

    def test_quantity_next_to_a_system(self):
        got = self.count(find='solve', given=['U + 10 = 0.4*(E + 10)', 'U + 20 = 0.5*(E + 20)'], unknowns=['E', 'U'], expression='U/E')
        self.assertEqual(got['solutions'], [{'Ans': '0,25', 'E': '40', 'U': '10'}])
        self.assertEqual(self.count(find='solve', expression='100 - 2Q')['solutions'], [{'Q': '50'}])
        self.assertEqual(self.count(find='solve', given=['P = 5'], expression='2P; P/2')['solutions'], [{'2P': '10', 'P/2': '2,5', 'P': '5'}])
        self.assertEqual(self.count(find='solve', given=['x + y = a', 'x - y = 0'], unknowns=['x', 'y'], expression='x*y')['solutions'][0]['Ans'], '0,25*a^2')

    def test_maximum_with_the_goal_in_given(self):
        got = self.count(find='max', variable='L', given=['Q = 10*sqrt(L)', 'TR = 4*Q', 'TC = 5L', 'profit = TR - TC'], to='100')
        self.assertEqual((got['at'], got['value']), ({'L': '16'}, '80'))
        got = self.count(find='max', given=['P = 100 - Q', 'MR = 100 - 2Q', 'MC = 2', 'MR = MC'], expression='P*Q - 2Q', to='100')
        self.assertEqual((got['at'], got['there']['P']), ({'Q': '49'}, '51'))
        got = self.count(find='max', variable='x', given=['2x + 5y = 120'], expression='x*y', to='60')
        self.assertEqual((got['at'], got['there']), ({'x': '30'}, {'y': '12'}))
        for bad in (dict(given=['P = 100 - Q', 'TC = 2Q']), dict(given=['x + y + z = 5'], expression='x*y', variable='x')):
            with self.assertRaises(tools.Denied):
                self.count(find='max', to='10', **bad)

    def test_maximum_under_limits(self):
        got = self.count(find='max', given=['P = 40 - Q', 'MC = 5', 'Q <= 12'], expression='P*Q - MC*Q')
        self.assertEqual((got['at'], got['value'], got['there']['P']), ({'Q': '12'}, '276', '28'))
        got = self.count(find='solve', given=['x^2 - 5x + 6 = 0', 'x > 2'])
        self.assertEqual(got['solutions'], [{'x': '3'}])
        self.assertIn('неравенства', self.count(find='solve', given=['x = 1', 'x >= 2'])['meaning'])

    def test_whole_sets_are_searched_by_the_server(self):
        got = self.count(find='max', variable='x, y', whole=True, given=['x + y = 13'], to='13', expression='x^2*(13-x) + y^2*(13-y)')
        self.assertEqual((got['best'], got['value']), ([{'x': '6', 'y': '7'}, {'x': '7', 'y': '6'}], '546'))
        got = self.count(find='max', variable='a, b, d', whole=True, expression='a + b + d',
                         given=['a*(25 + 5a) + b*(10 + 7b) + d*(35 + 4d) <= 200'])
        self.assertEqual(got['value'], '5', 'край перебора взят из ограничения')
        got = self.count(find='max', variable='x, y', whole=True, given=['2x + 3y <= 12', 'x >= 1'], expression='x*y')
        self.assertEqual(got['best'], [{'x': '3', 'y': '2'}])
        self.assertEqual(self.count(find='min', variable='n', whole=True, given=['n^2 >= 50'], expression='3n + 2', to='30')['best'], [{'n': '8'}])
        for bound, best in (('Q < 25', '24'), ('Q <= 25', '25'), ('Q < 24.5', '24')):
            got = self.count(find='max', variable='Q', whole=True, given=['P = 100 - Q', bound], expression='P*Q')
            self.assertEqual(got['at'], {'Q': best}, bound)
        self.assertEqual(self.count(find='min', variable='Q', whole=True, given=['Q > 3'], to='9', expression='2Q')['at'], {'Q': '4'})
        self.assertEqual(self.count(find='max', variable='x, y', whole=True, given=['x + y < 6', 'y > 1'], expression='x')['best'], [{'x': '3', 'y': '2'}])
        self.assertEqual(self.count(find='max', variable='x', whole=True, given=['x >= 6', 'x^2 <= 25'], to='9', expression='x')['best'], [])
        began = time.monotonic()
        for bad in (dict(expression='x + y + z', variable='x, y, z', to='100'), dict(expression='x*y', variable='x, y', given=['x + y >= 5']),
                    dict(expression='a*x*y', variable='x, y', to='5')):
            with self.assertRaises(tools.Denied):
                self.count(find='max', whole=True, **bad)
        with self.assertRaises(tools.Denied):
            self.count(find='max', variable='x, y', given=['x + y <= 5'], expression='x*y')
        self.assertLess(time.monotonic() - began, 2)

    def test_number_of_plants_and_output(self):
        # Настоящая задача отборочного этапа: бесплатная модель думала над ней дольше 280 секунд и не ответила
        got = self.count(find='max', variable='n, Q', given=['P = sqrt(13824/Q)', 'TC = 36*n + Q^2/n'], expression='P*Q - TC', to='200')
        self.assertEqual(got['best'], [{'n': '4', 'Q': '24', 'value': '288'}])
        with self.assertRaises(tools.Denied):
            self.count(find='max', variable='n, Q', expression='100*Q - Q^2/n')

    def test_equation_with_a_root(self):
        got = self.count(find='solve', given=['Q = 10*sqrt(L)', 'profit = 4*Q - 5*L', 'd(profit)/dL = 0'])
        self.assertEqual((got['solutions'][0]['L'], got['solutions'][0]['profit']), ('16', '80'))
        self.assertEqual(self.count(find='solve', given=['20/sqrt(L) = 5'], expression='5*L')['solutions'][0]['5*L'], '80')
        with self.assertRaises(tools.Denied):
            self.count(find='solve', given=['sqrt(x) + sqrt(y) = 5'])

    def test_negative_volume_is_named(self):
        got = self.count(find='value', given=['P = 25', 'Q1 = 40 - 2P', 'Q2 = 30 - P'], expression='Q1 + Q2')
        self.assertIn('Q1', got['careful'])
        self.assertNotIn('careful', self.count(find='value', given=['P = 10', 'Q1 = 40 - 2P'], expression='Q1'))
        self.assertEqual(entry.pieces('min(3; 4); 2,5*Q, P'), ['min(3; 4)', '2,5*Q', 'P'])


class DefinitionTests(_Agent):
    """Формулы ответа сверяются с определениями, справочник приходит до первого круга."""

    def test_wrong_cost_formula_is_not_shown(self):
        out = self.done(self.ask('P = 100 - Q, MC = 2Q, фирма одна. Чему равны издержки?',
                                 ['Предельные издержки растут. Издержки: $TC = 2Q \\cdot Q$. Дальше прибыль.'], ['Издержки: $TC = Q^2$.']))
        self.assertNotIn('2Q \\cdot Q', out['reply'])
        self.assertIn('площадь под MC', self.rounds[1][0][-1]['content'])

    def test_long_count_is_dropped_not_waited(self):
        began = time.monotonic()
        with algebra.budget(0.0):
            time.sleep(0.01)
            with self.assertRaises(calc.CalcError):
                algebra.exact(algebra.parse('(P + 1)*(Q + 2)'))
        self.assertLess(time.monotonic() - began, 1)
        self.assertTrue(algebra.exact(algebra.parse('(P + 1)*(Q + 2)')))

    def test_misfit_is_careful(self):
        rows = ['P = 100 - Q', 'TC = Q^2 + 10']
        self.assertEqual(algebra.misfit('$MR = 100 - Q$', rows)[1], 'MR = -2*Q + 100')
        for text in ('$MR = 100 - 2Q$', '$MC = 2Q$', '$AC = Q + 10/Q$', '$MR = MC$', '$MR = 20$', '$TR = P \\cdot Q$', 'MR = a - 2bQ'):
            self.assertIsNone(algebra.misfit(text, rows), text)
        # Формула ученика: повторить, чтобы объяснить ошибку, можно, согласиться с ней нельзя
        rows = algebra.written('P = 100 - Q, MC = 2Q. Я взял TC = 2Q·Q. Верно?')
        for text in ('Твоя формула TC = 2Q·Q неверна', 'Если TC = 2Q^2, то MC = 4Q', 'TC = Q^2', 'У тебя TC = 2Q^2.'):
            self.assertIsNone(algebra.misfit(text, rows), text)
        for text in ('Да, TC = 2Q^2', 'Верно, TC = 2Q·Q.', 'TC = 3Q^2'):
            self.assertIsNotNone(algebra.misfit(text, rows), text)
        gate = guard.Gate()
        gate.learn('P = 100 - Q, MC = 2Q, введён налог 6')
        self.assertEqual(gate.rows, [])

    def test_reference_comes_before_the_first_round(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'formulas.jsonl').write_text(json.dumps({
                'id': 'F1', 'title': 'Общие издержки из предельных', 'signals': r'\bTC\b|общ\w* издерж', 'formula': 'TC = ∫MC dQ + FC',
                'mistake': 'MC·Q', 'source': 'учебник'}, ensure_ascii=False) + '\n', encoding='utf-8')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder):
                self.ask('как найти TC, если MC = 2Q?', ['Через площадь.'])
                self.assertEqual(self.state()['reference']['found'][0]['formula'], 'TC = ∫MC dQ + FC')
                for text in ('привет, что ты умеешь?', 'подбери задачи на TC'):
                    self.ask(text, ['Хорошо.'])
                    self.assertNotIn('reference', self.state())

    def test_formula_is_chosen_by_its_own_words(self):
        rows = [{'id': 'F1', 'title': 'Сложные проценты', 'signals': 'вклад', 'formula': 'S'},
                {'id': 'F2', 'title': 'Склад фирмы, склад товара, хранение на складе', 'signals': 'амортизац', 'formula': 'A'},
                {'id': 'F3', 'title': 'Монополия', 'signals': r'монопол\w*', 'formula': 'MR = MC'}]
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'formulas.jsonl').write_text(
                ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder):
                # Карточка без своего признака не вытесняет ту, чей признак прозвучал; «склад» это не «вклад»
                got = library.formulas('Фирма хранит товар на складе. Склад принадлежит монополисту. Фирма, склад, хранение.')
        self.assertEqual([f['title'] for f in got], ['Монополия'])

    def test_olympiad_question_gets_cards_before_the_first_round(self):
        rows = [{'id': 'L1', 'title': 'Регион по экономике: 26 января', 'claim': 'Дата в приказе.', 'url': 'https://vos.olimpiada.ru/2027/region',
                 'tags': 'когда регион какого числа экономика', 'season': '2026/27', 'mode': 'refresh_before_claim'},
                {'id': 'L2', 'title': 'Олмат. Качественные задачи', 'claim': 'Сборник.', 'tags': 'качественные задачи', 'mode': 'link'}]
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'lore.jsonl').write_text(
                ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder):
                self.ask('какого числа регион по экономике?', ['26 января.'])
                found = self.state()['olympiad_reference']['found']
                self.assertEqual([f['title'] for f in found], ['Регион по экономике: 26 января'])
                self.assertEqual(found[0]['trust'], 'открой страницу, прежде чем утверждать')
                self.ask('когда региональный этап по экономике?', ['26 января.'])
                self.assertNotIn('обычной экономике', self.state()['olympiad_reference']['use'])
                self.ask('почему регион экономику не поднимает?', ['Мало инвестиций.'])
                self.assertIn('обычной экономике', self.state()['olympiad_reference']['use'], 'модель сама решает, о чём вопрос')
                Path(folder, 'glossary.tsv').write_text('aliases\tmeaning\tresponse\nкачи,кач\tкачественная задача\t\n', encoding='utf-8')
                self.assertIn('мнение', library._lore_trust({'title': 'Мнение: с чего начать', 'mode': 'refresh_before_claim'}))
                self.ask('что такое качи?', ['Качественные задачи.'])
                self.assertEqual(self.state()['olympiad_reference']['found'][0]['meaning'], 'качественная задача')
                for text in ('в регионе цена 10, какой спрос по экономике?', 'подбери задачи с региона по экономике'):
                    self.ask(text, ['Хорошо.'])
                    self.assertNotIn('olympiad_reference', self.state(), text)

    def test_question_about_olympiad_takes_no_economics_card(self):
        card = {'id': 'M1', 'title': 'Региональный бюджет', 'signals': r'регион\w*|балл\w*', 'method': 'Сложи.'}
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'methods.jsonl').write_text(json.dumps(card, ensure_ascii=False) + '\n', encoding='utf-8')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder):
                for text, given in (('как готовиться к региональному этапу?', False), ('за что снимут баллы на регионе?', False),
                                    ('доходы регионального бюджета, налог и субсидия', True),
                                    ('в региональном бюджете T = 5, G = 7, найди дефицит', True)):
                    self.ask(text, ['Хорошо.'])
                    self.assertEqual('reference' in self.state(), given, text)
                self.assertEqual(checks.assistant_knowledge(None), [])
                with override_settings(ASSISTANT_RETRIEVAL=False):
                    self.assertEqual([w.id for w in checks.assistant_knowledge(None)], ['catalog.W001'])

    def test_search_by_model_on_olympiad_question_brings_no_methods(self):
        """Вопрос только об олимпиаде, а модель ищет «по предмету»: приёмы по случайному слову не приходят."""
        card = {'id': 'M1', 'title': 'Региональный бюджет и этапы расчёта', 'method': 'Сложи доходы региона по этапам.'}
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'methods.jsonl').write_text(json.dumps(card, ensure_ascii=False) + '\n', encoding='utf-8')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder):
                def found(text):
                    box = tools.Toolbox(user=self.user, turn=None, text=text)
                    return box._search_knowledge({'query': 'региональный этап бюджет'})['found']
                self.assertEqual(found('как готовиться к региональному этапу?'), [])
                self.assertEqual([f['title'] for f in found('доходы регионального бюджета по этапам, налог')],
                                 ['Региональный бюджет и этапы расчёта'])

    def test_economics_is_not_taken_for_olympiad(self):
        def kinds(text):
            box = tools.Toolbox(user=self.user, turn=None, text=text)
            return box._about_olympiad(), box._only_olympiad()
        for text in ('почему при высокой ставке падают налоговые поступления', 'от чего зависят поступления в бюджет при акцизе',
                     'фирма готова к снижению цены, что станет с прибылью', 'налог ввели только на регион, куда уйдут фирмы',
                     'у компании второй тур торгов, как ей ставить цену', 'как понять эластичность, у меня скоро олимпиада',
                     'муниципалитет выпустил муниципальные облигации', 'прямая проходит через точку A',
                     'льготная ставка налога для малых фирм', 'спрос на туры в регионе вырос', 'как работает муниципальный бюджет'):
            self.assertEqual(kinds(text), (False, False), text)
        for text in ('как готовиться к региональному этапу?', 'сколько баллов нужно на муниципальный этап', 'есть смысл идти на апелляцию?',
                     'когда муницип?'):
            self.assertEqual(kinds(text), (True, True), text)
        # Слово из обеих жизней: справочник даём, но и приёмы не отнимаем
        for text in ('что даёт диплом призёра при поступлении', 'как поступить на бюджет с дипломом', 'я в 9 классе, с чего начать',
                     'неделя до региона, что делать', 'что взять на второй тур', 'какие льготы у призёров'):
            self.assertEqual(kinds(text), (True, False), text)
        for text, given in (('почему регионы не печатают деньги', True), ('дадут ли диплом за это', True),
                            ('в регионе цена 10, какой спрос', False), ('объясни эффект дохода', False)):
            box = tools.Toolbox(user=self.user, turn=None, text=text)
            self.assertEqual(box._about_olympiad() or box._maybe_olympiad(), given, text)
        # И олимпиада, и экономика: приходят и справочник, и приёмы
        for text in ('снимут баллы, если не проверил максимум прибыли?', 'на всеросе можно решать монополию без производной?'):
            self.assertEqual(kinds(text), (True, False), text)

    def test_method_card_comes_by_its_own_sign(self):
        rows = [{'id': 'M1', 'title': 'Курно: реакции', 'signals': r'курно', 'method': 'Найди реакции.',
                 'asks': ['две фирмы одновременно решают сколько делать']},
                {'id': 'M2', 'title': 'Склейка спроса', 'signals': 'склейк|одновременно', 'method': 'Сложи объёмы.'}]
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'methods.jsonl').write_text(
                ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder):
                self.ask('объясни модель Курно', ['Две фирмы.'])
                found = self.state()['reference']['found']
                self.assertEqual([f['title'] for f in found], ['Курно: реакции'])
                self.assertNotIn('asks', found[0])
                self.ask('если две фирмы одновременно решают, сколько им делать?', ['Это Курно.'])
                self.assertEqual([f['title'] for f in self.state()['reference']['found']], ['Курно: реакции'],
                                 'бытовая фраза точнее одиночного слова-признака')
                self.assertIn('Возможно', self.state()['reference']['use'])
                for text in ('подбери задачи на Курно', 'сколько длится регион', 'хочу заниматься каждый день'):
                    self.ask(text, ['Хорошо.'])
                    self.assertNotIn('reference', self.state(), text)
                # Бытовые слова ученика находят карточку, когда поиск зовёт модель
                self.assertEqual(library.search('две фирмы одновременно')[0]['title'], 'Курно: реакции')
                self.assertEqual(library.search('сколько длится тур'), [], 'одно случайное слово это не находка')
