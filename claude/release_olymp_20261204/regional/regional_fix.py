"""Региональный этап ВсОШ: подготовка к выкатке на копии снимка 18.11 (16.12.2026).

Пишет ТОЛЬКО в копию (--db). Что делает:
1. комплекты регионального этапа: перестановка «повтор чего» (пустая оболочка
   становится повтором комплекта с заданиями) и скрытие пустых оболочек — по
   vseros_empty_kits_20261216.csv (строки «check by hand» не трогает);
2. задачи всех сезонов (id > 53708), где в разборе есть вставки
   Weconomics: разбор жюри возвращается из базы 31.10; у 61228/61234/61276
   (в 31.10 разбор обрезан) вставки вырезаются, остаётся текст жюри (сверен с PDF);
   61294 — ещё и условие из 31.10 (отличалось только мягкими переносами);
3. снимает пометку с четырёх позиций (4.1 2024/25 ×3, 4.3 2025/26) — их
   причина закрыта п.2 (официальный текст и шкала жюри сохранены).
Журнал — regional_fix_log.json рядом.
"""
import csv, json, re, sqlite3, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strip import strip

DB, OLD, CSV = sys.argv[1], sys.argv[2], sys.argv[3]
c = sqlite3.connect(DB)
o = sqlite3.connect('file:%s?mode=ro' % OLD, uri=True)
log = {'swap': [], 'hide': [], 'solution': [], 'statement': [], 'unflag': [], 'figure_missing': []}
REG = 3
for r in csv.DictReader(open(CSV, encoding='utf-8')):
    if r['stage'] != 'Региональный этап':
        continue
    e = int(r['empty_kit'])
    if r['action'].startswith('swap'):
        twin = int(r['twin_kits_with_tasks'].split('(')[0])
        (dup,) = c.execute('select duplicate_of_id from olympiads_olympiadvariant where id=?', (twin,)).fetchone()
        assert dup == e, (twin, dup, e)
        c.execute("update olympiads_olympiadvariant set duplicate_of_id=null, duplicate_kind='' where id=?", (twin,))
        c.execute("update olympiads_olympiadvariant set duplicate_of_id=?, duplicate_kind='source' where id=?", (twin, e))
        log['swap'].append([e, twin])
    elif r['action'].startswith('hide'):
        n = c.execute('select count(*) from olympiads_olympiadvariantitem where variant_id=? and excluded=0', (e,)).fetchone()[0]
        assert n == 0, (e, n)
        c.execute("update olympiads_olympiadvariant set visibility='hidden' where id=?", (e,))
        log['hide'].append(e)

SEASONS = tuple(r[0] for r in c.execute("select distinct season from olympiads_olympiadvariant where stage_id=3 and season!=''"))
act = [r[0] for r in c.execute(
    'select id from olympiads_olympiadvariant where stage_id=? and duplicate_of_id is null '
    "and visibility='published' and season in (%s)" % ','.join('?' * len(SEASONS)), (REG,) + SEASONS)]
pids = sorted({r[0] for r in c.execute(
    'select i.problem_id from olympiads_olympiadvariantitem i join problems_problem p on p.id=i.problem_id '
    "where i.excluded=0 and p.id>53708 and p.solution like '%%Weconomics%%' and i.variant_id in (%s)"
    % ','.join(map(str, act)))})
STRIP_ONLY = {61228, 61234, 61276}
for pid in pids:
    (new,) = c.execute('select solution from problems_problem where id=?', (pid,)).fetchone()
    row = o.execute('select solution from problems_problem where id=?', (pid,)).fetchone()
    old = row[0] if row else None
    if pid in STRIP_ONLY or row is None:
        val, how = strip(new), 'strip'
    else:
        val, how = (old or ''), 'restore_3110'
    assert 'Weconomics' not in val, pid
    figs = {r[0] for r in c.execute('select tikz_hash from problems_problemfigure where problem_id=?', (pid,))}
    for h in re.findall(r'\[\[FIGURE:([0-9a-f]+)\]\]', val):
        if h not in figs:
            log['figure_missing'].append([pid, h])
    c.execute('update problems_problem set solution=? where id=?', (val, pid))
    log['solution'].append([pid, how, len(new), len(val)])
(st,) = o.execute('select statement from problems_problem where id=61294').fetchone()
c.execute('update problems_problem set statement=? where id=61294', (st,))
log['statement'].append(61294)
for pid in (61228, 61234, 61276, 61294):
    for iid, reasons in c.execute("select id, quality_reasons from olympiads_olympiadvariantitem where problem_id=? and quality='flagged'", (pid,)).fetchall():
        c.execute("update olympiads_olympiadvariantitem set quality='clean', quality_reasons='[]' where id=?", (iid,))
        log['unflag'].append([iid, pid, json.loads(reasons)])
assert not log['figure_missing'], log['figure_missing']
c.commit()
json.dump(log, open(os.path.join(os.path.dirname(os.path.abspath(DB)), 'regional_fix_log.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print({k: len(v) for k, v in log.items()})
