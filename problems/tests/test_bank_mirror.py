"""Банк площадки dev как на сайте (ADR 0190).

«Сайт» и «площадка» здесь одна тестовая база: пакет снят с правильного
состояния, потом база портится так, как расходится площадка.
"""
import json
import shutil
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

import numpy as np
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from problems import bank_mirror, bank_sync
from problems.models import Problem, ProblemPart, Source, Tag, User
from problems.tests.factories import link_source, make_problem, make_source, make_topic


@override_settings(SITE_ENV='dev')
class BankMirrorTests(TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # Счётчик номеров PostgreSQL откатом теста не возвращается: с настоящим порогом номера от десяти миллионов
        # достались бы всем следующим тестам процесса.
        near = mock.patch.object(bank_mirror, 'OWN_IDS_FROM', 1)
        near.start()
        self.addCleanup(near.stop)
        self.source = make_source('Сборник')
        topic = make_topic('Монополия', is_canonical=True)
        tag = Tag.objects.create(name='монопсония', slug='mps', kind='canonical')
        self.vector = np.ones(1024, dtype=np.float32).tobytes()
        self.problems = []
        for i in range(3):
            p = make_problem(statement='Условие %d' % i, title='Задача %d' % i, answer=str(i),
                             embedding=self.vector, embedding_version=2, embedding_source_hash='h%d' % i)
            p.topics.add(topic)
            p.tags.add(tag)
            ProblemPart.objects.create(problem=p, label='а', order=0, statement='Найдите Q', answer='1')
            link_source(p, self.source, url='https://example.org/%d' % i)
            self.problems.append(p)
        owner = User.objects.create_user('private-teacher')
        self.owned = make_problem(statement='Личная задача преподавателя', owner=owner)
        self.package = self.tmp / 'bank'
        call_command('bank_mirror', '--export', str(self.package), stdout=StringIO())

    def state(self, pids):
        rows = list(bank_sync.collect(pids, list(bank_sync.ALL_FIELDS), bank_sync.ref_maps()))
        extra = Problem.objects.filter(id__in=pids).order_by('id').values_list(
            'id', 'created_at', *bank_mirror.VECTOR)
        return [bank_sync.package_line(row) for row in rows], [
            [bytes(v) if isinstance(v, memoryview) else v for v in row] for row in extra]

    def mirror(self, *args):
        out = StringIO()
        call_command('bank_mirror', '--package', str(self.package), *args, stdout=out)
        return out.getvalue()

    def test_owned_problem_and_people_stay_on_the_site(self):
        text = ''.join(p.read_text(encoding='utf-8') for p in self.package.iterdir())
        self.assertNotIn('Личная задача', text)
        self.assertNotIn('private-teacher', text)
        self.assertNotIn('"owner', text)
        self.assertFalse([t for t in bank_mirror.tables() if 'user' in t or 'attempt' in t or 'chat' in t])

    def test_mirror_restores_changed_and_deleted_problems_with_vectors(self):
        first, second, third = [p.id for p in self.problems]
        before = self.state([first, second, third])
        Problem.objects.filter(id=first).update(title='Старый заголовок', embedding=None, embedding_source_hash='')
        self.problems[1].tags.clear()
        self.problems[2].delete()
        plan = self.mirror()
        self.assertIn('новых для dev: 1', plan)
        self.assertFalse(Problem.objects.filter(id=third).exists())
        self.mirror('--apply')
        self.assertEqual(self.state([first, second, third]), before)
        self.assertIn('Изменений нет.', self.mirror('--apply'))

    def test_missing_source_is_created(self):
        Problem.objects.filter(id__in=[p.id for p in self.problems]).delete()
        Source.objects.filter(id=self.source.id).delete()
        self.mirror('--apply')
        self.assertEqual(Source.objects.get(id=self.source.id).name, 'Сборник')
        self.assertEqual(self.problems[1].source_references.count(), 1)

    def test_problem_born_on_dev_is_never_touched(self):
        pid = self.problems[0].id
        Problem.objects.filter(id=pid).update(statement='Олимпиадная задача dev', title='Своя', content_hash='own', embedding=None,
                                              created_at=timezone.now() + timedelta(hours=1))
        only_dev = make_problem(statement='Ещё одна задача dev')
        out = self.mirror('--apply')
        self.assertIn('не тронуты: 1 (%d)' % pid, out)
        kept = Problem.objects.get(id=pid)
        self.assertEqual((kept.statement, kept.embedding), ('Олимпиадная задача dev', None))
        self.assertTrue(Problem.objects.filter(id=only_dev.id).exists())
        self.assertGreaterEqual(make_problem(statement='Новая').id, only_dev.id)

    def test_same_text_loaded_separately_is_the_same_problem(self):
        """Олимпиады заливались на сайт и на dev порознь: номера одни, даты создания разные."""
        pid = self.problems[0].id
        born = Problem.objects.get(id=pid).created_at
        Problem.objects.filter(id=pid).update(created_at=born + timedelta(days=2), answer='старый ответ')
        self.assertIn('узнаны по тексту: 1', self.mirror('--apply'))
        self.assertEqual(Problem.objects.values_list('created_at', 'answer').get(id=pid), (born, '0'))

    def test_empty_site_vector_does_not_erase_dev_vector(self):
        path = self.package / bank_mirror.FILE
        lines = [json.loads(raw) for raw in path.read_text(encoding='utf-8').splitlines()]
        for line in lines:
            line['vector']['embedding'] = None
        path.write_text('\n'.join(map(json.dumps, lines)), encoding='utf-8')
        manifest = json.loads((self.package / 'manifest.json').read_text(encoding='utf-8'))
        del manifest['files'][bank_mirror.FILE]
        (self.package / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        self.mirror('--apply')
        self.assertEqual(bytes(Problem.objects.get(id=self.problems[0].id).embedding), self.vector)

    @override_settings(SITE_ENV='prod')
    def test_never_writes_outside_dev(self):
        with self.assertRaises(CommandError):
            self.mirror('--apply')
        self.assertIn('ничего не записано', self.mirror())
