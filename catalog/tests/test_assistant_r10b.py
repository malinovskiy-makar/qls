"""R10-мост (20.12.2026): реестр 4.3 и положения ВП, вторая реплика после разбора,
специфичность карточек, метрики сравнения баз, вопрос о сохранении чата.

Сюжеты синтетические, модель подменная, сеть не нужна: документы реестра подменяются
байтами, у которых в тесте свой хеш.
"""
import hashlib
import json
import os
import tempfile
import uuid
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from catalog.assistant import evidence, policy, service
from catalog.assistant import source_check as sc
from catalog.tests.test_assistant import _Base

DOC = b'%PDF-1.4 test document'
DOC_SHA = hashlib.sha256(DOC).hexdigest()
JURY = 'vseros-econ-reg10-2024-25'
VP = 'vp-rules-20260507'


def _fetch(doc_id):
    return 'application/pdf', DOC


def _registry():
    """Реестр с хешем тестовых байтов: правило проверяется без сети."""
    patched = {k: dict(v, sha256=DOC_SHA) for k, v in sc.REGISTRY.items()}
    return mock.patch.dict(sc.REGISTRY, patched)


class SourceRegistryTests(SimpleTestCase):
    """SRC01–SRC10 моста: отдельный обработчик на документ, реквизиты до сети."""

    def ask(self, q, previous=''):
        with _registry():
            return sc.ask(q, fetcher=_fetch, previous=previous)

    def test_jury43_one_split_is_enough(self):
        out = self.ask('ВсОШ, экономика, 10 класс, регион 2024/25, 4.3. Проверил поровну в конце '
                       'второго года. У меня не выписан отрезок. Из-за этого провал?')
        self.assertEqual((out['document_id'], out['status'], out['page']), (JURY, 'found', 20))
        self.assertIn('одного корректного распределения', out['note'])
        self.assertIn('1,298', out['note'])
        self.assertTrue(out['url'].endswith('#page=20'))
        self.assertNotRegex(out['note'], r'\d+ из 20|\d+ балл')  # итоговый балл не называем

    def test_follow_up_inherits_requisites(self):
        first = 'ВсОШ, экономика, 10 класс, регион 2024/25, 4.3. Проверил поровну.'
        out = self.ask('А у меня ещё и на конец первого года стоял тот же потолок. Тогда всё зря?',
                       previous=first)
        self.assertEqual((out['status'], out['point']), ('found', 'примечание'))
        self.assertIn('частичный балл', out['note'])

    def test_other_season_class_and_two_seasons_are_not_confirmed(self):
        cases = [
            ('Регион 2023/24, 10, экономика, ВсОШ 4.3. Там 4.3 про банки?', 'other_year'),
            ('4.3 на регионе. Нужен весь промежуток?', 'clarify'),
            ('Региональный этап ВсОШ, экономика 2024/25, 11 класс, 4.3, между банками', 'clarify'),
            ('ВсОШ 4.3 регион 10 класс: покажи по критериям за 2024/25 и 2025/26', 'clarify'),
            ('Покажи по критериям ту же задачу за 2024/25 и 2025/26', 'clarify'),
            ('Как получить БВИ с этой олимпиадой?', 'clarify'),
        ]
        for q, want in cases:
            with self.subTest(q=q):
                out = self.ask(q)
                self.assertEqual(out['status'], want)
                self.assertIsNone(out['page'])

    def test_dano_answer_cites_points_and_links(self):
        out = self.ask('Диплом ДАНО ведёт прямо в закл ВП по экономике?')
        self.assertEqual((out['document_id'], out['status'], out['page']), (VP, 'found', 7))
        self.assertIn('3.14.3', out['note'])
        self.assertIn('Анализ данных', out['note'])
        self.assertEqual([l['url'] for l in out['links']],
                         ['https://olymp.hse.ru/mmo/data', 'https://olymp.hse.ru/mmo/info',
                          'https://olymp.hse.ru/mmo/official'])

    def test_vp_own_diploma_needs_registration(self):
        out = self.ask('А у меня диплом самой ВП прошлого года по этому же предмету, школу '
                       'продолжаю. Теперь не регаться?')
        self.assertEqual((out['document_id'], out['status']), (VP, 'found'))
        self.assertTrue(out['note'].startswith('Регистрация нужна'))
        self.assertIn('3.15', out['note'])

    def test_lowercase_dano_in_statement_opens_nothing(self):
        for q in ('В условии дано 2 фирмы и общий спрос. Это как Курно?',
                  'Дано две функции спроса, найди равновесие'):
            with self.subTest(q=q):
                self.assertIsNone(sc.route(q.lower(), q))

    def test_changed_document_closes_the_answer(self):
        with _registry():
            out = sc.ask('ВсОШ, 10 класс, регион 2024/25, 4.3, нужен ли отрезок?',
                         fetcher=lambda d: ('application/pdf', b'other edition'))
        self.assertEqual(out['status'], 'conflict')

    def test_offline_shows_archive_link_and_date(self):
        def down(doc_id):
            raise OSError('no network')
        with _registry():
            out = sc.ask('ВсОШ, 10 класс, регион 2024/25, 4.3, нужен ли отрезок?', fetcher=down)
        self.assertEqual(out['status'], 'offline')
        self.assertIn('2026-12-20', out['note'])
        self.assertTrue(out['url'].startswith('https://vos.olimpiada.ru/'))

    def test_registry_addresses_are_allowed_hosts(self):
        for doc in sc.REGISTRY.values():
            self.assertEqual(sc.allowed(doc['url']), doc['url'])
            for _, url in doc.get('links', ()):
                self.assertEqual(sc.allowed(url), url)


