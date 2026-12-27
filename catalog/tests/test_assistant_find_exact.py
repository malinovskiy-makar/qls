"""Подбор задач: запреты и точные условия до среза выборки (ревью siteqa 20.12.2026, S1–S7).

Данные вымышленные. Допуск и видимость не ослабляются: выдача по-прежнему только из
base_queryset('catalog'), скрытая задача с нужным признаком не всплывает.
"""
from django.test import SimpleTestCase, TestCase

from catalog.assistant import finder, knowledge
from problems.models import Problem
from problems.tests.factories import make_problem


class NegationParseTests(SimpleTestCase):
    CASES = (
        ('Подбери одну задачу на спрос без налогов', [], ['налог']),
        ('Дай одну задачу на спрос, но не с налогом', [], ['налог']),
        ('Найди одну задачу на спрос строго без квоты', [], ['квот']),
        ('Покажи одну задачу на налог вместо квоты', [], ['квот']),
        ('Дай одну задачу на спрос с налогом', ['налог'], []),
        ('Дай задачу на спрос не только с налогом', [], []),
        ('Дай задачу на монополию без решения', [], []),
    )

    def test_must_and_avoid(self):
        for text, must, avoid in self.CASES:
            req = finder.parse(text)
            self.assertEqual((req['must'], req['avoid']), (must, avoid), text)

    def test_negated_word_is_not_a_topic(self):
        self.assertNotIn(10, finder.parse('Подбери одну задачу на спрос без налогов')['topics'])
        self.assertIn(3, finder.parse('Подбери одну задачу на спрос без налогов')['topics'])
        self.assertNotIn('решени', finder.parse('Дай задачу на монополию без решения')['terms'])

    def test_bezrabotica_is_not_negation(self):
        self.assertEqual(finder.parse('Подбери задачу на безработицу')['topics'], [19])


def _pks(text, **kw):
    found, _, notes = finder.pick(text, **kw)
    return [p.pk for p in found], notes


