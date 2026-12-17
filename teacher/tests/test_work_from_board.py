"""Сборка работы с доски: `/teacher/work/start/?ids=…` кладёт задачи в корзину.

Номера приходят из адреса, поэтому сторожим: только видимое каталогу, только
целые, порядок как на доске, и страница ведёт сразу к составу.
"""
import json

from django.test import TestCase

from problems.tests.factories import make_problem, make_user


class WorkFromBoardTests(TestCase):
    def setUp(self):
        self.tutor = make_user('репетитор', role='teacher')
        self.a = make_problem('Первая.', title='Монополия')
        self.b = make_problem('Вторая.')
        self.hidden = make_problem('Скрытая.', flagged=True)
        self.client.force_login(self.tutor)

    def prefill(self, ids):
        response = self.client.get('/teacher/work/start/', {'ids': ids})
        self.assertEqual(response.status_code, 200)
        return response, response.context['prefill']

    def test_ids_become_cart_in_board_order(self):
        response, rows = self.prefill('%d,%d,%d,x,%d' % (self.b.pk, self.hidden.pk, self.a.pk, self.b.pk))
        self.assertEqual(rows, [{'key': str(self.b.pk), 'title': 'Задача %d' % self.b.pk},
                                {'key': str(self.a.pk), 'title': 'Монополия'}])
        html = response.content.decode()
        self.assertIn('id="wk-prefill"', html)
        self.assertIn('/teacher/work/compose/', html)

    def test_without_ids_it_is_the_old_start(self):
        response, rows = self.prefill('')
        self.assertEqual(rows, [])
        self.assertIn("location.replace('/teacher/work/", response.content.decode())

    def test_student_is_refused(self):
        self.client.force_login(make_user('ученик'))
        self.assertEqual(self.client.get('/teacher/work/start/', {'ids': str(self.a.pk)}).status_code, 403)
