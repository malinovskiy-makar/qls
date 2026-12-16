"""Перенос олимпиад по пакету площадки: `olympiads_transfer_import` (16.12.2026).

Пакет собирается здесь же из объектов базы (так, как его пишет
`export_package.py` из SQLite), затем «площадка» удаляется и пакет
заливается обратно — как на бой, где олимпиада и задача банка уже есть,
а комплектов, позиций и новых задач нет.
"""
import datetime
import decimal
import hashlib
import json
import os
import shutil
import tempfile

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from olympiads import transfer
from olympiads.models import (FactSource, OlympiadStage, OlympiadVariant,
                              OlympiadVariantFile, OlympiadVariantGrade,
                              OlympiadVariantItem)
from olympiads.tests import night_fixtures as nf
from problems.models import (Problem, ProblemFigure, ProblemPart, Source, SourceReference,
                             Tag, Topic)

NEW_ID = 900001
PDF = b'%PDF-1.4 test'
PNG = b'\x89PNG\r\n\x1a\nfigure'
SKIP = {'embedding', 'embedding_version', 'embedding_model_build',
        'embedding_source_hash', 'embedding_built_at', 'owner_id', 'duplicate_of_id'}


def row(obj, drop=()):
    """Строка как её отдаёт SQLite: JSON строкой, булево числом, даты текстом."""
    out = {}
    for f in obj._meta.concrete_fields:
        if f.attname in drop:
            continue
        v = getattr(obj, f.attname)
        if f.get_internal_type() == 'JSONField':
            v = json.dumps(v, ensure_ascii=False)
        elif isinstance(v, bool):
            v = int(v)
        elif isinstance(v, (datetime.date, datetime.datetime)):
            v = v.isoformat()
        elif isinstance(v, decimal.Decimal):
            v = str(v)
        elif hasattr(v, 'name') and f.get_internal_type() == 'FileField':
            v = v.name
        elif isinstance(v, (bytes, memoryview)):
            continue
        out[f.attname] = v
    return out


def write_jsonl(path, records):
    with open(path, 'w', encoding='utf-8') as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + '\n')


class TransferTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.media = os.path.join(self.tmp, 'storage')
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.pkg = os.path.join(self.tmp, 'pkg')
        os.makedirs(os.path.join(self.pkg, 'media', 'olympiads'))
        os.makedirs(os.path.join(self.pkg, 'figures'))

        self.olymp = nf.olympiad('vs')
        self.bank = nf.problem(statement='Задача банка')
        self.topic = Topic.objects.create(name='Макро', slug='makro')
        self.tag = Tag.objects.create(name='ввп', slug='vvp')
        # Источник задач уже есть на бою — под ДРУГИМ id, чем на площадке.
        self.source = Source.objects.create(name='ВсОШ — заключительный этап', kind='олимпиада')
        self._build_package()

    def _build_package(self):
        """Площадка: этап, источник, два комплекта (второй — повтор), PDF,
        новая скрытая задача с пунктом и рисунком пункта; потом её удаляем."""
        src = FactSource.objects.create(url='https://olimpiada.ru/x', title='Источник')
        stg = OlympiadStage.objects.create(olympiad=self.olymp, code='reg', name='Региональный',
                                           order=3, duration_minutes=180, source=src)
        main = OlympiadVariant.objects.create(olympiad=self.olymp, stage=stg, season='2025/26',
                                              year=2026, grade_raw='9', kit_key='k-main', source=src)
        dup = OlympiadVariant.objects.create(olympiad=self.olymp, stage=stg, season='2025/26',
                                             year=2026, grade_raw='9', kit_key='k-dup',
                                             duplicate_of=main, duplicate_kind='source')
        OlympiadVariantGrade.objects.create(variant=main, grade=9)
        sha = hashlib.sha256(PDF).hexdigest()
        vf = OlympiadVariantFile.objects.create(variant=main, kind='условия', sha256=sha,
                                                file='olympiads/t.pdf', size=len(PDF))
        with open(os.path.join(self.pkg, 'media', 'olympiads', 't.pdf'), 'wb') as fh:
            fh.write(PDF)
        new = Problem.objects.create(id=NEW_ID, title='Новая', statement='Новое условие',
                                     solution='Разбор жюри', status=Problem.Status.DRAFT,
                                     hidden_pending_review=True)
        new.topics.add(self.topic)
        new.tags.add(self.tag)
        part = ProblemPart.objects.create(problem=new, label='а', statement='Пункт а', order=1)
        fig = ProblemFigure.objects.create(problem=new, part=part, tikz_hash='ab' * 32,
                                           tikz_source='f.png', image_data=PNG,
                                           content_type='image/png')
        items = [
            OlympiadVariantItem.objects.create(variant=main, problem=new, number='1', order=1,
                                               ref_key='k-main:1', quality='flagged',
                                               quality_reasons=['причина']),
            OlympiadVariantItem.objects.create(variant=main, problem=self.bank, number='2',
                                               order=2, ref_key='k-main:2'),
        ]

        def stage_rec(s):
            r = row(s, drop=('id', 'olympiad_id', 'source_id'))
            r.update(olympiad='vs', source=row(src, drop=('id',)))
            return r

        variants = []
        for v in (main, dup):
            r = row(v, drop=('id', 'olympiad_id', 'stage_id', 'source_id', 'duplicate_of_id'))
            r.update(local_id=v.id, olympiad='vs', stage=stage_rec(stg),
                     source=row(src, drop=('id',)) if v.source_id else None,
                     duplicate_of=v.duplicate_of.kit_key if v.duplicate_of_id else None,
                     grades=sorted(v.grades.values_list('grade', flat=True)))
            variants.append(r)
        write_jsonl(os.path.join(self.pkg, 'variants.jsonl'), variants)
        frec = row(vf, drop=('id', 'variant_id'))
        frec['kit_key'] = 'k-main'
        write_jsonl(os.path.join(self.pkg, 'files.jsonl'), [frec])
        irecs = []
        for it in items:
            r = row(it, drop=('id', 'variant_id'))
            r['kit_key'] = 'k-main'
            irecs.append(r)
        write_jsonl(os.path.join(self.pkg, 'items.jsonl'), irecs)
        prec = row(new, drop=SKIP)
        prec['parts'] = [row(part, drop=('problem_id',))]
        # id площадки нарочно не совпадают с боем: сопоставление — по имени и коду.
        prec['sourcerefs'] = [{'source_id': 7001, 'stage': 'заключительный', 'grade': '9',
                               'problem_number': '1', 'page': '5', 'url': '', 'note': ''},
                              {'source_id': 7002, 'stage': '', 'grade': '', 'problem_number': '',
                               'page': '', 'url': '', 'note': ''}]
        prec['topics'] = [self.topic.id + 500]
        prec['tags'] = [self.tag.id + 500]
        with open(os.path.join(self.pkg, 'taxonomy.json'), 'w', encoding='utf-8') as fh:
            json.dump({'sources': {
                '7001': {'name': self.source.name, 'author': '', 'year': None, 'kind': 'олимпиада'},
                '7002': {'name': 'МОШ — официальные материалы', 'author': '', 'year': None,
                         'kind': 'олимпиада'}},
                'topics': {str(self.topic.id + 500): {'name': 'Макро', 'slug': 'makro'}},
                'tags': {str(self.tag.id + 500): {'name': 'ввп', 'slug': 'vvp'}}},
                fh, ensure_ascii=False)
        write_jsonl(os.path.join(self.pkg, 'problems.jsonl'), [prec])
        with open(os.path.join(self.pkg, 'figures', '1.bin'), 'wb') as fh:
            fh.write(PNG)
        grec = row(fig, drop=('id',))
        grec.update(local_id=fig.id, data_file='figures/1.bin',
                    sha256=hashlib.sha256(PNG).hexdigest())
        write_jsonl(os.path.join(self.pkg, 'figures.jsonl'), [grec])
        with open(os.path.join(self.pkg, 'linked.json'), 'w', encoding='utf-8') as fh:
            json.dump({str(self.bank.id): transfer.fingerprint(self.bank)}, fh)
        with open(os.path.join(self.pkg, 'manifest.json'), 'w', encoding='utf-8') as fh:
            json.dump({'format': 'olympiads-transfer-1'}, fh)

        # «бой»: ни комплектов, ни этапа, ни источника, ни новой задачи
        OlympiadVariantItem.objects.all().delete()
        OlympiadVariant.objects.all().delete()
        OlympiadStage.objects.all().delete()
        FactSource.objects.all().delete()
        Problem.objects.filter(id=NEW_ID).delete()

    def run_import(self, *args):
        call_command('olympiads_transfer_import', self.pkg, *args, stdout=open(os.devnull, 'w'))

    def test_dry_run_writes_nothing(self):
        self.run_import()
        self.assertFalse(OlympiadVariant.objects.exists())
        self.assertFalse(Problem.objects.filter(id=NEW_ID).exists())

    def test_apply(self):
        self.run_import('--apply')
        main = OlympiadVariant.objects.get(kit_key='k-main')
        dup = OlympiadVariant.objects.get(kit_key='k-dup')
        self.assertEqual(dup.duplicate_of_id, main.id)
        self.assertIsNone(main.duplicate_of_id)
        self.assertEqual(main.stage.code, 'reg')
        self.assertEqual(main.stage.source.url, 'https://olimpiada.ru/x')
        self.assertEqual(main.source.url, 'https://olimpiada.ru/x')
        self.assertEqual(list(main.grades.values_list('grade', flat=True)), [9])

        new = Problem.objects.get(id=NEW_ID)
        self.assertEqual(new.status, Problem.Status.DRAFT)
        self.assertTrue(new.hidden_pending_review)
        self.assertEqual(list(new.topics.all()), [self.topic])
        self.assertEqual(list(new.tags.all()), [self.tag])
        part = new.parts.get()
        fig = new.figures.get()
        self.assertEqual(fig.part_id, part.id)        # рисунок пункта нашёл пункт
        self.assertEqual(bytes(fig.image_data), PNG)

        items = {i.ref_key: i for i in OlympiadVariantItem.objects.all()}
        self.assertEqual(items['k-main:1'].problem_id, NEW_ID)
        self.assertEqual(items['k-main:1'].quality_reasons, ['причина'])
        self.assertEqual(items['k-main:2'].problem_id, self.bank.id)

        vf = main.files.get()
        with vf.file.open('rb') as fh:
            self.assertEqual(fh.read(), PDF)

    def test_second_run_needs_rerun_and_is_idempotent(self):
        self.run_import('--apply')
        with self.assertRaisesMessage(CommandError, '--rerun'):
            self.run_import('--apply')
        self.run_import('--apply', '--rerun')
        self.assertEqual(OlympiadVariant.objects.count(), 2)
        self.assertEqual(OlympiadVariantItem.objects.count(), 2)
        self.assertEqual(ProblemPart.objects.filter(problem_id=NEW_ID).count(), 1)
        self.assertEqual(ProblemFigure.objects.filter(problem_id=NEW_ID).count(), 1)
        self.assertEqual(OlympiadVariantFile.objects.count(), 1)

    def test_taken_id_of_bank_problem_is_refused(self):
        Problem.objects.create(id=NEW_ID, title='Чужая', statement='Опубликованная',
                               status=Problem.Status.PUBLISHED)
        with self.assertRaisesMessage(CommandError, 'не скрытые черновики'):
            self.run_import('--apply', '--rerun')
        self.assertEqual(Problem.objects.get(id=NEW_ID).statement, 'Опубликованная')

    def test_missing_bank_problem_is_refused(self):
        OlympiadVariantItem.objects.all().delete()
        Problem.objects.filter(id=self.bank.id).delete()
        with self.assertRaisesMessage(CommandError, 'нет 1 задач банка'):
            self.run_import('--apply')
        self.assertFalse(OlympiadVariant.objects.exists())

    def test_sources_topics_tags_matched_by_name_not_id(self):
        """Репетиция 16.12: 485 ссылок на источник терялись, а совпавший id
        увёл бы ссылку к чужому источнику. Теперь — по имени; нет — заводим."""
        self.run_import('--apply')
        refs = {r.note or r.stage: r.source for r in
                SourceReference.objects.filter(problem_id=NEW_ID)}
        self.assertEqual(refs['заключительный'], self.source)
        created = Source.objects.get(name='МОШ — официальные материалы')
        self.assertEqual(refs[''], created)
        new = Problem.objects.get(id=NEW_ID)
        self.assertEqual(list(new.topics.all()), [self.topic])
        self.assertEqual(list(new.tags.all()), [self.tag])

    def test_too_long_field_stops_dry_run(self):
        """PostgreSQL роняет запись на поле длиннее предела, SQLite — нет."""
        path = os.path.join(self.pkg, 'problems.jsonl')
        recs = list(transfer.read_jsonl(self.pkg, 'problems.jsonl'))
        recs[0]['sourcerefs'][0]['page'] = '1, ' * 30
        write_jsonl(path, recs)
        with self.assertRaisesMessage(CommandError, 'длиннее предела'):
            self.run_import()
        self.assertFalse(OlympiadVariant.objects.exists())

    def test_package_without_taxonomy_is_refused(self):
        os.remove(os.path.join(self.pkg, 'taxonomy.json'))
        with self.assertRaisesMessage(CommandError, 'taxonomy.json'):
            self.run_import()
