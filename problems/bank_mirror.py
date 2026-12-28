"""Банк площадки dev как на сайте: односторонняя копия прод → dev (ADR 0190).

Поверх движка `problems/bank_sync.py` (ADR 0107) здесь три добавки, которые
нужны только площадке:

* задачи, которых на dev нет, СОЗДАЮТСЯ с тем же номером;
* вместе с задачей едет её вектор: тексты станут теми же, значит и вектор тот же;
* задача, заведённая на самой площадке, не затирается чужой с тем же номером.
  «Та же задача» — это тот же номер и та же дата создания; если дата другая
  (олимпиады заливались на сайт и на dev порознь), то тот же текст или заголовок.

Чего на сайте нет, того копия не удаляет, а только считает. Людей в пакете нет:
таблицы берутся из `tables()`, владелец задачи не везётся, задачи с владельцем
не везутся вовсе.
"""
import json
from datetime import datetime
from pathlib import Path

from django.db import connection, transaction

from problems import bank_sync
from problems.models import Problem, Source

FILE = 'mirror.jsonl'
VECTOR = ('embedding', 'embedding_version', 'embedding_model_build',
          'embedding_source_hash', 'embedding_built_at')
#: С этого номера площадка заводит СВОИ задачи и источники: номера сайта до
#: него не дойдут, и новая задача сайта не встретит на dev чужую.
OWN_IDS_FROM = 10_000_000
#: Задач за один проход. У олимпиад рисунки лежат в базе, и 500 задач разом
#: занимали 878 МБ при пределе контейнера 900 (замер 28.12.2026).
BATCH = 50


def tables():
    """Таблицы, которые достаются из копии сайта. Больше не берётся ничего."""
    models = [Problem, *(ref.model for ref in bank_sync.REFS.values()),
              *(child.model for child in bank_sync.CHILDREN)]
    return sorted({model._meta.db_table for model in models})


def _dump(name, value):
    return bank_sync.dump(Problem._meta.get_field(name), value)


def _present(names):
    """Поля задачи, которые есть в базе: код площадки бывает новее сайта."""
    with connection.cursor() as cursor:
        have = {column.name for column in
                connection.introspection.get_table_description(cursor, Problem._meta.db_table)}
    return [name for name in names if name not in bank_sync.PROBLEM_FIELDS
            or Problem._meta.get_field(name).column in have]


# ── Копия сайта → пакет ──────────────────────────────────────────────────
def export(out):
    """Пакет всего банка. Возвращает (манифест, сколько задач с владельцем пропущено)."""
    names = _present(bank_sync.ALL_FIELDS)
    ids = list(Problem.objects.filter(owner_id__isnull=True).order_by('id').values_list('id', flat=True))
    owned = Problem.objects.filter(owner_id__isnull=False).count()
    manifest = bank_sync.export(ids, names, out, scope='bank', size=BATCH)
    path = Path(out) / FILE
    with path.open('w', encoding='utf-8', newline='\n') as fh:
        for chunk in bank_sync.chunks(ids):
            for row in Problem.objects.filter(id__in=chunk).order_by('id').values(
                    'id', 'created_at', 'content_hash', 'title', *VECTOR):
                line = {'id': row['id'], 'born': row['created_at'].isoformat(),
                        'hash': row['content_hash'], 'title': row['title'],
                        'vector': {name: _dump(name, row[name]) for name in VECTOR}}
                fh.write(json.dumps(line) + '\n')
    manifest['files'][FILE] = bank_sync._sha256(path)
    (Path(out) / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                             encoding='utf-8')
    return manifest, owned


# ── Пакет → площадка ─────────────────────────────────────────────────────
def _lines(package):
    with (Path(package) / FILE).open(encoding='utf-8') as fh:
        for raw in fh:
            yield json.loads(raw)


def compare(package):
    """Чем номера площадки расходятся с сайтом: `missing` и `adopted` — {id: дата
    создания на сайте}, `foreign` — [id], `extra` — сколько задач есть только на dev."""
    here = {pid: (_instant(born), digest, title) for pid, born, digest, title in
            Problem.objects.values_list('id', 'created_at', 'content_hash', 'title')}
    missing, adopted, foreign, seen = {}, {}, [], 0
    for line in _lines(package):
        pid, born = line['id'], datetime.fromisoformat(line['born'])
        if pid not in here:
            missing[pid] = born
            continue
        seen += 1
        mine, digest, title = here[pid]
        if mine == _instant(born):
            continue
        if (digest and digest == line['hash']) or (title and title == line['title']):
            adopted[pid] = born
        else:
            foreign.append(pid)
    return {'missing': missing, 'adopted': adopted, 'foreign': foreign, 'extra': len(here) - seen}