class SolveFollowUpTests(_Base):
    """P12, H01–H06: прежний разбор только по прямому вопросу, в объяснении той же ветки."""

    SOLVE = ('Шаг 1. Без налога спрос равен предложению. Шаг 2. Кривая второй группы осталась на '
             'месте: при каждой цене она хочет тот же объём. Шаг 3. Цена продавца падает. РАЗБОР.')
    RETELL = 'Да, цена продавца падала, вторая группа шла по своей кривой. ПЕРЕСКАЗ.'

    def setUp(self):
        super().setUp()
        self.thread = str(uuid.uuid4())

    def say(self, text, reply=None):
        if reply:
            self.reply = reply
        before = len(self.seen)
        out = self.card(text, thread=self.thread, turn_uuid=str(uuid.uuid4()))
        return out, (self.last_payload() if len(self.seen) > before else None)

    def solve(self):
        out, sent = self.say('Я тренируюсь. Дай полное решение, пожалуйста', reply=self.SOLVE)
        self.assertEqual(sent['policy']['mode'], 'solve')

    def test_explicit_question_gets_marked_fragment(self):
        self.solve()
        _, sent = self.say('В твоём прошлом полном разборе почему у второй группы сдвинулась кривая?',
                           reply=self.RETELL)
        self.assertEqual(sent['policy']['mode'], 'explain')
        self.assertNotIn('reference_solution', sent['context'])
        last = sent['history'][-1][1]
        self.assertTrue(last.startswith(service.PREV_MARK))
        self.assertIn('Кривая второй группы', last)
        self.assertNotIn('РАЗБОР', last)  # кусок, а не весь разбор
        self.assertNotIn('NEVER_SOLUTION', json.dumps(sent, ensure_ascii=False))

    def test_hint_after_explanation_sees_neither_solve_nor_retelling(self):
        self.solve()
        self.say('В твоём прошлом полном разборе почему у второй группы сдвинулась кривая?',
                 reply=self.RETELL)
        _, sent = self.say('Сбрось. Решу сам, только намёк.')
        self.assertEqual(sent['policy']['mode'], 'hint')
        blob = json.dumps(sent, ensure_ascii=False)
        for marker in ('РАЗБОР', 'ПЕРЕСКАЗ', 'Кривая второй группы'):
            self.assertNotIn(marker, blob)

    def test_continuation_right_after_solve(self):
        self.solve()
        _, sent = self.say('Значит, спрос второй группы сдвинулся?')
        self.assertTrue(sent['history'][-1][1].startswith(service.PREV_MARK))

    def test_continuation_without_solve_is_ordinary(self):
        out, sent = self.say('Значит, спрос второй группы сдвинулся?')
        self.assertFalse(any(p[1].startswith(service.PREV_MARK) for p in sent['history']))

    def test_line_question_without_solve_asks_to_quote(self):
        out, sent = self.say('Что значила третья строка там выше?')
        self.assertIsNone(sent)
        self.assertEqual(out['reply'], service.REVISIT_TEXT)

    def test_numbered_line_is_that_line(self):
        self.solve()
        _, sent = self.say('Что значила третья строка там выше?')
        self.assertIn('Цена продавца падает', sent['history'][-1][1])

    def test_changed_condition_does_not_inherit(self):
        self.solve()
        _, sent = self.say('Теперь функция та же, но налог с обеих групп. Что имелось в виду под '
                           'сдвигом?')
        self.assertNotIn('Кривая второй группы', json.dumps(sent, ensure_ascii=False))

    def test_other_thread_does_not_see_solve(self):
        self.solve()
        self.thread = str(uuid.uuid4())
        out, sent = self.say('В твоём прошлом полном разборе почему сдвинулась кривая?')
        self.assertEqual(out['reply'], service.REVISIT_TEXT)

    def test_similar_one_is_navigation(self):
        self.assertEqual(policy.intent_of('Дай ещё одну на эту же идею, только без ответа', '', True),
                         'find')


