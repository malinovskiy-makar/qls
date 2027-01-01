"""Перенумерация пакета олимпиад под боевую базу (26.12.2026).

Зачем: пакет v9 несёт новые задачи под id площадки (53709…61968), а на бою
эти номера с сентября заняты опубликованными задачами банка. Кроме того,
часть задач банка, на которые ссылаются позиции, живёт на бою под другим id.

Скрипт НЕ трогает ни одну базу: читает готовый пакет и пишет новый рядом.
Импортёр `olympiads_transfer_import` остаётся прежним.

    python -I remap_package.py <пакет> <новый пакет> --match match.json \
        --prod prod.json --home db.sqlite3 --base 70001

- `match.json` — кандидаты на бою для каждой задачи `linked.json` (по тексту);
- `prod.json` — {id: {"fp": отпечаток, …}} боевых кандидатов;
- `--home` — домашний банк, только чтение: из него берутся задачи, которых
  на бою нет вовсе; они едут скрытыми черновиками, как и остальные новые.

`idmap.json` в новом пакете — старый id → новый; он нужен любому следующему
переносу, без него повторный пакет завёл бы задачи второй раз.
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3

SURE = 0.6          # ниже — считаем, что на бою такой задачи нет
OWN = 0.9           # задача под тем же id — та же самая
PART_SHIFT = 10_000_000   # id пунктов домашнего банка не должны совпасть с пакетными


def rows(root, name):
    with open(os.path.join(root, name + '.jsonl'), encoding='utf-8') as fh:
        return [json.loads(line) for line in fh if line.strip()]


def dump(root, name, recs):
    with open(os.path.join(root, name + '.jsonl'), 'w', encoding='utf-8', newline='\n') as fh:
        for rec in recs:
            fh.write(json.dumps(rec, ensure_ascii=False) + '\n')


def choose(match):
    """id задачи банка в пакете → id на бою (None — на бою её нет)."""
    out = {}
    for key, rec in match.items():
        top = rec['top'][0] if rec['top'] else None
        if rec['present'] and (rec['own'] or 0) >= OWN:
            out[int(key)] = int(key)
        elif top and top[0] >= SURE:
            out[int(key)] = top[1]
        else:
            out[int(key)] = None
    return out


def from_home(path, ids, taxonomy, dst):
    """Задачи домашнего банка в формате пакета: (задачи, рисунки)."""
    con = sqlite3.connect('file:%s?mode=ro' % path.replace('\\', '/'), uri=True)
    con.row_factory = sqlite3.Row

    def get(sql, pid):
        return [dict(r) for r in con.execute(sql, (pid,))]

    def known(kind, table, ref_id):
        """Тема и метка едут, только если id у дома и пакета значит одно и то же."""
        name = con.execute('select name from %s where id=?' % table, (ref_id,)).fetchone()  # nosec B608
        rec = taxonomy.get(kind, {}).get(str(ref_id))
        return bool(rec and name and rec['name'] == name['name'])

    problems, figures = [], []
    for pid in ids:
        p = get('select * from problems_problem where id=?', pid)[0]
        # вектор домашнего банка не везём: на бою его посчитает обычная команда
        p = {k: v for k, v in p.items()
             if not isinstance(v, bytes) and not k.startswith('embedding')}
        p.update(status='draft', hidden_pending_review=1, duplicate_of_id=None, owner_id=None,
                 dup_group='', dup_is_best=0, dup_best_rule=None)
        p['parts'] = get('select * from problems_problempart where problem_id=? order by id', pid)
        for part in p['parts']:
            part['id'] += PART_SHIFT
        p['sourcerefs'] = [r for r in get(
            'select * from problems_sourcereference where problem_id=? order by id', pid)
            if r['source_id'] is None or known('sources', 'problems_source', r['source_id'])]
        p['topics'] = [r['topic_id'] for r in get(
            'select topic_id from problems_problem_topics where problem_id=?', pid)
            if known('topics', 'problems_topic', r['topic_id'])]
        p['tags'] = [r['tag_id'] for r in get(
            'select tag_id from problems_problem_tags where problem_id=?', pid)
            if known('tags', 'problems_tag', r['tag_id'])]
        problems.append(p)
        for f in get('select * from problems_problemfigure where problem_id=? order by id', pid):
            data = bytes(f.pop('image_data') or b'')
            local = f.pop('id')
            f.update(local_id='home-%d' % local, data_file='', sha256='')
            if f.get('part_id'):
                f['part_id'] += PART_SHIFT
            if data:
                f['data_file'] = 'figures/home_%d.bin' % local
                f['sha256'] = hashlib.sha256(data).hexdigest()
                with open(os.path.join(dst, f['data_file']), 'wb') as fh:
                    fh.write(data)
            figures.append(f)
    con.close()
    return problems, figures


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--match', required=True)
    ap.add_argument('--prod', required=True)
    ap.add_argument('--home', required=True)
    ap.add_argument('--base', type=int, default=70001)
    opt = ap.parse_args()

    os.makedirs(os.path.join(opt.dst, 'figures'))      # существующий пакет не переписываем
    problems, items, figures = (rows(opt.src, n) for n in ('problems', 'items', 'figures'))
    with open(os.path.join(opt.src, 'linked.json'), encoding='utf-8') as fh:
        linked = {int(k) for k in json.load(fh)}
    with open(os.path.join(opt.src, 'taxonomy.json'), encoding='utf-8') as fh:
        taxonomy = json.load(fh)
    with open(opt.match, encoding='utf-8') as fh:
        bank = choose(json.load(fh))
    with open(opt.prod, encoding='utf-8') as fh:
        prod = {int(k): v for k, v in json.load(fh).items()}
    if set(bank) != linked:
        raise SystemExit('Сопоставление и linked.json расходятся по составу задач')

    lost = sorted(k for k, v in bank.items() if v is None)
    extra, extra_figures = from_home(opt.home, lost, taxonomy, opt.dst)
    order = [p['id'] for p in problems] + lost
    idmap = {old: opt.base + n for n, old in enumerate(order)}
    if len(idmap) != len(order):
        raise SystemExit('id новых задач и задач банка пересеклись')

    for p in problems + extra:
        p['id'] = idmap[p['id']]
    for f in figures + extra_figures:
        f['problem_id'] = idmap[f['problem_id']]
    for it in items:
        old = it['problem_id']
        it['problem_id'] = idmap[old] if old in idmap else bank[old]

    dump(opt.dst, 'problems', problems + extra)
    dump(opt.dst, 'figures', figures + extra_figures)
    dump(opt.dst, 'items', items)
    for name in ('variants.jsonl', 'files.jsonl', 'taxonomy.json', 'manifest.json'):
        shutil.copyfile(os.path.join(opt.src, name), os.path.join(opt.dst, name))
    found = {v for v in bank.values() if v is not None}
    with open(os.path.join(opt.dst, 'linked.json'), 'w', encoding='utf-8') as fh:
        json.dump({i: prod[i]['fp'] for i in sorted(found)}, fh)
    with open(os.path.join(opt.dst, 'idmap.json'), 'w', encoding='utf-8') as fh:
        json.dump({'new': idmap, 'bank': {k: v for k, v in bank.items() if v}}, fh)

    pairs = {}
    for it in items:
        pairs.setdefault((it['kit_key'], it['problem_id']), []).append(it['ref_key'])
    twice = {k: v for k, v in pairs.items() if len(v) > 1}
    print('новых задач %d (из домашнего банка %d), id %d–%d' % (
        len(order), len(lost), opt.base, opt.base + len(order) - 1))
    print('задач банка: тот же id %d, другой id %d' % (
        sum(k == v for k, v in bank.items()), sum(v is not None and k != v for k, v in bank.items())))
    print('позиций %d, рисунков %d' % (len(items), len(figures) + len(extra_figures)))
    print('одна задача дважды в комплекте: %d %s' % (len(twice), list(twice.items())[:5]))


if __name__ == '__main__':
    main()
