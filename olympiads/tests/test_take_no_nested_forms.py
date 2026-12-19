"""Экран тура: внутри формы тура нет вложенных форм (19.12.2026).

Лист решения («Убрать лист») и «Проверить ещё раз» были отдельными формами внутри
#exam-form. Браузер не вкладывает формы: закрывающий тег внутренней формы закрывал
форму тура, и все задания после первого загруженного листа выпадали из неё. В новом
виде (все задания списком) они уезжали в узкую колонку навигации и наползали на неё,
а их ответы переставали отправляться вместе с туром.
"""
import io
import shutil
import tempfile
from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from olympiads import training_engine as engine
from olympiads.models import TrainingUpload

from . import night_fixtures as fx

User = get_user_model()
MEDIA = tempfile.mkdtemp(prefix='take-forms-')


def png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (40, 30), 'white').save(buf, 'PNG')
    return SimpleUploadedFile('a.png', buf.getvalue(), content_type='image/png')


class FormWatch(HTMLParser):
    """Считает формы, открытые внутри другой формы, и панели заданий вне формы тура."""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.in_exam = False
        self.nested = 0
        self.panes_outside = 0
        self.panes = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form':
            if self.depth:
                self.nested += 1
            self.depth += 1
            if attrs.get('id') == 'exam-form':
                self.in_exam = True
        if tag == 'section' and 'om-taskpane' in (attrs.get('class') or ''):
            self.panes += 1
            if not self.in_exam:
                self.panes_outside += 1

    def handle_endtag(self, tag):
        if tag == 'form' and self.depth:
            self.depth -= 1
            if not self.depth:
                self.in_exam = False


@override_settings(OLYMPIADS_PUBLIC=True, MEDIA_ROOT=MEDIA, OLYMPIAD_AI_CHECK=False)
class NoNestedFormsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vs')
        cls.final = fx.stage(cls.olymp)
        cls.variant = fx.kit(cls.olymp, cls.final, '2025/26', tour='2')
        cls.user = User.objects.create_user('pupil', password='x')

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def url(self, name, *extra):
        return reverse('olympiads:' + name, args=['vs', self.variant.pk, *extra])

    def take_with_sheet(self, timer):
        self.client.force_login(self.user)
        self.client.post(self.url('training_start'), {'timer': timer})
        first = engine.variant_items(self.variant)[0]
        self.client.post(self.url('training_upload'), {'item_id': first.pk, 'file': png()},
                         HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(TrainingUpload.objects.count(), 1)
        return self.client.get(self.url('training_take')).content.decode()

    def check(self, html):
        watch = FormWatch()
        watch.feed(html)
        self.assertEqual(watch.nested, 0, 'форма внутри формы тура')
        self.assertGreater(watch.panes, 1)
        self.assertEqual(watch.panes_outside, 0, 'задание выпало из формы тура')

    def test_timed_list_with_sheet(self):
        for flag in (True, False):
            with self.subTest(v2=flag), override_settings(OLYMPIADS_V2=flag):
                TrainingUpload.objects.all().delete()
                self.check(self.take_with_sheet('1'))

    def test_free_list_with_sheet(self):
        with override_settings(OLYMPIADS_V2=True):
            self.check(self.take_with_sheet('0'))

    def test_remove_sheet_button_still_removes(self):
        html = self.take_with_sheet('1')
        sheet = TrainingUpload.objects.get()
        delete = self.url('training_sheet_delete', sheet.pk)
        self.assertIn('formaction="{}"'.format(delete), html)
        self.client.post(delete, {'task': '1'})
        self.assertEqual(TrainingUpload.objects.count(), 0)
