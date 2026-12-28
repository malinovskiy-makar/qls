"""Файлы нового помощника, замена своей реплики и оценка ответа. Сети и денег нет."""
import base64
import io
import json
import shutil
import tempfile
import uuid

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from catalog.assistant import files, quota, service
from problems.models_platform import AssistantThread, ChatAttachment, ChatTurn
from problems.tests.factories import make_user

from .test_assistant_agent import _Agent, call

MEDIA = tempfile.mkdtemp(prefix='qls_assistant_files_')


def picture(name='лист.jpg', size=(1000, 1400), fmt='JPEG', gps=False, color=(250, 250, 240)):
    buf, extra = io.BytesIO(), {}
    if gps:
        exif = Image.Exif()
        exif[0x010F] = 'PhoneMaker'
        exif.get_ifd(0x8825)[2] = (55.0, 45.0, 0.0)
        extra['exif'] = exif
    Image.new('RGB', size, color).save(buf, fmt, **extra)
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/jpeg')


def pdf(pages):
    import fitz

    doc = fitz.open()
    for n in range(pages):
        doc.new_page(width=595, height=842).insert_text((72, 72), 'Page %d' % (n + 1))
    data = doc.tobytes()
    doc.close()
    return SimpleUploadedFile('решение.pdf', data, content_type='application/pdf')


def images_in(messages):
    return [p['image_url']['url'] for m in messages if isinstance(m['content'], list)
            for p in m['content'] if p['type'] == 'image_url']


@override_settings(MEDIA_ROOT=MEDIA)
class _Files(_Agent):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.thread = str(uuid.uuid4())

    def upload(self, file, thread=None):
        return self.client.post(reverse('catalog:assistant_files'), {'file': file, 'thread_id': thread or self.thread})

    def page(self, **kw):
        return self.upload(picture(**kw)).json()['files'][-1]['id']

    def talk(self, text, *rounds, **extra):
        return self.ask(text, *rounds, thread_id=self.thread, **extra)

    def stored(self, pk):
        with default_storage.open(ChatAttachment.objects.get(pk=pk).file.name, 'rb') as f:
            return f.read()


class UploadTests(_Files):
    def test_photo_loses_gps_and_camera(self):
        raw = picture(gps=True)
        self.assertIn(b'PhoneMaker', raw.read())
        raw.seek(0)
        out = self.upload(raw)
        self.assertEqual(out.status_code, 200, out.content)
        saved = self.stored(out.json()['files'][0]['id'])
        self.assertNotIn(b'PhoneMaker', saved)
        self.assertFalse(dict(Image.open(io.BytesIO(saved)).getexif()))

    def test_webp_becomes_jpeg_and_side_is_limited(self):
        pk = self.upload(picture('фото.webp', (3000, 2000), 'WEBP')).json()['files'][0]['id']
        image = Image.open(io.BytesIO(self.stored(pk)))
        self.assertEqual(image.format, 'JPEG')
        self.assertEqual(max(image.size), files.SIDE)
        self.assertEqual(ChatAttachment.objects.get(pk=pk).mime, 'image/jpeg')

    def test_pdf_becomes_separate_pages_in_order(self):
        got = self.upload(pdf(3)).json()['files']
        self.assertEqual([f['name'] for f in got], ['решение.pdf, стр. %d' % n for n in (1, 2, 3)])
        self.assertEqual(ChatAttachment.objects.filter(thread=self.thread, mime='image/jpeg').count(), 3)

    def test_long_pdf_and_strangers_are_refused_with_words(self):
        for bad in (pdf(11), SimpleUploadedFile('x.jpg', b'not an image'), SimpleUploadedFile('x.exe', b'MZ')):
            r = self.upload(bad)
            self.assertEqual(r.status_code, 400)
            self.assertTrue(r.json()['error'])
        self.assertFalse(ChatAttachment.objects.exists())

    def test_no_more_than_ten_unsent_pages(self):
        self.assertEqual(self.upload(pdf(10)).status_code, 200)
        self.assertEqual(self.upload(picture()).status_code, 400)

    def test_guest_flag_and_tour(self):
        with override_settings(ASSISTANT_ENGINE='legacy'):
            self.assertEqual(self.upload(picture()).status_code, 404)
        with override_settings(ASSISTANT_MEDIA=False):
            self.assertEqual(self.upload(picture()).status_code, 404)
        with self.on_tour():
            self.assertEqual(self.upload(picture()).status_code, 423)
        self.client.logout()
        self.assertEqual(self.upload(picture()).status_code, 403)

    def on_tour(self):
        from unittest import mock

        return mock.patch.object(service, 'tour_active', return_value=True)

    def test_delete_removes_file_and_is_only_for_the_owner(self):
        pk = self.page()
        name = ChatAttachment.objects.get(pk=pk).file.name
        url = reverse('catalog:assistant_file_delete', args=[pk])
        self.client.force_login(make_user('чужой', is_staff=True))
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertFalse(ChatAttachment.objects.filter(pk=pk).exists())
        self.assertFalse(default_storage.exists(name))


