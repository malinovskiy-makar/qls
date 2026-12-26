"""Два режима для сотрудников (R8, 20.12.2026): сверка с источником и фрагмент картинки.

Сеть не трогаем: страницу организатора подменяет `fetcher`/patch, визуальный
поставщик — `mock`, который читает подпись синтетической картинки.
"""
import io
import json
import urllib.request
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.assistant import fragment, source_check
from catalog.tests.test_assistant import _Base
from problems.tests.factories import make_assignment, make_user

PAGE = ('<html><head><script>var x = "12 января";</script></head><body>'
        '<h1>Региональный этап 2026/27</h1><p>Тур пройдёт 26 января 2027 года.</p>'
        '<p>Стоимость смены 170 000 ₽.</p></body></html>')


def png(mock=None, exif=False, fmt='PNG'):
    from PIL import Image, PngImagePlugin

    img = Image.new('RGB', (120, 40), 'white')
    out = io.BytesIO()
    if fmt == 'JPEG':
        exif_data = Image.Exif()
        exif_data[0x010F] = 'PhoneMaker'  # производитель камеры
        img.save(out, format='JPEG', exif=exif_data.tobytes() if exif else b'')
        return out.getvalue()
    info = PngImagePlugin.PngInfo()
    if mock is not None:
        info.add_text(fragment.MOCK_KEY, json.dumps(mock, ensure_ascii=False))
    img.save(out, format='PNG', pnginfo=info)
    return out.getvalue()


class SourceCompareTests(SimpleTestCase):
    def text(self):
        return source_check.page_text(PAGE)

    def test_script_is_not_page_text(self):
        self.assertNotIn('12 января', self.text())

    def test_confirmed_needs_every_date_and_number(self):
        r = source_check.compare('Регион 26 января 2027, смена 170000 ₽', '2026/27', self.text())
        self.assertEqual(r['status'], 'confirmed', r)
        self.assertTrue(r['quotes'])

    def test_other_date_of_same_month_is_conflict_not_a_guess(self):
        r = source_check.compare('Регион 27 января 2027', '2026/27', self.text())
        self.assertEqual(r['status'], 'conflict')
        self.assertIn('26.01', r['other_dates'])

    def test_missing_number_is_partial(self):
        r = source_check.compare('Регион 26 января 2027, смена 180000 ₽', '2026/27', self.text())
        self.assertEqual(r['status'], 'partial')
        self.assertIn('180000', r['missing'])

    def test_other_season_page(self):
        r = source_check.compare('Регион 26 января', '2024/25', self.text())
        self.assertEqual(r['status'], 'season_mismatch')


class SourceAllowListTests(SimpleTestCase):
    def test_only_https_organizer_hosts(self):
        self.assertTrue(source_check.allowed('https://mos.olimpiada.ru/x'))
        self.assertTrue(source_check.allowed('https://vseros.hse.ru/econ/2025/faq'))
        for bad in ('http://olimpiada.ru/', 'https://olimpiada.ru.evil.example/',
                    'https://user:pw@olimpiada.ru/', 'https://evil.example/olimpiada.ru',
                    'file:///etc/passwd', 'https://olimpiada.ru:8443/', 'https://127.0.0.1/'):
            with self.assertRaises(source_check.Refused, msg=bad):
                source_check.allowed(bad)

    def test_redirect_to_foreign_host_is_refused(self):
        handler = source_check._NoForeignRedirect()
        req = urllib.request.Request('https://olimpiada.ru/a')
        with self.assertRaises(source_check.Refused):
            handler.redirect_request(req, None, 302, 'Found', {}, 'https://evil.example/')

    def test_pdf_is_manual(self):
        out = source_check.check(url='https://olimpiada.ru/a.pdf', claim='26 января',
                                 fetcher=lambda url: ('application/pdf', '%PDF'))
        self.assertEqual(out['status'], 'manual')

    def test_network_failure_is_unavailable(self):
        def down(url):
            raise OSError('нет сети')
        out = source_check.check(url='https://olimpiada.ru/a', claim='26 января', fetcher=down)
        self.assertEqual(out['status'], 'unavailable')