class ExactPickTests(TestCase):
    def test_without_tax_skips_the_tax_problem(self):
        tax = make_problem('Рыночный спрос при налоге на продажу.')
        plain = make_problem('Рыночный спрос при росте доходов.')
        self.assertEqual(_pks('Подбери одну задачу на спрос без налогов')[0], [plain.pk])
        self.assertEqual(_pks('Дай одну задачу на спрос, но не с налогом')[0], [plain.pk])
        self.assertEqual(_pks('Дай одну задачу на спрос с налогом')[0], [tax.pk])

    def test_instead_of_quota(self):
        make_problem('Точка кривой. Налог. Равновесие. Квота.')
        excise = make_problem('Введён поштучный акциз и налог. Как изменился излишек?')
        self.assertEqual(_pks('Покажи одну задачу на налог вместо квоты')[0], [excise.pk])

    def test_only_forbidden_variant_gives_honest_empty(self):
        make_problem('Потребительский спрос с квотой продаж.')
        pks, notes = _pks('Найди одну задачу на спрос строго без квоты')
        self.assertEqual(pks, [])
        self.assertTrue(notes and 'не нашлось' in notes[0] and 'ослабить' in notes[0], notes)
        reply = knowledge.find('Найди одну задачу на спрос строго без квоты')['reply']
        self.assertIn('ослабить', reply)
        self.assertNotIn('Подобрал', reply)

    def test_must_is_applied_before_the_400_slice(self):
        Problem.objects.bulk_create([Problem(statement='Рыночный спрос при росте доходов %d.' % i,
                                             status=Problem.Status.PUBLISHED)
                                     for i in range(401)])
        tax = make_problem('Спрос при налоге на продажу.')
        pks, notes = _pks('Дай одну задачу на спрос с налогом')
        self.assertEqual(pks, [tax.pk], notes)
        self.assertEqual(notes, [])

    def test_best_matches_survive_the_400_slice(self):
        # Проверка dev 20.12.2026: 400 задач темы с одним словом «спрос» по номеру
        # вытесняли задачу про суммарный спрос групп с большим номером.
        Problem.objects.bulk_create([Problem(statement='Спрос на товар %d при росте цены.' % i,
                                             status=Problem.Status.PUBLISHED)
                                     for i in range(401)])
        target = make_problem('Суммарный спрос двух групп покупателей: сложите кривые.')
        pks, notes = _pks('Подбери одну задачу на сложение спроса')
        self.assertEqual(pks, [target.pk], notes)

    def test_ladder_keeps_only_close_matches(self):
        # Проверка dev 20.12.2026: «по возрастающей» раскладывала по сложности и
        # слабые совпадения темы («провалы рынка», «реклама монополиста»).
        on = [make_problem('Суммарный спрос двух групп покупателей, вариант %d.' % i,
                           difficulty=i) for i in (1, 2, 3)]
        make_problem('Провалы рынка: спрос на страховку.', difficulty=5)
        make_problem('Монополист и спрос на рекламу.', difficulty=4)
        pks, notes = _pks('Подбери три задачи на сложение спроса с возрастающей сложностью')
        self.assertEqual(pks, [p.pk for p in on], notes)

    def test_ladder_without_known_difficulty_promises_no_order(self):
        make_problem('Суммарный спрос двух групп покупателей.', difficulty=5)
        make_problem('Суммарный спрос трёх групп покупателей.')
        found, req, notes = finder.pick('Подбери две задачи на сложение спроса с возрастающей сложностью')
        self.assertEqual(len(found), 2)
        self.assertNotIn('от простой к сложной', finder.describe(req))
        self.assertTrue(any('не оценена' in n for n in notes), notes)

    def test_long_title_is_cut_on_a_word(self):
        p = make_problem('Условие.')
        Problem.objects.filter(pk=p.pk).update(
            title='Пусть спрос на готовые домашние задания предъявляют две группы школьников: младш')
        p.refresh_from_db()
        self.assertTrue(finder.label(p).endswith('группы…'), finder.label(p))
        self.assertNotIn('младш', finder.label(p))

    def test_author_in_title_is_not_a_title(self):
        p = make_problem('Две группы покупателей: Q1 = 24 - P, Q2 = 20 - 2P.')
        Problem.objects.filter(pk=p.pk).update(title='(Рэм Бахарев)')
        p.refresh_from_db()
        self.assertTrue(finder.label(p).startswith('Две группы покупателей'))

    def test_hidden_match_stays_hidden(self):
        make_problem('Спрос при налоге на продажу.', status=Problem.Status.HIDDEN)
        make_problem('Рыночный спрос при росте доходов.')
        pks, notes = _pks('Дай одну задачу на спрос с налогом')
        self.assertEqual(pks, [])
        self.assertTrue(notes and 'ослабить' in notes[0])


class AboutTheTopicTests(TestCase):
    """Живой замер 26.12.2026: «на монополию» пришли «Братья-олигополисты», «без налогов» — загадка о физиках."""

    def pick(self, count, **req):
        base = {'count': count, 'topics': [], 'terms': [], 'must': [], 'avoid': [], 'order': 'ladder', 'grade': '',
                'stage': '', 'olympiad': '', 'similar': False, 'level': None, 'broad': True}
        return [p.pk for p in finder.select(dict(base, **req), count=count)[0]]

    def topic(self, number):
        from problems.models import Topic
        return Topic.objects.get_or_create(name=finder.V2_TOPIC_NAMES[number], defaults={'slug': 'v2-%d' % number})[0]

    def test_main_topic_goes_before_a_side_mark(self):
        side = make_problem('Два брата делят рынок.', title='Братья-олигополисты', difficulty=1)
        main = [make_problem('Фирма является монополистом.', difficulty=n) for n in (2, 3)]
        for p in [side] + main:
            p.topics.add(self.topic(8))
        self.assertEqual(self.pick(2, topics=[8]), [p.pk for p in main])
        self.assertIn(side.pk, self.pick(3, topics=[8]))      # других нет: лучше близкая, чем пусто

    def test_puzzle_is_not_offered_without_a_topic(self):
        puzzle, econ = make_problem('Физики, лирики и фирики.'), make_problem('Фирма выбирает выпуск.')
        puzzle.topics.add(self.topic(28))
        econ.topics.add(self.topic(6))
        self.assertEqual(self.pick(2, avoid=['налог']), [econ.pk])
        self.assertEqual(self.pick(1, topics=[28]), [puzzle.pk])
