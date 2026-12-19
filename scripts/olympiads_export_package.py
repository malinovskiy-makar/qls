"""Пакет переноса олимпиад с площадки (SQLite) на бой (16.12.2026). ТОЛЬКО ЧИТАЕТ базу.

Работает без Django и без окружения проекта: нужен только python3. Так его можно
запустить на любой машине, где лежит база площадки.

    python3 -I export_package.py --db <база.sqlite3> --media <папка media> --out <папка пакета> \
        [--bank-max 53708]

Что попадает в пакет (раскладка — в README пакета, который пишет скрипт):
- комплекты всех олимпиад (`variants.jsonl`) с классами, этапами (по коду),
  источниками фактов (по адресу) и ссылкой «повтор чего» (по kit_key);
- PDF комплектов (`files.jsonl` + `media/…`), сверенные по sha256;
- позиции комплектов (`items.jsonl`);
- новые скрытые задачи (`problems.jsonl`, id > --bank-max и есть в позициях):
  все поля, кроме эмбеддинга, пункты, ссылки на источник, темы, метки;
  рисунки — `figures.jsonl` + `figures/<id>.bin`;
- источники, темы и метки новых задач с именами (`taxonomy.json`): импорт
  сопоставляет их с боем по имени, а не по id;
- отпечатки задач банка, на которые ссылаются позиции (`linked.json`):
  импорт сверит их с боем.

Попытки, черновики, загрузки и проверки площадки (данные тестовых учеников)
в пакет НЕ попадают.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import sys

SKIP_PROBLEM = {'embedding', 'embedding_version', 'embedding_model_build',
                'embedding_source_hash', 'embedding_built_at', 'owner_id', 'duplicate_of_id'}


def rows(c, sql, args=()):
    cur = c.execute(sql, args)
    names = [d[0] for d in cur.description]
    for r in cur:
        yield dict(zip(names, r))


def fingerprint(statement, answer, solution):
    text = '\x1f'.join([statement or '', answer or '', solution or ''])
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


class Writer:
    def __init__(self, out):
        self.out = out
        self.counts = {}

    def jsonl(self, name, records):
        n = 0
        with open(os.path.join(self.out, name), 'w', encoding='utf-8') as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False, default=str) + '\n')
                n += 1
        self.counts[name] = n
        return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True)
    ap.add_argument('--media', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--resume', action='store_true',
                    help='Дописать в непустую папку: уже скопированные файлы того же '
                         'размера не копируются заново.')
    ap.add_argument('--bank-max', type=int, default=53708,
                    help='Последний id задачи основного банка: выше — задачи олимпиад.')
    a = ap.parse_args()
    if os.path.exists(a.out) and os.listdir(a.out) and not a.resume:
        sys.exit('Папка пакета не пуста: %s' % a.out)
    os.makedirs(os.path.join(a.out, 'figures'), exist_ok=True)
    c = sqlite3.connect('file:%s?mode=ro' % a.db, uri=True)
    w = Writer(a.out)
    problems_log = []

    olymp = {r['id']: r['slug'] for r in rows(c, 'select id, slug from olympiads_olympiad')}
    stages = {r['id']: r for r in rows(c, 'select * from olympiads_olympiadstage')}
    sources = {r['id']: r for r in rows(c, 'select * from olympiads_factsource')}
    variants = list(rows(c, 'select * from olympiads_olympiadvariant order by id'))
    kit = {v['id']: v['kit_key'] for v in variants}
    grades = {}
    for g in rows(c, 'select variant_id, grade from olympiads_olympiadvariantgrade'):
        grades.setdefault(g['variant_id'], []).append(g['grade'])

    def stage_rec(sid):
        if sid is None:
            return None
        s = dict(stages[sid])
        s['olympiad'] = olymp[s.pop('olympiad_id')]
        s['source'] = source_rec(s.pop('source_id', None))
        s.pop('id')
        return s

    def source_rec(fid):
        if fid is None:
            return None
        s = dict(sources[fid])
        s.pop('id')
        return s

    empty_kit = [v['id'] for v in variants if not v['kit_key']]
    out_variants = []
    for v in variants:
        if not v['kit_key']:
            continue
        rec = dict(v)
        rec['local_id'] = rec.pop('id')
        rec['olympiad'] = olymp[rec.pop('olympiad_id')]
        rec['stage'] = stage_rec(rec.pop('stage_id'))
        rec['source'] = source_rec(rec.pop('source_id'))
        dup = rec.pop('duplicate_of_id')
        rec['duplicate_of'] = kit.get(dup) if dup else None
        rec['grades'] = sorted(grades.get(v['id'], []))
        out_variants.append(rec)
    w.jsonl('variants.jsonl', out_variants)

    # PDF комплектов
    skipped_rows = {'files': 0, 'items': 0}
    files, missing, bad = [], [], []
    total_bytes = 0
    for f in rows(c, 'select * from olympiads_olympiadvariantfile order by id'):
        rec = dict(f)
        rec['kit_key'] = kit[rec.pop('variant_id')]
        rec.pop('id')
        if not rec['kit_key']:            # комплект без ключа в пакет не идёт — и его файлы
            skipped_rows['files'] += 1
            continue
        if rec['file']:
            src = os.path.join(a.media, rec['file'])
            if not os.path.exists(src):
                missing.append(rec['file'])
                rec['file'] = ''          # строка остаётся (адрес у источника), файла нет
            else:
                got = sha256_file(src)
                if rec['sha256'] and got != rec['sha256']:
                    bad.append(rec['file'])
                dst = os.path.join(a.out, 'media', rec['file'])
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if not (os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src)):
                    shutil.copyfile(src, dst)
                total_bytes += os.path.getsize(dst)
        files.append(rec)
    w.jsonl('files.jsonl', files)

    # Позиции
    items = []
    for it in rows(c, 'select * from olympiads_olympiadvariantitem order by id'):
        rec = dict(it)
        rec.pop('id')
        rec['kit_key'] = kit[rec.pop('variant_id')]
        if not rec['kit_key']:
            skipped_rows['items'] += 1
            continue
        items.append(rec)
    w.jsonl('items.jsonl', items)

    pids = sorted({it['problem_id'] for it in items})
    new_ids = [p for p in pids if p > a.bank_max]
    linked_ids = [p for p in pids if p <= a.bank_max]

    linked = {}
    for p in rows(c, 'select id, statement, answer, solution from problems_problem where id in (%s)'
                  % ','.join(map(str, linked_ids)) if linked_ids else 'select 1 where 0'):
        linked[str(p['id'])] = fingerprint(p['statement'], p['answer'], p['solution'])
    with open(os.path.join(a.out, 'linked.json'), 'w', encoding='utf-8') as fh:
        json.dump(linked, fh, ensure_ascii=False, indent=0)

    def m2m(table, col, pid):
        return [r[0] for r in c.execute('select %s from %s where problem_id=?' % (col, table), (pid,))]

    def problems():
        for pid in new_ids:
            p = next(rows(c, 'select * from problems_problem where id=?', (pid,)), None)
            if p is None:
                problems_log.append(pid)
                continue
            rec = {k: v for k, v in p.items() if k not in SKIP_PROBLEM}
            rec['parts'] = list(rows(c, 'select * from problems_problempart where problem_id=? order by "order", id', (pid,)))
            for part in rec['parts']:
                part.pop('problem_id')
            rec['sourcerefs'] = []
            for r in rows(c, 'select * from problems_sourcereference where problem_id=? order by id', (pid,)):
                r.pop('id')
                r.pop('problem_id')
                rec['sourcerefs'].append(r)
            rec['topics'] = m2m('problems_problem_topics', 'topic_id', pid)
            rec['tags'] = m2m('problems_problem_tags', 'tag_id', pid)
            yield rec

    w.jsonl('problems.jsonl', problems())

    def figures():
        for f in rows(c, 'select * from problems_problemfigure where problem_id in (%s) order by id'
                      % ','.join(map(str, new_ids)) if new_ids else 'select 1 where 0'):
            data = f.pop('image_data')
            name = 'figures/%d.bin' % f['id']
            dst = os.path.join(a.out, name)
            if data and not (os.path.exists(dst) and os.path.getsize(dst) == len(data)):
                with open(dst, 'wb') as fh:
                    fh.write(data)
            f['data_file'] = name if data else None
            f['sha256'] = hashlib.sha256(data).hexdigest() if data else None
            f['local_id'] = f.pop('id')
            yield f

    w.jsonl('figures.jsonl', figures())

    # Источники, темы и метки новых задач — с именами (16.12, репетиция на PG):
    # id на бою могут означать ДРУГОЕ, и импорт сопоставляет по имени, а не по id.
    def named(sql, cols):
        if not new_ids:
            return {}
        out = {}
        for r in rows(c, sql % ','.join(map(str, new_ids))):
            out[str(r['id'])] = {k: r[k] for k in cols}
        return out

    taxonomy = {
        'sources': named('select distinct s.id, s.name, s.author, s.year, s.kind from problems_source s '
                         'join problems_sourcereference r on r.source_id = s.id '
                         'where r.problem_id in (%s)', ('name', 'author', 'year', 'kind')),
        'topics': named('select distinct t.id, t.name, t.slug from problems_topic t '
                        'join problems_problem_topics m on m.topic_id = t.id '
                        'where m.problem_id in (%s)', ('name', 'slug')),
        'tags': named('select distinct t.id, t.name, t.slug from problems_tag t '
                      'join problems_problem_tags m on m.tag_id = t.id '
                      'where m.problem_id in (%s)', ('name', 'slug')),
    }
    with open(os.path.join(a.out, 'taxonomy.json'), 'w', encoding='utf-8') as fh:
        json.dump(taxonomy, fh, ensure_ascii=False, indent=1)

    manifest = {
        'format': 'olympiads-transfer-1',
        'created_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'db': os.path.abspath(a.db),
        'bank_max': a.bank_max,
        'counts': w.counts,
        'new_problems': len(new_ids),
        'new_problem_id_range': [min(new_ids), max(new_ids)] if new_ids else None,
        'linked_bank_problems': len(linked_ids),
        'linked_missing_locally': sorted(set(map(str, linked_ids)) - set(linked)),
        'pdf_bytes': total_bytes,
        'pdf_missing': missing,
        'pdf_sha_mismatch': bad,
        'variants_without_kit_key': empty_kit,
        'skipped_rows_of_those': skipped_rows,
        'problems_missing': problems_log,
    }
    with open(os.path.join(a.out, 'manifest.json'), 'w', encoding='utf-8') as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in manifest.items() if k not in ('pdf_missing',)},
                     ensure_ascii=False, indent=1))
    if missing or bad:
        print('⚠️ PDF: нет файла — %d, sha256 не сошёлся — %d (списки в manifest.json)'
              % (len(missing), len(bad)))


if __name__ == '__main__':
    main()