class OwnRevisionTests(_Base):
    def test_home_statement_has_fingerprint(self):
        from problems.models_platform import ChatTurn

        a = 'Спрос Q=100−P, предложение Q=P−20. Я получил P=50, проверь, пожалуйста.'
        self.home(a)
        row = ChatTurn.objects.filter(user=self.user).latest('pk')
        self.assertEqual(row.revision, service.own_revision(a))
        self.assertNotEqual(service.own_revision(a), service.own_revision(a + ' Налог 5.'))


class ChatRestoreTests(_Base):
    def test_interface_question_is_answered_without_model(self):
        r = self.home('Я положил в банк 1,18 и закрыл приложение. Как восстановить чат?')
        self.assertEqual(r.json()['reply'], service.CHAT_RESTORE_TEXT)
        self.assertEqual(self.seen, [])


class SpecificityTests(SimpleTestCase):
    """Общее слово («почему», «ВВП») не вытесняет карточку с длинным совпадением."""

    CARDS = [
        {'id': 'GEN1', 'title': 'Общая', 'signals': r'почему', 'probe': 'p', 'method': 'm'},
        {'id': 'GEN2', 'title': 'Общая 2', 'signals': r'\bввп\b', 'probe': 'p', 'method': 'm'},
        {'id': 'SPEC', 'title': 'Точная', 'probe': 'p', 'method': 'm',
         'signals': r'зарплат\w* зафиксирован\w* контракт\w*'},
    ]

    def run_on(self, cards):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'methods.jsonl'), 'w', encoding='utf-8') as fh:
                for c in cards:
                    fh.write(json.dumps(c, ensure_ascii=False) + '\n')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=d):
                evidence._CACHE.clear()
                got = [e['id'] for e in evidence.methods_for(
                    '', 'explain', message='Почему ВВП упал, если зарплата зафиксирована контрактом?')]
        evidence._CACHE.clear()
        return got

    def test_specific_first_and_order_free(self):
        self.assertEqual(self.run_on(self.CARDS)[0], 'm:SPEC')
        self.assertEqual(self.run_on(self.CARDS), self.run_on(list(reversed(self.CARDS))))


