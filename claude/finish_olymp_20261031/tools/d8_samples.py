"""Д8: 10 случайных починок «до → после» со строкой PDF, на которую опиралось решение.

    ./venv313/bin/python manage.py shell --settings=config.settings_olympiads_screens \
        < claude/finish_olymp_20261031/tools/d8_samples.py > claude/finish_olymp_20261031/reports/d8_samples.md

До — снимок до сессии, после — база площадки; строка PDF — цитата ключа
(keys) или строка страницы, где стоит оставленная редакция (editions, parts_pdf).
"""
import glob
import gzip
import json
import random
import sqlite3

from olympiads import pdf_text
from olympiads.models import OlympiadVariantItem as Item

R = 'claude/finish_olymp_20261031/reports'
snap = sqlite3.connect('file:db_screens.before_finish_20261031.sqlite3?mode=ro', uri=True)


def load(path):
    with (gzip.open if path.endswith('.gz') else open)(path, 'rt', encoding='utf-8') as fh:
        return json.load(fh)


def applied(rule):
    for path in sorted(glob.glob('{}/olympiads_review_{}_*.json*'.format(R, rule))):
        data = load(path)
        if data.get('applied'):
            return [e for e in data['edits'] if e.get('problem') or e.get('parts') or e.get('delete_parts')]
    return []


def pdf_line(pid, needle):
    for item in Item.objects.filter(problem_id=pid).select_related('variant'):
        for line in pdf_text.item_text(item).splitlines():
            if needle and needle[:25] in ' '.join(line.split()):
                return line.strip()
    return '(строка не найдена)'


random.seed(31)
picks = [('keys', e) for e in random.sample(applied('keys'), 4)]
picks += [('editions', e) for e in random.sample(applied('editions'), min(4, len(applied('editions'))))]
picks += [('parts_pdf', e) for e in applied('parts_pdf')[:2]]
from problems.models import Problem, ProblemPart  # noqa: E402
for n, (rule, e) in enumerate(picks[:10], 1):
    pid = e['id']
    p = Problem.objects.get(pk=pid)
    print('### {}. Задача {} · правило `{}`\n'.format(n, pid, rule))
    print('Условие: «{}…»\n'.format(' '.join((p.statement or '').split())[:160]))
    if rule == 'keys':
        old = snap.execute('select answer from problems_problem where id=?', (pid,)).fetchone()[0]
        print('- до: ответ «{}», варианты {}'.format(old, [(x.label, x.statement[:30]) for x in p.parts.order_by('order', 'id')]))
        print('- после: ответ «{}»'.format(p.answer))
        print('- строка PDF ответов: `{}`\n'.format(e['note']))
    elif rule == 'editions':
        for gone, kept in e['delete_parts'].items():
            g = snap.execute('select label, statement from problems_problempart where id=?', (int(gone),)).fetchone()
            k = ProblemPart.objects.get(pk=kept)
            print('- до: пункт «{}» дважды: «{}» и «{}»'.format(k.label, g[1][:120], k.statement[:120]))
            print('- после: один — «{}»'.format(k.statement[:120]))
            print('- строка PDF: `{}`\n'.format(pdf_line(pid, ' '.join(k.statement.split()))))
    else:
        old = snap.execute('select statement from problems_problem where id=?', (pid,)).fetchone()[0]
        print('- до (хвост условия): «{}»'.format(' '.join(old.split())[-200:]))
        print('- после (хвост условия): «{}»'.format(' '.join(p.statement.split())[-120:]))
        first = p.parts.order_by('order', 'id').first()
        print('- строка PDF: `{}`\n'.format(pdf_line(pid, ' '.join(first.statement.split()) if first else '')))