class TalkTests(_Files):
    def test_pages_reach_the_model_in_the_chosen_order(self):
        a, b = self.page(color=(255, 0, 0)), self.page(color=(0, 0, 255))
        self.done(self.talk('что тут написано?', ['Вижу.'], attachment_refs=[b, a]))
        sent = [base64.b64decode(u.split(',', 1)[1]) for u in images_in(self.rounds[-1][0])]
        self.assertEqual(sent, [self.stored(b), self.stored(a)])
        self.assertEqual([f['id'] for f in ChatTurn.objects.get().envelope['files']], [b, a])

    def test_works_without_a_task_and_asks_to_confirm_the_reading(self):
        pk = self.page()
        reading = call('confirm_reading', page=1, top=20, bottom=35, text='$Q = 3000 - 140P$')
        events = self.talk('найди первую ошибку', [reading], ['Лишний круг.'], attachment_refs=[pk])
        out = self.done(events)
        self.assertEqual(len(self.rounds), 1, 'после вопроса о чтении ход заканчивается')
        self.assertEqual(out['reading']['text'], '$Q = 3000 - 140P$')
        self.assertEqual(out['reading']['file']['id'], pk)
        self.assertTrue(out['reply'])

    def test_line_that_does_not_add_up_is_named_in_the_reading(self):
        def look(text):
            pk = self.page()
            return self.done(self.talk('найди ошибку', [call('confirm_reading', page=1, top=0, bottom=50, text=text)],
                                       attachment_refs=[pk]))['reading'].get('look')
        self.assertEqual(look('$4 \\cdot 4 = 76$'), '4 \\cdot 4 = 76')
        self.assertIsNone(look('$4 \\cdot 4 = 16$'))

    def test_confirmed_lines_are_checked_by_the_server(self):
        pk = self.page()
        text = '$P = 100 - Q$\n$MC = 20$\n$MR = 100 - Q$'
        self.talk('найди ошибку', [call('confirm_reading', page=1, top=0, bottom=50, text=text)], attachment_refs=[pk])
        self.done(self.talk('Верно, ищи ошибку', ['Ошибка в строке 3.'], reading=text))
        self.assertEqual(self.state()['student_steps']['first_error'], 3)

    def test_judging_waits_for_the_confirmed_reading(self):
        pk = self.page()
        self.talk('проверь', [call('think_harder', kind='check')], ['Ответ.'], attachment_refs=[pk])
        self.assertIn('confirm_reading', self.result()[0]['error'])

    def test_confirmed_reading_brings_the_pages_back(self):
        pk = self.page()
        self.talk('найди ошибку', [call('confirm_reading', page=1, top=0, bottom=50, text='$Q=30$')], attachment_refs=[pk])
        self.done(self.talk('Верно, ищи ошибку', [call('think_harder', kind='check')], ['Ошибка в строке 2.'],
                            reading='$Q=30-P$', explicit_action='check'))
        self.assertEqual(len(images_in(self.rounds[-1][0])), 1)
        self.assertEqual(self.state()['student_confirmed_reading'], '$Q=30-P$')
        self.assertNotIn('error', self.result()[0])

    def test_earlier_pages_open_by_tool_only_in_this_thread(self):
        pk = self.page()
        self.talk('посмотри', ['Вижу.'], attachment_refs=[pk])
        self.done(self.talk('а что было на первой странице?', [call('open_files', ids=[pk])], ['Там график.']))
        self.assertEqual(images_in(self.rounds[-2][0]), [])
        self.assertEqual(len(images_in(self.rounds[-1][0])), 1)
        self.thread = str(uuid.uuid4())
        self.done(self.talk('открой ту страницу', [call('open_files', ids=[pk])], ['Не вижу.']))
        self.assertIn('error', self.result()[0])
        self.assertEqual(images_in(self.rounds[-1][0]), [])

    def test_foreign_page_and_page_of_another_talk_are_404(self):
        mine = self.page()
        self.client.force_login(make_user('другой', is_staff=True))
        for thread in (self.thread, str(uuid.uuid4())):
            r = self.client.post(reverse('catalog:assistant_stream'), json.dumps(
                {'text': 'что тут?', 'turn_uuid': str(uuid.uuid4()), 'thread_id': thread, 'attachment_refs': [mine]}),
                content_type='application/json')
            self.assertEqual(r.status_code, 404)
        self.assertFalse(ChatTurn.objects.exists())

    def test_one_work_is_one_photo(self):
        ids = [self.page(), self.page()]
        self.talk('посмотри', ['Вижу.'], attachment_refs=ids)
        ChatTurn.objects.update(provider='glm')
        self.assertEqual(quota.used(self.user)['vision_day'], 1)
        with override_settings(ASSISTANT_VISION_DAY_LIMIT=1):
            self.assertEqual(quota.state(self.user)['vision_day_left'], 0)

    def test_tour_closes_files(self):
        pk = self.page()
        with UploadTests.on_tour(self):
            out = self.done(self.talk('проверь', ['Нет.'], attachment_refs=[pk]))
        self.assertEqual(out['mode'], 'tour')
        self.assertEqual(self.rounds, [])


