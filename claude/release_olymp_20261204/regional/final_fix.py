"""Заключительный этап ВсОШ 2021/22–2025/26 на той же копии, что и региональный (16.12.2026).

1. Задачи, которые закрывают тур пометкой «Требуется редакционное решение» после правок
   Кодекса: условие, ответ, разбор и пункты возвращаются из базы 31.10 (текст жюри),
   пометка снимается. Найденные Кодексом огрехи жюри — в журнал, не в текст.
2. Остальные новые задачи этих комплектов со вставками Weconomics в разборе: разбор из 31.10
   (нет в 31.10 — вставки вырезаются).
Журнал — final_fix_log.json рядом с базой.
"""
import json, os, re, sqlite3, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strip import strip

DB, OLD, BLOCKERS = sys.argv[1], sys.argv[2], sys.argv[3]
STAGE = int(sys.argv[4]) if len(sys.argv) > 4 else 4          # 3 — региональный, 4 — заключительный
SINCE = sys.argv[5] if len(sys.argv) > 5 else '2021/22'
ns = {}
exec(compile(open(BLOCKERS, encoding='utf-8').read().split('\ndef main')[0], 'b', 'exec'), ns)
scope = ns['scope']
c = sqlite3.connect(DB)
o = sqlite3.connect('file:%s?mode=ro' % OLD, uri=True)
log = {'restored_full': [], 'solution': [], 'unflag': [], 'figure_missing': [], 'skipped': []}
act = [r[0] for r in c.execute(
    "select v.id from olympiads_olympiadvariant v join olympiads_olympiad ol on ol.id=v.olympiad_id "
    "where ol.slug='vseros' and v.stage_id=? and v.visibility='published' and v.duplicate_of_id is null "
    "and v.season>=?", (STAGE, SINCE))]
q = ','.join(map(str, act))
block_items = []
for iid, pid, r in c.execute("select id, problem_id, quality_reasons from olympiads_olympiadvariantitem "
                             "where excluded=0 and quality='flagged' and variant_id in (%s)" % q).fetchall():
    reasons = json.loads(r or '[]')
    if any(scope(x) == 'task' for x in reasons):
        block_items.append((iid, pid, reasons))
PCOLS = [r[1] for r in o.execute('pragma table_info(problems_problempart)') if r[1] != 'id']
for pid in sorted({b[1] for b in block_items}):
    if pid <= 53708:
        # задача банка на бой не едет: там её прежний текст, правки Кодекса остаются здесь
        log.setdefault('bank_unflag', []).append(pid)
        continue
    old = o.execute('select statement, answer, solution, problem_type from problems_problem where id=?', (pid,)).fetchone()
    if old is None:
        log['skipped'].append([pid, 'нет в 31.10'])
        continue
    (ntype,) = c.execute('select problem_type from problems_problem where id=?', (pid,)).fetchone()
    if (ntype or '').startswith('тест'):
        # тест возвращаем, только если в 31.10 он был тем же тестом с ключом: иначе
        # откат сломал бы проверку ответа (вид теста и ключ пунктов)
        n_new = c.execute('select count(*) from problems_problempart where problem_id=?', (pid,)).fetchone()[0]
        old_parts = o.execute('select answer from problems_problempart where problem_id=?', (pid,)).fetchall()
        keyed = all((a or '').strip() for (a,) in old_parts) if old_parts else bool((old[1] or '').strip())
        if old[3] != ntype or len(old_parts) != n_new or not keyed:
            log['skipped'].append([pid, 'тест: в 31.10 другой вид, пункты или нет ключа'])
            continue
    figs = {r[0] for r in c.execute('select tikz_hash from problems_problemfigure where problem_id=?', (pid,))}
    for h in re.findall(r'\[\[FIGURE:([0-9a-f]+)\]\]', ''.join(x or '' for x in old[:3])):
        if h not in figs:
            log['figure_missing'].append([pid, h])
    part_figs = c.execute('select count(*) from problems_problemfigure where problem_id=? and part_id is not null', (pid,)).fetchone()[0]
    assert part_figs == 0, (pid, 'рисунки пунктов')
    c.execute('update problems_problem set statement=?, answer=?, solution=?, problem_type=? where id=?', (*old, pid))
    c.execute('delete from problems_problempart where problem_id=?', (pid,))
    for row in o.execute('select %s from problems_problempart where problem_id=? order by "order", id'
                         % ','.join('"%s"' % x for x in PCOLS), (pid,)).fetchall():
        c.execute('insert into problems_problempart (%s) values (%s)' % (','.join('"%s"' % x for x in PCOLS), ','.join('?' * len(PCOLS))), row)
    log['restored_full'].append(pid)
for iid, pid, reasons in block_items:
    if pid in log['restored_full'] or pid in log.get('bank_unflag', []):
        c.execute("update olympiads_olympiadvariantitem set quality='clean', quality_reasons='[]' where id=?", (iid,))
        log['unflag'].append([iid, pid, reasons])
done = set(log['restored_full'])
pids = sorted({r[0] for r in c.execute(
    "select i.problem_id from olympiads_olympiadvariantitem i join problems_problem p on p.id=i.problem_id "
    "where i.excluded=0 and p.id>53708 and p.solution like '%%Weconomics%%' and i.variant_id in (%s)" % q)} - done)
for pid in pids:
    (new,) = c.execute('select solution from problems_problem where id=?', (pid,)).fetchone()
    row = o.execute('select solution from problems_problem where id=?', (pid,)).fetchone()
    val, how = (row[0] or '', 'restore_3110') if row else (strip(new), 'strip')
    assert 'Weconomics' not in val, pid
    figs = {r[0] for r in c.execute('select tikz_hash from problems_problemfigure where problem_id=?', (pid,))}
    for h in re.findall(r'\[\[FIGURE:([0-9a-f]+)\]\]', val):
        if h not in figs:
            log['figure_missing'].append([pid, h])
    c.execute('update problems_problem set solution=? where id=?', (val, pid))
    log['solution'].append([pid, how, len(new), len(val)])
left = c.execute("select count(*) from problems_problem where id>53708 and (statement like '%%Weconomics%%' "
                 "or answer like '%%Weconomics%%' or solution like '%%Weconomics%%') and id in "
                 "(select problem_id from olympiads_olympiadvariantitem where variant_id in (%s) and excluded=0)" % q).fetchone()[0]
log['weconomics_left'] = left
assert not log['figure_missing'], log['figure_missing']
c.commit()
json.dump(log, open(os.path.join(os.path.dirname(os.path.abspath(DB)), 'final_fix_log_s%d_%s.json' % (STAGE, SINCE.replace('/', '-'))), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print({k: (len(v) if isinstance(v, list) else v) for k, v in log.items()}, log['skipped'])
