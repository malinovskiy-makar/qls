"""Перенос данных олимпиад из пакета площадки в боевую базу (16.12.2026).

Пакет собирает `claude/release_olymp_20261204/tools/export_package.py` из
базы площадки (SQLite). Здесь — его заливка в базу сайта, команда
`manage.py olympiads_transfer_import <пакет> [--apply] [--rerun]`.

Как сопоставляется:
- олимпиада — по `slug` (на бою она обязана уже быть, новых не заводим);
- этап — по (олимпиада, `code`), нет — заводится;
- источник фактов — по `url`, нет — заводится;
- комплект — по `kit_key`; id на бою свой;
- позиция — по `ref_key`; id на бою свой;
- новая задача олимпиады — ПОД ТЕМ ЖЕ id, что на площадке. Поэтому первый
  перенос требует, чтобы эти id на бою были свободны (проверяет зонд и здесь
  проверка повторяется). Повторный перенос (`--rerun`) переписывает только
  задачи, которые и на бою — скрытые черновики олимпиад;
- задача банка, на которую ссылается позиция, — по id; отпечаток текста
  сверяется, расхождение попадает в отчёт;
- пункты, рисунки и ссылки на источник новой задачи пересоздаются целиком.

Всё — одной транзакцией; любая ошибка откатывает перенос целиком. Счётчик
каталога обязан не сдвинуться: все новые задачи скрыты.
"""
import hashlib
import json
import os

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection, transaction


class TransferError(Exception):
    pass


def read_jsonl(root, name):
    path = os.path.join(root, name)
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def fingerprint(problem):
    text = '\x1f'.join([problem.statement or '', problem.answer or '', problem.solution or ''])
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def _convert(model, data, skip=()):
    """Поля строки SQLite → значения полей модели (по attname)."""
    out = {}
    for field in model._meta.concrete_fields:
        name = field.attname
        if name in skip or name == 'id' or name not in data:
            continue
        value = data[name]
        if value is not None:
            internal = field.get_internal_type()
            if internal == 'JSONField' and isinstance(value, str):
                value = json.loads(value)
            elif internal == 'BooleanField':
                value = bool(value)
            else:
                value = field.to_python(value)
        out[name] = value
    return out


class Report:
    def __init__(self):
        self.counts = {}
        self.lists = {}

    def add(self, key, n=1):
        self.counts[key] = self.counts.get(key, 0) + n

    def note(self, key, value):
        self.lists.setdefault(key, []).append(value)


