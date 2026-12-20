"""Д6: почему блок пунктов не совпал — разбивка остатка по первой несовпавшей метке.

    ./venv313/bin/python manage.py shell --settings=config.settings_olympiads_screens \
        < claude/finish_olymp_20261031/tools/d6_residue.py
"""
import collections
import difflib
import json
import re

from olympiads import bank_fix as bf
from olympiads import parts_fix as pf
from olympiads.management.commands.dedupe_problem_parts import load_parts
from problems.models import Problem

editable = bf.editable_ids()
by_problem = load_parts(editable)
st = dict(Problem.objects.filter(pk__in=list(by_problem)).values_list('pk', 'statement'))
cats = collections.Counter()
examples = collections.defaultdict(list)


def classify(statement, parts):
    sq = pf.squeeze(statement)
    inside = [p for p in parts if pf.squeeze(p['statement'])[:60] in sq]
    if len(inside) < len(parts):
        return 'не все пункты есть в условии ({} из {})'.format(len(inside), len(parts))
    if pf.MARK.search(statement) or any(pf.MARK.search(p['statement'] or '') for p in parts):
        return '«(отмечено)»'
    labels = [pf.normalize_label(p['label']) if hasattr(pf, 'normalize_label') else p['label']
              for p in parts]
    if len(set(p['label'] for p in parts)) < len(parts):
        return 'метки пунктов повторяются'
    pats = [pf._label_pattern(p['label']) for p in parts]
    # где первая метка
    starts = list(re.finditer(r'(?m)^' + pats[0], statement))
    if not starts:
        return 'первой метки нет в начале строки'
    best = None
    for s in starts:
        pos = s.start()
        for i, (part, pat) in enumerate(zip(parts, pats)):
            lab = re.compile(r'\s*' + pat).match(statement, pos)
            if not lab:
                why = 'метка пункта {} не найдена на месте'.format('первого' if i == 0 else 'следующего')
                break
            pos = lab.end()
            body = r'\s*' + pf._loose(pf._no_end_punct(part['statement'])) + r'[ \t]*[;.,]*'
            m = re.compile(body).match(statement, pos)
            if not m:
                b = re.compile(r'\s*' + pf.BALLS.pattern, re.I).match(statement, pos)
                if b:
                    m = re.compile(body).match(statement, b.end())
                    if not m:
                        why = 'текст пункта другой (после пометки баллов)'
                        break
                else:
                    near = statement[pos:pos + len(part['statement']) + 40]
                    why = 'текст пункта другой'
                    break
            pos = m.end()
        else:
            why = 'после последнего пункта текст на той же строке'
        best = best or why
        if why.startswith('текст'):
            best = why
            a = pf.squeeze(part['statement'])
            b = pf.squeeze(statement[pos:pos + len(part['statement']) + 60])[:len(a) + 10]
            sm = difflib.SequenceMatcher(None, a, b)
            ops = [(t, a[i1:i2], b[j1:j2]) for t, i1, i2, j1, j2 in sm.get_opcodes() if t != 'equal']
            if ops:
                t, x, y = ops[0]
                kind = 'знак' if len(x) <= 2 and len(y) <= 2 else 'слово'
                if '$' in x + y or '\\' in x + y:
                    kind = 'формула'
                if 'FIGURE' in x + y:
                    kind = 'рисунок'
                best = 'текст пункта другой: {}'.format(kind)
                examples[best].append((x[:40], y[:40]))
    return best


for pid, parts in sorted(by_problem.items()):
    span, why = pf.find_block(st[pid], parts)
    if why:
        c = classify(st[pid], parts) if why == pf.REASON_SPLIT_MISMATCH else why
        cats[c] += 1
        if len(examples['id:' + c]) < 8:
            examples['id:' + c].append(pid)
print(json.dumps({'cats': cats.most_common(),
                  'examples': {k: v[:12] for k, v in examples.items()}},
                 ensure_ascii=False, indent=1))