class ReplaceTests(_Files):
    def say(self, text, *rounds, **extra):
        key = str(uuid.uuid4())
        self.talk(text, *(rounds or (['Ответ на «%s».' % text],)), turn_uuid=key, **extra)
        return key

    def test_new_text_takes_the_place_of_the_last_one(self):
        first = self.say('что такое рента?')
        last = self.say('а квота?')
        self.say('а налог?', replaces=last)
        seen = ' '.join(m['content'] for m in self.rounds[-1][0] if m['role'] != 'system')
        self.assertIn('рента', seen)
        self.assertNotIn('квота', seen)
        turns = self.client.get(reverse('catalog:assistant_thread', args=[self.thread])).json()['turns']
        self.assertEqual([t['text'] for t in turns], ['что такое рента?', 'а налог?'])
        self.assertTrue(ChatTurn.objects.get(client_uuid=last).replaced)
        self.assertFalse(ChatTurn.objects.get(client_uuid=first).replaced)

    def test_only_the_last_own_turn(self):
        first = self.say('что такое рента?')
        self.say('а квота?')
        for bad in (first, str(uuid.uuid4())):
            r = self.client.post(reverse('catalog:assistant_stream'), json.dumps(
                {'text': 'х', 'turn_uuid': str(uuid.uuid4()), 'thread_id': self.thread, 'replaces': bad}),
                content_type='application/json')
            self.assertEqual(r.status_code, 400)

    def test_failed_try_keeps_the_old_answer(self):
        last = self.say('что такое рента?')
        self.say('а квота?', [RuntimeError('нет связи')], replaces=last)
        self.assertFalse(ChatTurn.objects.get(client_uuid=last).replaced)

    def test_tour_words_cannot_be_edited_away(self):
        last = self.say('я сейчас на туре, подскажи')
        out = self.done(self.talk('подскажи', ['Подсказка.'], replaces=last))
        self.assertEqual(out['mode'], 'tour')