def plan_and_apply(root, *, apply, rerun, report):
    """Проверить пакет против базы и (при apply) записать. Возвращает report."""
    from problems.models import (Problem, ProblemFigure, ProblemPart, SourceReference,
                                 Tag, Topic)

    from olympiads.models import (FactSource, Olympiad, OlympiadStage, OlympiadVariant,
                                  OlympiadVariantFile, OlympiadVariantGrade,
                                  OlympiadVariantItem, TrainingDraft)

    with open(os.path.join(root, 'manifest.json'), encoding='utf-8') as fh:
        manifest = json.load(fh)
    if manifest.get('format') != 'olympiads-transfer-1':
        raise TransferError('Неизвестный формат пакета: %r' % manifest.get('format'))

    variants = list(read_jsonl(root, 'variants.jsonl'))
    files = list(read_jsonl(root, 'files.jsonl'))
    items = list(read_jsonl(root, 'items.jsonl'))
    problems = list(read_jsonl(root, 'problems.jsonl'))
    figures = list(read_jsonl(root, 'figures.jsonl'))
    with open(os.path.join(root, 'linked.json'), encoding='utf-8') as fh:
        linked = {int(k): v for k, v in json.load(fh).items()}

    # ── проверки до записи ───────────────────────────────────────────────
    slugs = {v['olympiad'] for v in variants} | {
        v['stage']['olympiad'] for v in variants if v['stage']}
    olymp = dict(Olympiad.objects.filter(slug__in=slugs).values_list('slug', 'id'))
    missing = sorted(slugs - set(olymp))
    if missing:
        raise TransferError('На бою нет олимпиад: %s' % ', '.join(missing))

    new_ids = [p['id'] for p in problems]
    existing = Problem.objects.filter(id__in=new_ids)
    if existing.exists():
        if not rerun:
            raise TransferError(
                'Id новых задач уже заняты на бою (%d шт., первый %d). Первый перенос '
                'требует свободных id; повторный — флаг --rerun.'
                % (existing.count(), existing.order_by('id').first().id))
        foreign = existing.exclude(status=Problem.Status.DRAFT, hidden_pending_review=True)
        if foreign.exists():
            raise TransferError(
                'Повторный перенос: %d задач с этими id на бою — не скрытые черновики '
                'олимпиад (первая %d). Не переписываю.'
                % (foreign.count(), foreign.order_by('id').first().id))
    open_ones = [p['id'] for p in problems
                 if p.get('status') != Problem.Status.DRAFT or not p.get('hidden_pending_review')]
    if open_ones:
        raise TransferError('В пакете %d новых задач не «скрытый черновик» (первая %d) — '
                            'каталог сдвинулся бы.' % (len(open_ones), open_ones[0]))
    report.add('задач новых в пакете', len(new_ids))
    report.add('задач уже на бою (повтор)', existing.count())

    bank = {p.id: p for p in Problem.objects.filter(id__in=list(linked)).only(
        'id', 'statement', 'answer', 'solution')}
    lost = sorted(set(linked) - set(bank))
    if lost:
        raise TransferError('На бою нет %d задач банка, на которые ссылаются позиции: %s…'
                            % (len(lost), lost[:10]))
    for pid, fp in linked.items():
        if fingerprint(bank[pid]) != fp:
            report.note('задачи банка с другим текстом на бою', pid)
    report.add('задач банка по ссылке', len(linked))

    # Источники, темы и метки — по ИМЕНИ из taxonomy.json (16.12): один и тот же
    # id на площадке и на бою может означать разное, и ссылка молча ушла бы не туда.
    from problems.models import Source
    tax_path = os.path.join(root, 'taxonomy.json')
    if not os.path.exists(tax_path):
        raise TransferError('В пакете нет taxonomy.json — пакет старого сборщика, пересобрать.')
    with open(tax_path, encoding='utf-8') as fh:
        taxonomy = json.load(fh)
    source_map, source_new = {}, {}
    for key, rec in taxonomy.get('sources', {}).items():
        found = (Source.objects.filter(name=rec['name'], year=rec.get('year'))
                 .order_by('id').values_list('id', flat=True).first())
        if found:
            source_map[int(key)] = found
        else:
            source_new[int(key)] = rec
    report.add('источников задач найдено на бою', len(source_map))
    report.add('источников задач будет заведено', len(source_new))
    topic_map = _by_name(Topic, taxonomy.get('topics', {}))
    tag_map = _by_name(Tag, taxonomy.get('tags', {}))

    long_rows = []
    for model, recs, skip in (
            (OlympiadVariant, variants, ('olympiad_id', 'stage_id', 'source_id', 'duplicate_of_id')),
            (OlympiadVariantFile, files, ('variant_id',)),
            (OlympiadVariantItem, items, ('variant_id',)),
            (Problem, problems, ('owner_id', 'duplicate_of_id')),
            (ProblemPart, [x for p in problems for x in p['parts']], ('problem_id',)),
            (SourceReference, [x for p in problems for x in p['sourcerefs']], ('problem_id',))):
        for rec in recs:
            for name, length, limit in _too_long(model, rec, skip):
                long_rows.append('%s.%s = %d > %d (%s)' % (
                    model.__name__, name, length, limit,
                    rec.get('ref_key') or rec.get('kit_key') or rec.get('id') or '?'))
    if long_rows:
        raise TransferError('Поля длиннее предела базы: %d шт. Первые: %s'
                            % (len(long_rows), '; '.join(long_rows[:5])))

    kits = {v['kit_key'] for v in variants}
    stray = sorted({r['kit_key'] for r in files + items} - kits)
    if stray:
        raise TransferError('Файлы или позиции ссылаются на комплекты не из пакета: %s' % stray[:5])

    for f in files:
        if f['file'] and not os.path.exists(os.path.join(root, 'media', f['file'])):
            raise TransferError('В пакете нет PDF: %s' % f['file'])

    catalog_before = _catalog_count()
    if not apply:
        report.add('комплектов в пакете', len(variants))
        report.add('позиций в пакете', len(items))
        report.add('PDF в пакете', len(files))
        report.add('рисунков в пакете', len(figures))
        return report

    with transaction.atomic():
        for key, rec in source_new.items():
            source_map[key] = Source.objects.create(
                name=rec['name'], author=rec.get('author') or '', year=rec.get('year'),
                kind=rec.get('kind') or '').id
            report.add('источников задач заведено')
        # ── этапы и источники ────────────────────────────────────────────
        source_cache = {}

        def fact_source(rec):
            if not rec:
                return None
            if rec['url'] not in source_cache:
                obj = FactSource.objects.filter(url=rec['url']).first()
                if obj is None:
                    obj = FactSource.objects.create(**_convert(FactSource, rec))
                    report.add('источников фактов заведено')
                source_cache[rec['url']] = obj.id
            return source_cache[rec['url']]

        stage_cache = {}

        def stage(rec):
            if not rec:
                return None
            key = (rec['olympiad'], rec['code'])
            if key not in stage_cache:
                obj = OlympiadStage.objects.filter(olympiad_id=olymp[rec['olympiad']],
                                                   code=rec['code']).first()
                if obj is None:
                    src = rec.get('source')
                    if isinstance(src, str):        # старый пакет: только адрес
                        src = {'url': src}
                    data = _convert(OlympiadStage, rec, skip=('olympiad_id', 'source_id'))
                    obj = OlympiadStage.objects.create(olympiad_id=olymp[rec['olympiad']],
                                                       source_id=fact_source(src), **data)
                    report.add('этапов заведено')
                stage_cache[key] = obj.id
            return stage_cache[key]

        # ── комплекты ────────────────────────────────────────────────────
        by_kit = {v.kit_key: v for v in OlympiadVariant.objects.exclude(kit_key='')}
        kit_id = {}
        for v in variants:
            data = _convert(OlympiadVariant, v, skip=(
                'olympiad_id', 'stage_id', 'source_id', 'duplicate_of_id'))
            data.update(olympiad_id=olymp[v['olympiad']], stage_id=stage(v['stage']),
                        source_id=fact_source(v['source']))
            obj = by_kit.get(v['kit_key'])
            if obj is None:
                obj = OlympiadVariant.objects.create(**data)
                report.add('комплектов заведено')
            else:
                for k, val in data.items():
                    setattr(obj, k, val)
                obj.save()
                report.add('комплектов обновлено')
            kit_id[v['kit_key']] = obj.id
            OlympiadVariantGrade.objects.filter(variant_id=obj.id).exclude(
                grade__in=v['grades']).delete()
            have = set(OlympiadVariantGrade.objects.filter(variant_id=obj.id).values_list(
                'grade', flat=True))
            OlympiadVariantGrade.objects.bulk_create([
                OlympiadVariantGrade(variant_id=obj.id, grade=g)
                for g in v['grades'] if g not in have])
        for v in variants:
            dup = kit_id.get(v['duplicate_of']) if v['duplicate_of'] else None
            OlympiadVariant.objects.filter(id=kit_id[v['kit_key']]).update(duplicate_of_id=dup)

        # ── PDF ──────────────────────────────────────────────────────────
        for f in files:
            vid = kit_id[f['kit_key']]
            data = _convert(OlympiadVariantFile, f, skip=('variant_id',))
            name = f['file']
            if name:
                src = os.path.join(root, 'media', name)
                size = os.path.getsize(src)
                if not (default_storage.exists(name) and default_storage.size(name) == size):
                    with open(src, 'rb') as fh:
                        saved = default_storage.save(name, ContentFile(fh.read()))
                    if saved != name:
                        raise TransferError('Хранилище переименовало файл: %s → %s' % (name, saved))
                    report.add('PDF скопировано')
            OlympiadVariantFile.objects.update_or_create(
                variant_id=vid, sha256=f['sha256'], defaults=data)
            report.add('PDF записей')

        # ── новые задачи (id сохраняются) ────────────────────────────────
        part_ids = list(ProblemPart.objects.filter(problem_id__in=new_ids).values_list('id', flat=True))
        if TrainingDraft.objects.filter(part_id__in=part_ids).exists():
            raise TransferError('На пункты переносимых задач уже ссылаются черновики учеников — '
                                'пересоздавать пункты нельзя. Нужен отдельный разбор.')
        ProblemPart.objects.filter(problem_id__in=new_ids).delete()
        ProblemFigure.objects.filter(problem_id__in=new_ids).delete()
        SourceReference.objects.filter(problem_id__in=new_ids).delete()

        objs = []
        for p in problems:
            data = _convert(Problem, p, skip=('owner_id', 'duplicate_of_id'))
            objs.append(Problem(id=p['id'], **data))
        update_fields = [f.attname for f in Problem._meta.concrete_fields
                         if f.attname in objs[0].__dict__ and f.attname != 'id'] if objs else []
        for start in range(0, len(objs), 500):
            Problem.objects.bulk_create(objs[start:start + 500], update_conflicts=True,
                                        unique_fields=['id'], update_fields=update_fields)
        report.add('задач записано', len(objs))

        parts, part_local, refs = [], [], []
        for p in problems:
            for part in p['parts']:
                parts.append(ProblemPart(problem_id=p['id'], **_convert(
                    ProblemPart, part, skip=('problem_id',))))
                part_local.append(part['id'])
            for r in p['sourcerefs']:
                data = _convert(SourceReference, r, skip=('problem_id',))
                if r['source_id']:
                    if r['source_id'] not in source_map:
                        raise TransferError('Источник %s задачи %d не описан в taxonomy.json'
                                            % (r['source_id'], p['id']))
                    data['source_id'] = source_map[r['source_id']]
                refs.append(SourceReference(problem_id=p['id'], **data))
        ProblemPart.objects.bulk_create(parts, batch_size=1000)
        # id пунктов на бою свои: рисунок пункта находит его по старому id площадки
        part_map = {old: obj.pk for old, obj in zip(part_local, parts)}
        if any(pk is None for pk in part_map.values()):
            raise TransferError('База не вернула id новых пунктов — рисунки не привязать.')
        SourceReference.objects.bulk_create(refs, batch_size=1000)
        report.add('пунктов записано', len(parts))
        report.add('ссылок на источник записано', len(refs))

        Topics = Problem.topics.through
        Tags = Problem.tags.through
        Topics.objects.filter(problem_id__in=new_ids).delete()
        Tags.objects.filter(problem_id__in=new_ids).delete()
        Topics.objects.bulk_create([Topics(problem_id=p['id'], topic_id=topic_map[t])
                                    for p in problems for t in p['topics'] if t in topic_map],
                                   batch_size=1000)
        Tags.objects.bulk_create([Tags(problem_id=p['id'], tag_id=tag_map[t]) for p in problems
                                  for t in p['tags'] if t in tag_map], batch_size=1000)
        dropped = sum(1 for p in problems for t in p['topics'] if t not in topic_map) + sum(
            1 for p in problems for t in p['tags'] if t not in tag_map)
        if dropped:
            report.add('тем и меток без пары на бою (пропущено)', dropped)

        for f in figures:
            data = b''
            if f['data_file']:
                with open(os.path.join(root, f['data_file']), 'rb') as fh:
                    data = fh.read()
                if hashlib.sha256(data).hexdigest() != f['sha256']:
                    raise TransferError('Рисунок %s повреждён в пакете' % f['data_file'])
            row = _convert(ProblemFigure, f, skip=('image_data', 'part_id'))
            part_id = None
            if f.get('part_id'):
                if f['part_id'] not in part_map:
                    raise TransferError('Рисунок %s ссылается на пункт %s не своей задачи'
                                        % (f['local_id'], f['part_id']))
                part_id = part_map[f['part_id']]
            ProblemFigure.objects.create(image_data=data, part_id=part_id, **row)
        report.add('рисунков записано', len(figures))

        # ── позиции ──────────────────────────────────────────────────────
        item_objs = []
        for it in items:
            data = _convert(OlympiadVariantItem, it, skip=('variant_id',))
            item_objs.append(OlympiadVariantItem(variant_id=kit_id[it['kit_key']], **data))
        upd = [f.attname for f in OlympiadVariantItem._meta.concrete_fields
               if f.attname not in ('id', 'ref_key', 'created_at')]
        for start in range(0, len(item_objs), 500):
            OlympiadVariantItem.objects.bulk_create(
                item_objs[start:start + 500], update_conflicts=True,
                unique_fields=['ref_key'], update_fields=upd)
        report.add('позиций записано', len(item_objs))

        _reset_sequences([Problem])
        after = _catalog_count()
        if after != catalog_before:
            raise TransferError('Сдвинулся счётчик каталога: %s → %s. Откат.'
                                % (catalog_before, after))
    return report


