"""Подписи «ровного графика» доски (catalog/board_labels.py).

Сторожит границы: только вошедший, два согласных чтения из трёх, в модель не
уходит профиль, на одно нажатие человеку засчитывается одно обращение.
"""
import base64
import io
import json

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from catalog import board_labels
from problems.models import AiUsageLog
from problems.tests.factories import make_user

URL = '/catalog/api/board-labels/'


def _png(color):
    buf = io.BytesIO()
    Image.new('RGB', (30, 20), color).save(buf, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


class VoteTests(SimpleTestCase):
    def test_two_equal_readings_win(self):
        vote = board_labels.vote
        self.assertEqual(vote(['120', '120', '120']), '120')
        self.assertEqual(vote(['P_2^*', 'P^*_2', None]), 'P_2^*')
        self.assertEqual(vote(['Q_SR', 'Q_{SR}', 'Q']), 'Q_{SR}')
        self.assertEqual(vote(['Q_SR', 'Q_{SR}', None]), 'Q_{SR}')
        self.assertEqual(vote(['P^k', 'P^k', 'P^k']), 'P^*')
        self.assertEqual(vote(['МПВ', 'МПВ', 'MNB']), 'МПВ')
        self.assertEqual(vote(['Q*', 'Q^*', 'Q^*']), 'Q^*')

    def test_doubt_leaves_handwriting(self):
        vote = board_labels.vote
        self.assertIsNone(vote(['P', 'D', 'R']))
        self.assertIsNone(vote([None, None, 'P']))
        self.assertIsNone(vote(['180', '180', '120']), 'спор о числе')
        self.assertIsNone(vote(['l', 'l', None]))
        self.assertIsNone(vote(['Q', 'Q', 'Q_SR']), 'третий увидел больше')
        self.assertIsNone(vote(['y_50', 'y_{50}', 'y_50']), 'буква оси слиплась с числом')
        self.assertIsNone(vote(['Не читается', 'Не читается', None]))
        self.assertIsNone(vote(['null', 'null', 'null']))
        self.assertIsNone(vote([5, {'a': 1}, ['P']]))


@override_settings(AI_PROVIDER='fake', CATALOG_CHAT_PROVIDER='fake')
class BoardLabelsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user('аня', first_name='Анна', email='anna@example.org')

    def post(self, **body):
        body = {'scene': _png((255, 255, 255)), 'tiles': _png((9, 9, 9)), 'count': 3, **body}
        return self.client.post(URL, json.dumps(body), content_type='application/json')

    def test_guest_is_refused(self):
        self.assertEqual(self.post().status_code, 403)

    def test_labels_and_what_goes_to_the_model(self):
        from problems.tests.profile_markers import FORBIDDEN, fill_profile_with_markers
        fill_profile_with_markers(self.user)
        self.client.force_login(self.user)
        seen = []

        def fake(system_blocks, user_text):
            seen.append(' '.join(system_blocks) + user_text)
            third = {'1': 'P', '2': '80', '3': None}
            return third if 'клетки' in seen[-1] else {'1': 'P', '2': '60', '3': 'Q^*', '9': 'лишнее'}

        with override_settings(AI_FAKE_REPLY=fake):
            data = self.post().json()
        self.assertEqual(data, {'labels': {'1': 'P', '3': 'Q^*'}})
        self.assertEqual(len(seen), 3)
        for marker in FORBIDDEN:
            self.assertNotIn(marker, ' '.join(seen))
        self.assertEqual(AiUsageLog.objects.filter(kind='board_labels').count(), 2)
        self.assertEqual(AiUsageLog.objects.filter(user=self.user).count(), 1, 'одно нажатие — одно обращение')

    def test_bad_answers_and_bad_requests(self):
        self.client.force_login(self.user)
        with override_settings(AI_FAKE_REPLY='не json'):
            r = self.post()
        self.assertEqual((r.status_code, r.json()['error']), (200, 'other'))
        for body in ({'count': 0}, {'count': 'x'}, {'count': 999}, {'scene': 'data:text/html;base64,AA'}, {'tiles': None}):
            self.assertEqual(self.post(**body).status_code, 400, body)

    @override_settings(AI_DAILY_COST_CAPS={'board_labels': 0})
    def test_daily_money_cap(self):
        self.client.force_login(self.user)
        self.assertEqual(self.post().json()['error'], 'budget')