class SourceEndpointTests(_Base):
    def post(self, **data):
        return self.client.post(reverse('catalog:assistant_source_check'), json.dumps(data),
                                content_type='application/json')

    def test_hidden_when_flag_off_or_not_staff(self):
        self.assertEqual(self.post(url='https://olimpiada.ru/').status_code, 404)
        with override_settings(ASSISTANT_SOURCE_CHECK=True):
            self.assertEqual(self.post(url='https://olimpiada.ru/').status_code, 404)

    @override_settings(ASSISTANT_SOURCE_CHECK=True)
    def test_staff_gets_link_season_and_time(self):
        self.user.is_staff = True
        self.user.save()
        with patch.object(source_check, 'fetch', lambda url: ('text/html', PAGE)):
            r = self.post(url='https://olimpiada.ru/vos2027/econ', claim='26 января 2027',
                          season='2026/27')
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body['status'], 'confirmed')
        self.assertEqual(body['url'], 'https://olimpiada.ru/vos2027/econ')
        self.assertEqual(body['season'], '2026/27')
        self.assertTrue(body['checked_at'])
        self.assertEqual(self.post(url='https://evil.example/').status_code, 400)
        self.assertEqual(self.seen, [])  # модель не вызывалась


class _FragmentBase(_Base):
    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()
        over = override_settings(ASSISTANT_FRAGMENT=True, ASSISTANT_VISION_PROVIDER='mock')
        over.enable()
        self.addCleanup(over.disable)

    def read(self, image, kind='line'):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return self.client.post(reverse('catalog:assistant_fragment_read'), {
            'problem_id': self.problem.pk, 'kind': kind,
            'image': SimpleUploadedFile('f.png', image, content_type='image/png')})

    def check(self, **data):
        with override_settings(AI_FAKE_REPLY=self._fake_setting()):
            return self.client.post(reverse('catalog:assistant_fragment_check'), json.dumps(data),
                                    content_type='application/json')



class FragmentTests(_FragmentBase):
    def test_hidden_for_non_staff_and_flag_off(self):
        self.user.is_staff = False
        self.user.save()
        self.assertEqual(self.read(png({'ocr': 'Q = 80'})).status_code, 404)
        self.user.is_staff = True
        self.user.save()
        with override_settings(ASSISTANT_FRAGMENT=False):
            self.assertEqual(self.read(png({'ocr': 'Q = 80'})).status_code, 404)

    def test_ok_sends_recognised_line_to_one_step_check_without_scores(self):
        r = self.read(png({'ocr': '400 - P = 4P, P = 80'}))
        self.assertEqual(r.status_code, 200, r.content)
        seen = r.json()
        self.assertEqual(seen['text'], '400 - P = 4P, P = 80')
        self.assertEqual(seen['provider'], 'mock')
        self.assertEqual(self.seen, [])  # чтение не зовёт текстовую модель
        out = self.check(token=seen['token'], verdict='ok').json()
        self.assertEqual(out['mode'], 'check')
        payload = self.last_payload()
        self.assertEqual(payload['student_attempt'], '400 - P = 4P, P = 80')
        self.assertFalse(payload['policy']['score_allowed'])
        self.assert_no_canary()

    def test_fix_uses_corrected_line(self):
        seen = self.read(png({'ocr': '400 - P = 4P, P = 30'})).json()
        self.check(token=seen['token'], verdict='fix', text='400 - P = 4P, P = 80')
        self.assertEqual(self.last_payload()['student_attempt'], '400 - P = 4P, P = 80')

    def test_token_of_another_person_is_refused(self):
        seen = self.read(png({'ocr': 'P = 80'})).json()
        other = make_user('staff_c')
        other.is_staff = True
        other.save()
        self.client.force_login(other)
        self.assertEqual(self.check(token=seen['token'], verdict='ok').status_code, 400)

    def test_blocked_on_tour(self):
        from problems.models_platform import ExamAttempt

        work = make_assignment(make_user('teacher_f', role='teacher'), students=[self.user],
                               problems=[], deadline=None)
        ExamAttempt.objects.create(assignment=work, student=self.user,
                                   expires_at=timezone.now() + timezone.timedelta(minutes=30))
        r = self.read(png({'ocr': 'P = 80'}))
        self.assertEqual(r.status_code, 423)
        self.assertEqual(self.seen, [])

    def test_photo_metadata_is_dropped(self):
        from PIL import Image

        raw = png(fmt='JPEG', exif=True)
        self.assertIn(b'PhoneMaker', raw)
        clean = fragment.clean_image(raw)
        self.assertNotIn(b'PhoneMaker', clean)
        self.assertFalse(Image.open(io.BytesIO(clean)).getexif())

    def test_live_providers_refuse_without_flag(self):
        for name in ('glm', 'yandex'):
            with self.assertRaises(fragment.Refused):
                fragment.provider(name).read(png(), 'line')