def _by_name(model, recs):
    """id площадки → id боя для тем и меток: сначала по коду (slug), затем по имени."""
    out = {}
    for key, rec in recs.items():
        found = None
        if rec.get('slug'):
            found = model.objects.filter(slug=rec['slug']).values_list('id', flat=True).first()
        if found is None:
            found = (model.objects.filter(name=rec['name']).order_by('id')
                     .values_list('id', flat=True).first())
        if found is not None:
            out[int(key)] = found
    return out


def _too_long(model, rec, skip=()):
    """Строковые поля длиннее предела модели: [(поле, длина, предел)].

    Репетиция на PostgreSQL 16.12: SQLite площадки длину не проверяет, а PG
    роняет запись на первом же длинном значении. Ловим в СУХОМ прогоне."""
    data = _convert(model, rec, skip=skip)
    out = []
    for field in model._meta.concrete_fields:
        limit = getattr(field, 'max_length', None)
        value = data.get(field.attname)
        if limit and isinstance(value, str) and len(value) > limit:
            out.append((field.attname, len(value), limit))
    return out


def _catalog_count():
    from olympiads import tasks_import as ti
    return ti.catalog_counts()


def _reset_sequences(models):
    if connection.vendor != 'postgresql':
        return
    from django.core.management.color import no_style
    with connection.cursor() as cur:
        for sql in connection.ops.sequence_reset_sql(no_style(), models):
            cur.execute(sql)
