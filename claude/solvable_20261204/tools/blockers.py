"""Какие задания мешают туру стать решаемым (04.12.2026).

Только читает базу SQLite площадки олимпиад. Правило «какая пометка закрывает
тур» — копия `olympiads.navigator.reason_scope` (ветка
claude/project-thread-m6l084): пометка только про разбор или критерии тур
не закрывает, всё остальное закрывает.

Запуск:
    python3 -I blockers.py <база.sqlite3> <выход.csv> [--max-blockers 2]

В CSV — по строке на задание, которое закрывает тур, только в турах ВсОШ,
МОШ и «Высшей пробы», где таких заданий не больше --max-blockers
(0 — без порога, все закрытые туры). Сверху — туры, которым не хватает
одного задания (priority=1).

Колонка group — какой работой снимается пометка (самая тяжёлая из причин):
cut — сверка и вырезание по PDF; opt — варианты теста дословно из PDF;
fig — таблица или рисунок из PDF; key — ключа теста нет.
"""
import collections
import csv
import json
import re
import sqlite3
import sys

MAIN = ('ВсОШ', 'МОШ', 'Высшая проба')
REVIEW = {'решение — копия условия с дописанным текстом', 'решение или критерии другой задачи',
          'критерии не от этой задачи', 'в решении лишние пункты'}
NEUTRAL = {'пара с задачей банка на разметке человеком: P1 пара: та же задача?',
           'ключ составлен редакцией, не жюри'}
QUEUE = re.compile(r'^(утренняя очередь |в очереди проверки человеком: )')
P2 = re.compile(r'^P2:? [^;()]+\((solution|criteria)\)$')
KEY = {'тест без ключа', 'ключа нет в источнике', 'очередь ВсОШ: тест без ключа'}
OPT = {'тест без вариантов', 'очередь ВсОШ: тест без вариантов', 'вариантов меньше, чем пунктов'}
FIG = re.compile(r'таблица потеряна|таблица упомянута|рисунок под вопросом|файла рисунка нет|'
                 r'рисунок без файла|рисунок не вырезан \(statement\)|таблица вставлена картинкой|'
                 r'скан, нужен|пустое условие')
ORDER = ('cut', 'fig', 'opt', 'key')


def group(reason):
    if reason in KEY:
        return 'key'
    if reason in OPT:
        return 'opt'
    if FIG.search(reason):
        return 'fig'
    return 'cut'


def scope(reason):
    text = str(reason or '').strip()
    if text in NEUTRAL:
        return 'neutral'
    if text in REVIEW:
        return 'review'
    if QUEUE.match(text):
        parts = [p.strip() for p in QUEUE.sub('', text).split(';')]
        if parts and all(P2.match(p) for p in parts):
            return 'review'
    return 'task'


def main(db, out, max_blockers=2):
    c = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
    rows = c.execute("""
        select o.name_short, v.id, v.season, coalesce(s.name, ''), v.tour, v.grade_raw,
               i.id, i.problem_id, i.number, i.quality, i.quality_reasons, i.pages
        from olympiads_olympiadvariant v
        join olympiads_olympiad o on o.id = v.olympiad_id
        left join olympiads_olympiadstage s on s.id = v.stage_id
        join olympiads_olympiadvariantitem i on i.variant_id = v.id
             and i.excluded = 0 and i.absent_in_last_import = 0
        where v.visibility = 'published' and v.duplicate_of_id is null
          and v.is_placeholder = 0 and v.absent_in_last_import = 0
          and o.is_published = 1 and o.is_placeholder = 0
          and o.name_short in (%s)""" % ','.join('?' * len(MAIN)), MAIN).fetchall()
    kits = collections.defaultdict(list)
    for r in rows:
        kits[r[1]].append(r)
    summary = collections.Counter()
    out_rows = []
    for vid, items in kits.items():
        hard = [r for r in items if r[9] == 'flagged'
                and any(scope(x) == 'task' for x in json.loads(r[10] or '[]'))]
        olymp = items[0][0]
        summary[(olymp, 'туров')] += 1
        summary[(olymp, 'решаемых сейчас')] += not hard
        if hard and (not max_blockers or len(hard) <= max_blockers):
            summary[(olymp, 'в списке')] += 1
            for r in hard:
                reasons = [x for x in json.loads(r[10] or '[]') if scope(x) == 'task']
                out_rows.append({
                    'priority': len(hard),
                    'group': max((group(x) for x in reasons), key=ORDER.index), 'olympiad': olymp, 'season': r[2], 'stage': r[3],
                    'tour': r[4], 'grades': r[5], 'variant_id': vid, 'item_id': r[6],
                    'problem_id': r[7], 'number': r[8], 'reasons': ' | '.join(reasons),
                    'pages': r[11] or ''})
    out_rows.sort(key=lambda d: (d['priority'], d['olympiad'], d['season'], d['variant_id'], d['item_id']))
    with open(out, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0]) if out_rows else ['priority'])
        w.writeheader()
        w.writerows(out_rows)
    for olymp in MAIN:
        print(olymp, {k: v for (o, k), v in summary.items() if o == olymp})
    print('заданий в списке:', len(out_rows), '| из них priority=1:',
          sum(1 for d in out_rows if d['priority'] == 1))
    print('по группам:', dict(collections.Counter(d['group'] for d in out_rows)))
    reasons = collections.Counter(x.strip() for d in out_rows for x in d['reasons'].split('|'))
    print('причины в списке:')
    for x, n in reasons.most_common(12):
        print('  %4d  %s' % (n, x))


if __name__ == '__main__':
    args = sys.argv[1:]
    mb = 2
    if '--max-blockers' in args:
        i = args.index('--max-blockers')
        mb = int(args[i + 1])
        del args[i:i + 2]
    main(args[0], args[1], mb)