def _instant(moment):
    return int(moment.timestamp() * 1000)


def _create(package, missing):
    """Пустые строки задач и источников: наполняет их дальше обычный `bank_sync`."""
    refs = json.loads((Path(package) / 'refs.json').read_text(encoding='utf-8'))
    known = set(Source.objects.values_list('id', flat=True))
    fields = bank_sync.REFS['source'].fields
    Source.objects.bulk_create([Source(id=row['key'], **{name: row[name] for name in fields})
                                for row in refs.get('source', []) if row['key'] not in known])
    for chunk in bank_sync.chunks(missing):
        Problem.objects.bulk_create([Problem(id=pid, statement='') for pid in chunk])


def _set_born(born):
    """Дата создания как на сайте: Django при вставке ставит свою, а по ней узнаётся задача."""
    for chunk in bank_sync.chunks(born):
        Problem.objects.bulk_update([Problem(id=pid, created_at=born[pid]) for pid in chunk], ['created_at'])


def _vectors(package, skip, write):
    """Сколько векторов отличается; с `write` записывает их."""
    changed = 0

    def flush(lines):
        nonlocal changed
        have = Problem.objects.only(*VECTOR).in_bulk([line['id'] for line in lines])
        differ = []
        for line in lines:
            row = have.get(line['id'])
            if row is None or all(_dump(n, getattr(row, n)) == line['vector'][n] for n in VECTOR):
                continue
            for name in VECTOR:
                setattr(row, name, bank_sync.load(Problem._meta.get_field(name), line['vector'][name]))
            differ.append(row)
        changed += len(differ)
        if write and differ:
            Problem.objects.bulk_update(differ, VECTOR)

    batch = []
    for line in _lines(package):
        # Пустой вектор сайта не стирает посчитанный на площадке.
        if line['id'] in skip or not line['vector']['embedding']:
            continue
        batch.append(line)
        if len(batch) == bank_sync.CHUNK:
            flush(batch)
            batch = []
    if batch:
        flush(batch)
    return changed


def _own_ids():
    """Свои новые задачи и источники площадки — с дальних номеров (PostgreSQL)."""
    if connection.vendor != 'postgresql':
        return
    with connection.cursor() as cursor:
        for model in (Problem, Source):
            table = model._meta.db_table
            cursor.execute('SELECT pg_get_serial_sequence(%s, %s)', [table, 'id'])
            sequence = cursor.fetchone()[0]
            cursor.execute('SELECT setval(%s, GREATEST(nextval(%s), %s))',
                           [sequence, sequence, OWN_IDS_FROM])


def _light(plan):
    """План без текстов и рисунков: для отчёта нужны только номера и имена полей."""
    return {'refs': plan['refs'], 'skipped': plan['skipped'],
            'problems': [{'id': item['id'], 'new': dict.fromkeys(item['new'])} for item in plan['problems']],
            'children': {name: {kind: [{'problem': item['problem']} for item in items]
                                for kind, items in ops.items()} for name, ops in plan['children'].items()}}


def _add(total, plan):
    if total is None:
        return plan
    # Справочники сверяются при каждом куске, поэтому берутся один раз.
    total['problems'] += plan['problems']
    total['skipped'] += [row for row in plan['skipped'] if row not in total['skipped']]
    for name, ops in plan['children'].items():
        for kind, items in ops.items():
            total['children'][name][kind] += items
    return total


def run(package, snapshot, write=False):
    """Сверить (или записать одной транзакцией). Возвращает (план без текстов, числа).

    Идёт кусками: весь банк с рисунками не помещается в память контейнера площадки."""
    manifest = bank_sync.read_manifest(package)
    names = [name for name in bank_sync.ALL_FIELDS if name in manifest['fields']]
    total = None
    with transaction.atomic():
        found = compare(package)
        skip = set(found['foreign'])
        if write:
            _create(package, found['missing'])
            _set_born({**found['missing'], **found['adopted']})
        for batch in bank_sync.package_chunks(package, BATCH):
            plan = bank_sync.plan(package, names, [[line for line in batch if line['id'] not in skip]])
            if write and not bank_sync.is_empty(plan):
                bank_sync.execute(plan, names, package, snapshot)
            total = _add(total, _light(plan))
        vectors = _vectors(package, skip, write)
        if write:
            _own_ids()
    if total is None:
        raise ValueError('В пакете нет ни одной задачи: копия сайта пустая или прочитана не до конца.')
    return total, dict(found, package=manifest['problems'], created=len(found['missing']),
                       adopted=len(found['adopted']), vectors=vectors)
