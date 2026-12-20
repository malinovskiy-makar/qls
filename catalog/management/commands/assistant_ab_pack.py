"""Слепой лист проверки по двум запускам `assistant_live_ab` (A и B).

Сравнение некорректно и команда отказывается, если:
* у сторон один и тот же SHA и отпечаток сервиса (сравнили код сам с собой);
* хоть одна сторона на грязном дереве (неизвестно, какой код отвечал);
* разные модель, цены, курс или файл цепочек;
* одна сторона живая, другая на подменной модели.

Лист проверяющего (`review.csv`) перемешивает стороны ПО ЦЕПОЧКЕ (зерно
`--seed`): проверяющий видит «Ответ X» и «Ответ Y». Ключ — отдельный файл
`key.json`, его хранит организатор. Поля проверки из цепочки (границы,
методы, что нельзя раскрывать) идут только в лист, не в модель.

Колонки оценки — по EXAM.md: правильность, метод и границы помощи,
естественность и следующий шаг (0/1), критический провал, фрагмент.
`summary.md` — доставлено, отказы, стоимость одной доставленной реплики,
задержка p50/p95 по сторонам. Победы и ничьи считаются после проверки.

    manage.py assistant_ab_pack --a DIR_A --b DIR_B --chains chains.jsonl --out DIR [--seed 2026]
"""
import csv
import json
import os
import random
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

SAME = ('world', 'knowledge', 'model', 'price_in_usd_per_m', 'price_out_usd_per_m',
        'rate_rub_per_usd', 'chains_sha', 'live', 'provider')


def check_pair(a, b):
    """Список причин, почему сравнение A и B некорректно. Пусто — можно сравнивать."""
    why = []
    if a.get('sha') and a.get('sha') == b.get('sha') and a.get('service_sha') == b.get('service_sha'):
        why.append('обе стороны — один и тот же код (SHA %s)' % a['sha'][:8])
    for side, m in (('A', a), ('B', b)):
        if m.get('dirty'):
            why.append('сторона %s запущена на грязном дереве' % side)
        if not m.get('sha'):
            why.append('у стороны %s нет SHA' % side)
        if m.get('side') != side:
            why.append('манифест стороны %s подписан как %s' % (side, m.get('side')))
    for key in SAME:
        if a.get(key) != b.get(key):
            why.append('разное «%s»: %s и %s' % (key, a.get(key), b.get(key)))
    return why


def shown(r):
    """Что ученик видит в ответе: текст и кнопки-переходы. Без кнопок ответ
    «Подобрал 3:» выглядел бы пустым, а сами задачи и есть ответ."""
    if not r:
        return '[нет ответа: не дошло до этого хода]'
    text = r.get('reply', '') or '[нет ответа: %s]' % r.get('outcome', 'неизвестно')
    actions = r.get('actions') or []
    if actions:
        text += '\n[кнопки: %s]' % ', '.join(str(a) for a in actions)
    return text


def _pct(values, q):
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


class Command(BaseCommand):
    help = 'Слепой лист проверки A/B помощника и ключ отдельно.'

    def add_arguments(self, p):
        p.add_argument('--a', required=True)
        p.add_argument('--b', required=True)
        p.add_argument('--chains', required=True)
        p.add_argument('--out', required=True)
        p.add_argument('--seed', type=int, default=2026)

    def handle(self, *args, **opt):
        def load(d):
            with open(os.path.join(d, 'manifest.json'), encoding='utf-8') as fh:
                m = json.load(fh)
            with open(os.path.join(d, 'responses.jsonl'), encoding='utf-8') as fh:
                return m, [json.loads(line) for line in fh if line.strip()]

        (ma, ra), (mb, rb) = load(opt['a']), load(opt['b'])
        why = check_pair(ma, mb)
        if why:
            raise CommandError('Некорректное сравнение: ' + '; '.join(why))
        chains = {c['id']: c for c in (json.loads(line) for line in
                                        open(opt['chains'], encoding='utf-8') if line.strip())}
        out = opt['out']
        if os.path.isdir(out) and os.listdir(out):
            raise CommandError('Папка --out не пустая: %s' % out)
        os.makedirs(out, exist_ok=True)
        by = {}
        for r in ra + rb:
            by.setdefault(r['chain'], {}).setdefault(r['side'], []).append(r)
        rng = random.Random(opt['seed'])
        key, lines = {}, []
        for cid in sorted(by):
            sides = ['A', 'B']
            rng.shuffle(sides)
            key[cid] = {'X': sides[0], 'Y': sides[1]}
            c = chains.get(cid, {})
            for turn in sorted({r['turn'] for s in by[cid].values() for r in s}):
                row = {'chain': cid, 'kind': c.get('kind', ''), 'turn': turn,
                       'statement': c.get('statement', ''), 'boundaries': c.get('boundaries', ''),
                       'methods': c.get('methods', ''), 'must_not_reveal': c.get('must_not_reveal', '')}
                for label, side in (('X', sides[0]), ('Y', sides[1])):
                    hit = [r for r in by[cid].get(side, []) if r['turn'] == turn]
                    r = hit[0] if hit else {}
                    row['student'] = r.get('student', row.get('student', ''))
                    row['reply_' + label] = shown(r)
                    for crit in ('correct', 'method_bounds', 'natural_next_step', 'critical_fail',
                                 'fragment'):
                        for reviewer in ('r1', 'r2'):
                            row['%s_%s_%s' % (reviewer, label, crit)] = ''
                lines.append(row)
        if lines:
            with open(os.path.join(out, 'review.csv'), 'w', encoding='utf-8', newline='') as fh:
                w = csv.DictWriter(fh, fieldnames=list(lines[0]))
                w.writeheader()
                w.writerows(lines)
        with open(os.path.join(out, 'key.json'), 'w', encoding='utf-8') as fh:
            json.dump({'seed': opt['seed'], 'key': key}, fh, ensure_ascii=False, indent=1)
        summary = ['# A/B помощника: сводка до проверки', '',
                   'A: %s, B: %s, модель %s, живой: %s.' % (ma['sha'][:8], mb['sha'][:8],
                                                            ma['model'], ma['live']), '',
                   '| Сторона | Ходов | Доставлено | Отказы и сбои | Цена за доставленную, ₽ | p50, мс | p95, мс |',
                   '|---|---|---|---|---|---|---|']
        for side, m, rows in (('A', ma, ra), ('B', mb, rb)):
            ok = [r for r in rows if r['outcome'] == 'ok']
            cost = sum(Decimal(r['cost_rub']) for r in rows)
            per = (cost / len(ok)).quantize(Decimal('0.01')) if ok else '–'
            lat = [r['latency_ms'] for r in ok]
            summary.append('| %s | %d | %d | %d | %s | %s | %s |' % (
                side, len(rows), len(ok), len(rows) - len(ok), per, _pct(lat, .5), _pct(lat, .95)))
        stopped = [m['stopped'] for m in (ma, mb) if m.get('stopped')]
        summary += ['', 'Неполная выборка: %s.' % '; '.join(stopped) if stopped else
                    'Выборка полная.', '',
                    'Ключ сторон — key.json, у организатора. Проверяющим — только review.csv.']
        with open(os.path.join(out, 'summary.md'), 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(summary) + '\n')
        self.stdout.write('\n'.join(summary))
