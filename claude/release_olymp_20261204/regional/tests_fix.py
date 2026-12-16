"""Тесты регионального этапа, которые final_fix пропустил (в 31.10 другой вид или нет ключа пунктов).
Если ключ в 18.11 совпадает с ключом жюри из 31.10 (те же номера вариантов), оставляем вид теста,
условие и пункты 18.11, а разбор возвращаем из 31.10 (комментарий жюри), пометку снимаем.
Ключ разошёлся — не трогаем."""
import json, os, re, sqlite3, sys
DB, OLD, LOG = sys.argv[1], sys.argv[2], sys.argv[3]
c = sqlite3.connect(DB)
o = sqlite3.connect('file:%s?mode=ro' % OLD, uri=True)
skipped = [p for p, why in json.load(open(LOG, encoding='utf-8'))['skipped'] if why.startswith('тест')]
def key(a):
    first = (a or '').strip().splitlines()[0] if (a or '').strip() else ''
    return sorted(set(re.findall(r'\d+', first)))
out = {'fixed': [], 'key_differs': []}
for pid in skipped:
    (na,) = c.execute('select answer from problems_problem where id=?', (pid,)).fetchone()
    oa, osol = o.execute('select answer, solution from problems_problem where id=?', (pid,)).fetchone()
    if not key(oa) or key(oa) != key(na):
        out['key_differs'].append([pid, oa, na])
        continue
    figs = {r[0] for r in c.execute('select tikz_hash from problems_problemfigure where problem_id=?', (pid,))}
    assert all(h in figs for h in re.findall(r'\[\[FIGURE:([0-9a-f]+)\]\]', osol or '')), pid
    c.execute('update problems_problem set solution=? where id=?', (osol or '', pid))
    for (iid,) in c.execute("select id from olympiads_olympiadvariantitem where problem_id=? and quality='flagged'", (pid,)).fetchall():
        c.execute("update olympiads_olympiadvariantitem set quality='clean', quality_reasons='[]' where id=?", (iid,))
    out['fixed'].append(pid)
c.commit()
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(DB)), 'tests_fix_log.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(out['fixed']), 'fixed;', len(out['key_differs']), 'key differs:', [(p, a, b) for p, a, b in out['key_differs']][:10])