class VisionBenchTests(SimpleTestCase):
    def test_mock_bench_counts_errors_time_and_price(self):
        import tempfile

        from django.core.management import call_command
        from django.core.management.base import CommandError

        out = tempfile.mkdtemp()
        call_command('assistant_vision_bench', '--out', out, stdout=io.StringIO())
        with open(out + '/summary.json', encoding='utf-8') as fh:
            summary = json.load(fh)
        self.assertEqual(summary['provider'], 'mock')
        self.assertEqual(summary['cases'], 8)
        self.assertLess(summary['exact'], 8)  # синтетика несёт ошибки распознавания
        self.assertEqual(summary['rub_total'], 0)
        with self.assertRaises(CommandError):
            call_command('assistant_vision_bench', '--provider', 'glm', '--out', out)


class SourceRegistryTests(SimpleTestCase):
    """Вопрос о правиле сезона → документ реестра. Сеть подменена, хеш — подменного файла."""
    BODY = b'%PDF-1.7 fake regulation'

    def setUp(self):
        import hashlib

        doc = dict(source_check.REGISTRY['mos-econ-2026-27'],
                   sha256=hashlib.sha256(self.BODY).hexdigest())
        patcher = patch.dict(source_check.REGISTRY, {'mos-econ-2026-27': doc})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = []

    def fetch(self, doc_id):
        self.calls.append(doc_id)
        return 'application/pdf', self.BODY

    def ask(self, q, **kw):
        return source_check.ask(q, fetcher=self.fetch, **kw)

    def test_eight_of_twenty_passes_seven_does_not(self):
        yes = self.ask('Я набрал 8 из 20 в первом туре финала МОШ 2026/27. Проверят второй тур?')
        self.assertEqual(yes['status'], 'found')
        self.assertEqual(yes['page'], 3)
        self.assertEqual(yes['point'], '3.7.2')
        self.assertTrue(yes['url'].endswith('#page=3'))
        self.assertIn('второй тур проверят', yes['note'])
        self.assertIn('не порог диплома', yes['note'])
        self.assertTrue(yes['checked_at'])
        no = self.ask('Я набрал 7 из 20 в первом туре финала МОШ 2026/27. Проверят второй тур?')
        self.assertIn('проверять не будут', no['note'])

    def test_threshold_is_exactly_forty_percent(self):
        for n in range(0, 21):
            out = self.ask('%d из 20 в первом туре МОШ 2026/27, проверят второй?' % n)
            self.assertEqual('второй тур проверят' in out['note'], 5 * n >= 40, n)

    def test_other_or_missing_season_is_not_answered(self):
        self.assertEqual(self.ask('8 из 20 в первом туре МОШ, проверят?')['status'], 'clarify')
        self.assertEqual(self.ask('8 из 20 в первом туре МОШ 2025/26, проверят?')['status'],
                         'other_year')
        self.assertEqual(self.calls, [])  # в сеть не ходили

    def test_changed_document_blocks_answer(self):
        out = source_check.ask('8 из 20 в первом туре МОШ 2026/27, проверят?',
                               fetcher=lambda d: ('application/pdf', b'other edition'))
        self.assertEqual(out['status'], 'conflict')
        self.assertNotIn('проверят', out['note'])

    def test_network_down(self):
        def down(doc_id):
            raise OSError('нет сети')
        out = source_check.ask('8 из 20 в первом туре МОШ 2026/27, проверят?', fetcher=down)
        self.assertEqual(out['status'], 'offline')

    def test_any_redirect_is_refused(self):
        handler = source_check._NoRedirect()
        req = urllib.request.Request(source_check.MOS_URL)
        with self.assertRaises(source_check.Refused):
            handler.redirect_request(req, None, 302, 'Found', {}, source_check.MOS_URL + '?x')

    def test_outside_registry_is_closed(self):
        self.assertEqual(self.ask('когда регион всош 2026/27')['status'], 'unknown')