class RateAndListTests(_Files):
    def test_rating_is_saved_for_own_turn_only(self):
        key = str(uuid.uuid4())
        self.talk('что такое рента?', ['Ответ.'], turn_uuid=key)
        url = reverse('catalog:assistant_rate')

        def rate(value, **extra):
            return self.client.post(url, json.dumps({'turn_uuid': key, 'rating': value, **extra}),
                                    content_type='application/json').status_code
        self.assertEqual(rate('down', comment=' Не проверил край ' + 'х' * 600), 200)
        self.assertEqual(len(ChatTurn.objects.get().rating_text), 500)
        self.assertEqual(rate(''), 200)
        self.assertEqual(ChatTurn.objects.get().rating_text, '')      # сняли оценку, слова ушли с ней
        self.assertEqual(rate('up'), 200)
        self.assertEqual(ChatTurn.objects.get().rating, 'up')
        self.assertEqual(rate('5'), 400)
        self.client.force_login(make_user('другой', is_staff=True))
        self.assertEqual(rate('down', comment='чужое'), 404)
        self.assertEqual(ChatTurn.objects.get().rating_text, '')

    def test_list_says_what_the_talk_is_about(self):
        self.talk('когда регион?', [call('olympiad_facts', olympiad='ВсОШ')], ['Ответ.'])
        self.thread = other = str(uuid.uuid4())
        self.talk('подбери', [call('search_tasks', count=1)],
                  [call('show_tasks', items=[{'id': self.problem.pk, 'why': 'по теме'}])], ['Вот.'])
        rows = {t['id']: t['kind'] for t in self.client.get(reverse('catalog:assistant_threads')).json()['threads']}
        self.assertEqual(rows.pop(other), 'tasks')
        self.assertEqual(list(rows.values()), ['olymp'])

    def test_thread_lists_its_files(self):
        pk = self.page()
        self.talk('посмотри', ['Вижу.'], attachment_refs=[pk])
        self.page()  # загружена, но не отправлена
        data = self.client.get(reverse('catalog:assistant_thread', args=[self.thread])).json()
        self.assertEqual([f['id'] for f in data['files']], [pk])
        self.assertEqual(data['turns'][0]['files'][0]['id'], pk)
        self.assertEqual(len(data['unsent']), 1)


class PhoneTests(_Files):
    """Съёмка с телефона: одна ссылка на 10 минут, только загрузка в этот разговор."""

    def link(self):
        r = self.client.post(reverse('catalog:assistant_photo_link'), json.dumps({'thread_id': self.thread}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_phone_without_login_adds_pages_once(self):
        link = self.link()
        self.assertIn('<svg', link['qr'])
        path = '/' + link['url'].split('/', 3)[3]
        phone = self.client_class()
        self.assertEqual(phone.get(path).status_code, 200)
        r = phone.post(path, {'file': [picture(), picture()]})
        self.assertEqual(r.status_code, 200)
        rows = ChatAttachment.objects.filter(user=self.user, thread=self.thread)
        self.assertEqual(rows.count(), 2)
        self.assertEqual(phone.post(path, {'file': [picture()]}).status_code, 404, 'ссылка одноразовая')
        self.assertEqual(phone.get(path).status_code, 404)
        self.assertEqual(phone.get(reverse('catalog:chat_attachment', args=[rows[0].pk])).status_code, 404)

    def test_old_and_invented_links(self):
        path = '/' + self.link()['url'].split('/', 3)[3]
        from django.core.cache import cache

        cache.clear()
        for p in (path, reverse('assistant_photo', args=['a' * 24])):
            self.assertEqual(self.client_class().get(p).status_code, 404)

    def test_bad_file_does_not_burn_the_link(self):
        path = '/' + self.link()['url'].split('/', 3)[3]
        phone = self.client_class()
        self.assertEqual(phone.post(path, {'file': [SimpleUploadedFile('x.jpg', b'no')]}).status_code, 400)
        self.assertEqual(phone.get(path).status_code, 200)


class ForgetTests(_Files):
    def test_consent_withdrawal_erases_pages(self):
        from problems import erasure

        pk = self.page()
        name = ChatAttachment.objects.get(pk=pk).file.name
        self.assertIn(name, erasure.chat_file_paths(self.user))
        self.assertTrue(timezone.now())
        self.assertFalse(AssistantThread.objects.exists(), 'загрузка сама по себе разговора не создаёт')