class CompareMetricsTests(TestCase):
    """Контроль без тега считается пустой выдачей; пустая база не выигрывает положительные."""

    def test_split_metrics(self):
        with tempfile.TemporaryDirectory() as d:
            kb = os.path.join(d, 'kb')
            os.makedirs(kb)
            with open(os.path.join(kb, 'methods.jsonl'), 'w', encoding='utf-8') as fh:
                fh.write(json.dumps({'id': 'A', 'tag_id': 7, 'signals': r'излом', 'probe': 'p',
                                     'method': 'm'}) + '\n')
                fh.write(json.dumps({'id': 'B', 'tag_id': 8, 'signals': r'погода', 'probe': 'p',
                                     'method': 'm'}) + '\n')
            tags = os.path.join(d, 'tags.jsonl')
            with open(tags, 'w', encoding='utf-8') as fh:
                fh.write(json.dumps({'id': 't7', 'tag_id': 7, 'name': 'Спрос с изломом'}) + '\n')
            phrases = os.path.join(d, 'p.jsonl')
            with open(phrases, 'w', encoding='utf-8') as fh:
                fh.write(json.dumps({'tag': 't7', 'text': 'где излом у суммы'}) + '\n')
                fh.write(json.dumps({'tag': None, 'text': 'когда регистрация'}) + '\n')
                # Ложная выдача на контроле: карточка про погоду на вопрос без темы.
                fh.write(json.dumps({'tag': None, 'text': 'какая погода на туре'}) + '\n')
            out = os.path.join(d, 'out')
            call_command('assistant_kb_compare', '--dir', 'empty=', '--dir', 'kb=' + kb,
                         '--tags', tags, '--phrases', phrases, '--out', out, stdout=StringIO())
            with open(os.path.join(out, 'summary.json'), encoding='utf-8') as fh:
                s = json.load(fh)
        evidence._CACHE.clear()
        self.assertEqual(s['kb']['positive_top2'], [1, 1])
        self.assertEqual(s['kb']['negative_empty'], [1, 2])
        self.assertEqual(s['kb']['coverage'], [2, 3])
        self.assertEqual(s['empty']['positive_top2'], [0, 1])


class DemoStubTests(_Base):
    """`ASSISTANT_DEMO_STUB=1` на площадке: режим и id карточек видны, модель не зовётся."""

    def test_stub_names_mode_and_never_claims_ai(self):
        from config.assistant_stub import reply

        payload = {'policy': {'mode': 'hint'}, 'context': {'statement': 'x', 'parts': []},
                   'history': [['q', 'Прежнее объяснение, перепроверь: y']],
                   'permitted_evidence': [{'id': 'm:R10_M02'}]}
        out = json.loads(reply([], json.dumps(payload)))
        self.assertTrue(out['reply'].startswith('[Заглушка, не ответ ИИ]'))
        # Диагностика отдельно от текста ученику (ревью 20.12.2026).
        self.assertIn('подсказка', out['diagnostic'])
        self.assertIn('m:R10_M02', out['diagnostic'])
        self.assertIn('фрагмент прежнего разбора', out['diagnostic'])
        self.assertNotRegex(out['reply'], r'\d')
        self.assertEqual(json.loads(reply([], 'не json'))['evidence_ids'], [])

    def _first_turn_key_zero(self, user):
        from problems.tests.factories import make_problem

        problem = make_problem('Найди излишек при цене 10.', answer='0')
        with override_settings(ASSISTANT_DEMO_STUB=True, AI_FAKE_REPLY=None):
            return service.turn(user, {'text': 'С чего начать?'}, 'card', problem=problem)

    def test_key_zero_first_turn_is_not_refused_for_student(self):
        out = self._first_turn_key_zero(self.user)
        self.assertNotEqual(out['mode'], 'fallback', out)
        self.assertTrue(out['reply'].startswith('[Заглушка, не ответ ИИ]'), out['reply'])
        self.assertNotIn('diagnostic', out)

    def test_staff_gets_diagnostic_in_envelope_only(self):
        self.user.is_staff = True
        self.user.save(update_fields=['is_staff'])
        out = self._first_turn_key_zero(self.user)
        self.assertNotEqual(out['mode'], 'fallback', out)
        self.assertIn('пар: 0', out['diagnostic'])
        self.assertNotIn('пар', out['reply'])

    def test_flag_alone_does_not_pick_fake_provider(self):
        from django.conf import settings as dj

        self.assertFalse(callable(getattr(dj, 'AI_FAKE_REPLY', None)) and
                         getattr(dj.AI_FAKE_REPLY, '__module__', '') == 'config.assistant_stub')
        with override_settings(ASSISTANT_DEMO_STUB=True, ASSISTANT_PROVIDER='glm',
                               AI_PLACEHOLDER=False):
            with mock.patch('catalog.assistant.service.core.run',
                            side_effect=service.core.AiUnavailable('нет', kind='no_key')):
                out = service.turn(self.user, {'text': 'С чего начать?'}, 'card',
                                   problem=self.problem)
        self.assertNotIn('Заглушка', out['reply'])
        self.assertNotIn('diagnostic', out)