class SourceQuestionEndpointTests(_Base):
    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()

    def post(self, q):
        return self.client.post(reverse('catalog:assistant_source_check'), json.dumps({'q': q}),
                                content_type='application/json')

    @override_settings(ASSISTANT_SOURCE_CHECK=True)
    def test_tour_blocks_before_any_network(self):
        from problems.models_platform import ExamAttempt

        work = make_assignment(make_user('teacher_s', role='teacher'), students=[self.user],
                               problems=[], deadline=None)
        ExamAttempt.objects.create(assignment=work, student=self.user,
                                   expires_at=timezone.now() + timezone.timedelta(minutes=30))
        with patch.object(source_check, 'fetch_document') as net:
            r = self.post('8 из 20 в первом туре МОШ 2026/27, проверят?')
        self.assertEqual(r.status_code, 423)
        net.assert_not_called()

    @override_settings(ASSISTANT_SOURCE_CHECK=True)
    def test_question_about_tour_rules_is_not_a_tour(self):
        with patch.object(source_check, 'fetch_document', side_effect=OSError('нет сети')):
            r = self.post('Я набрал 8 из 20 в первом туре финала МОШ 2026/27. Проверят второй тур?')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['status'], 'offline')


class FragmentStepTests(_FragmentBase):
    """E16: шаг проверяет код, один вопрос о первом пробеле, жетон одноразовый."""

    def setUp(self):
        super().setUp()
        over = override_settings(ASSISTANT_FRAGMENT_STEPS={str(self.problem.pk): 'e16'})
        over.enable()
        self.addCleanup(over.disable)

    def test_eighty_on_upper_branch_asks_one_question_without_model(self):
        seen = self.read(png({'ocr': '80'})).json()
        r = self.check(token=seen['token'], verdict='ok', branch='high').json()
        self.assertEqual(r['mode'], 'step')
        self.assertEqual(r['step_status'], 'outside')
        self.assertEqual(r['reply'].count('?'), 1)
        self.assertNotIn('125', r['reply'])
        self.assertEqual(self.seen, [])

    def test_corrected_125_on_lower_branch_is_ok_and_asks_to_label_groups(self):
        seen = self.read(png({'ocr': '128'})).json()
        r = self.check(token=seen['token'], verdict='fix', text='125', branch='low').json()
        self.assertEqual(r['step_status'], 'ok')
        self.assertIn('подпиши', r['reply'])

    def test_two_reads_in_one_second_give_two_tokens(self):
        a = self.read(png({'ocr': '80'})).json()['token']
        b = self.read(png({'ocr': '80'})).json()['token']
        self.assertNotEqual(a, b)

    def test_token_is_single_use_and_bound_to_revision(self):
        seen = self.read(png({'ocr': '80'})).json()
        self.assertEqual(self.check(token=seen['token'], verdict='ok', branch='high').status_code, 200)
        self.assertEqual(self.check(token=seen['token'], verdict='ok', branch='high').status_code, 409)
        seen = self.read(png({'ocr': '80'})).json()
        self.problem.statement += ' Изменено.'
        self.problem.save()
        self.assertEqual(self.check(token=seen['token'], verdict='ok', branch='high').status_code, 409)

    def test_step_never_reveals_equilibrium_before_student_gets_it(self):
        spec = fragment.STEPS['e16']
        for branch in ('high', 'low'):
            for p in range(0, 401):
                status, note = fragment.check_step(spec, str(p), branch, True)
                if status != 'ok':
                    self.assertNotIn('125', note.replace('P = %d' % p, ''), (p, branch))
                    self.assertLessEqual(note.count('?'), 1)
        self.assertEqual(fragment.check_step(spec, '125', 'low', True)[0], 'ok')
        self.assertEqual(fragment.check_step(spec, '125', 'high', True)[0], 'outside')
        self.assertEqual(fragment.check_step(spec, '125', 'low', False)[0], 'confirm')


class StaffToolsPageTests(_Base):
    def page(self):
        return self.client.get(reverse('catalog:problem_detail', args=[self.problem.pk])).content

    def test_only_staff_with_flags_sees_the_tools(self):
        self.assertNotIn(b'data-staff-tools', self.page())
        with override_settings(ASSISTANT_SOURCE_CHECK=True, ASSISTANT_FRAGMENT=True):
            self.assertNotIn(b'data-staff-tools', self.page())  # не сотрудник
            self.user.is_staff = True
            self.user.save()
            html = self.page()
            self.assertIn(b'data-staff-source', html)
            self.assertIn(b'data-staff-fragment', html)
            # Не посреди задачи, а после неё, свёрнуто.
            self.assertGreater(html.index(b'data-staff-tools'), html.index(b'id="stol-nb"'))
            self.assertIn(b'<details class="staff-tools"', html)
        self.assertNotIn(b'data-staff-tools', self.page())  # флаги выключены


class VisionExamTests(SimpleTestCase):
    """Экзамен R9: перемешанные коды, счёт как у exam.py, живые модели только сухим прогоном."""

    def setUp(self):
        import tempfile

        self.dir = tempfile.mkdtemp()
        os_path = self.dir + '/synthetic'
        import os
        os.makedirs(os_path)
        with open(os_path + '/S01.png', 'wb') as fh:
            fh.write(png({'ocr': '80'}))
        with open(os_path + '/S02.png', 'wb') as fh:
            fh.write(png())
        with open(self.dir + '/blind.jsonl', 'w', encoding='utf-8') as fh:
            fh.write('{"id": "S01", "path": "synthetic/S01.png"}\n{"id": "S02", "path": "synthetic/S02.png"}\n')
        with open(self.dir + '/gold.jsonl', 'w', encoding='utf-8') as fh:
            fh.write('{"id": "S01", "action": "confirm", "text": "80"}\n'
                     '{"id": "S02", "action": "reread", "text": ""}\n')

    def run_exam(self, *extra):
        import tempfile

        from django.core.management import call_command

        out = tempfile.mkdtemp()
        call_command('assistant_vision_bench', '--blind', self.dir + '/blind.jsonl', '--gold',
                     self.dir + '/gold.jsonl', '--out', out, *extra, stdout=io.StringIO())
        with open(out + '/summary.json', encoding='utf-8') as fh:
            return out, json.load(fh)

    def test_mock_scores_exact_and_reread(self):
        out, summary = self.run_exam()
        self.assertEqual(summary['exact'], 1)
        self.assertEqual(summary['failed_reread'], [])
        with open(out + '/mapping.local.json', encoding='utf-8') as fh:
            self.assertEqual(set(json.load(fh).values()), {'S01', 'S02'})

    def test_live_models_only_dry_run_and_nothing_sent(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            self.run_exam('--provider', 'gpt5mini')
        with patch('openai.OpenAI', side_effect=AssertionError('сеть')):
            out, summary = self.run_exam('--provider', 'glm', '--dry-run')
        self.assertEqual(summary['sent'], 0)
        self.assertEqual(summary['requests'], 2)
        with open(out + '/requests.dry.jsonl', encoding='utf-8') as fh:
            body = fh.read()
        self.assertNotIn('base64', body)
        self.assertIn('Только JSON', body)
