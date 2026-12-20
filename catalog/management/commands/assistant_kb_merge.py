"""Слить папку знаний помощника с добавкой в НОВУЮ папку (R9, 01-INTEGRATE, п. 2).

    manage.py assistant_kb_merge --base DIR --add DIR --out DIR

Исходные папки не меняются, `--out` должна быть пустой или новой. Слияние:
methods — по id; lore — по id и по адресу без якоря; glossary — по алиасам после
нормализации (нижний регистр, ё → е). Совпавший id или алиас с другим
содержанием — конфликт: запись не берётся, а уходит в conflicts.jsonl, решать
человеку. Переключение помощника на новую папку — только в тестовом окружении,
откат — вернуть прежний ASSISTANT_KNOWLEDGE_DIR и перезапустить процессы.
"""
import csv
import io
import json
import os

from django.core.management.base import BaseCommand, CommandError


def _jsonl(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding='utf-8-sig') as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _tsv(path):
    if not os.path.isfile(path):
        return [], []
    with open(path, encoding='utf-8-sig', newline='') as fh:
        rows = list(csv.reader(fh, delimiter='\t'))
    return (rows[0], rows[1:]) if rows else ([], [])


def _norm(alias):
    return ' '.join(alias.lower().replace('ё', 'е').split())


def _url(url):
    return (url or '').split('#')[0].rstrip('/')


class Command(BaseCommand):
    help = 'Слить папку знаний с добавкой в новую папку, конфликты — отдельным файлом.'

    def add_arguments(self, parser):
        parser.add_argument('--base', required=True)
        parser.add_argument('--add', required=True)
        parser.add_argument('--out', required=True)

    def handle(self, *args, **o):
        base, add, out = o['base'], o['add'], o['out']
        if os.path.abspath(out) in (os.path.abspath(base), os.path.abspath(add)):
            raise CommandError('--out должна быть новой папкой, не исходной.')
        if os.path.isdir(out) and os.listdir(out):
            raise CommandError('Папка --out не пустая: %s' % out)
        os.makedirs(out, exist_ok=True)
        conflicts, report = [], {}

        methods = _jsonl(os.path.join(base, 'methods.jsonl'))
        have = {m['id']: m for m in methods}
        added = 0
        for m in _jsonl(os.path.join(add, 'methods.jsonl')):
            if m['id'] in have:
                if have[m['id']] != m:
                    conflicts.append({'file': 'methods', 'id': m['id'], 'why': 'тот же id, другое содержание'})
                continue
            methods.append(m)
            have[m['id']] = m
            added += 1
        report['methods'] = {'base': len(have) - added, 'added': added, 'total': len(methods)}

        lore = _jsonl(os.path.join(base, 'lore.jsonl'))
        ids, urls = {c['id']: c for c in lore}, {_url(c.get('url')): c['id'] for c in lore}
        added = dup = 0
        for c in _jsonl(os.path.join(add, 'lore.jsonl')):
            if c['id'] in ids:
                if ids[c['id']] != c:
                    conflicts.append({'file': 'lore', 'id': c['id'], 'why': 'тот же id, другое содержание'})
                continue
            if _url(c.get('url')) in urls:
                dup += 1
                conflicts.append({'file': 'lore', 'id': c['id'], 'why': 'адрес уже есть у %s' % urls[_url(c.get('url'))],
                                  'severity': 'дубль'})
                continue
            lore.append(c)
            ids[c['id']], urls[_url(c.get('url'))] = c, c['id']
            added += 1
        report['lore'] = {'base': len(lore) - added, 'added': added, 'same_url': dup, 'total': len(lore)}

        head, rows = _tsv(os.path.join(base, 'glossary.tsv'))
        add_head, add_rows = _tsv(os.path.join(add, 'glossary.tsv'))
        head = head or add_head
        meaning = {}
        for r in rows:
            for a in r[0].split(','):
                meaning[_norm(a)] = r[1] if len(r) > 1 else ''
        added = 0
        for r in add_rows:
            aliases = [_norm(a) for a in r[0].split(',') if a.strip()]
            clash = [a for a in aliases if a in meaning and meaning[a] != (r[1] if len(r) > 1 else '')]
            if clash:
                conflicts.append({'file': 'glossary', 'id': r[0], 'why': 'алиас %s уже значит другое: нужен вопрос'
                                  % ', '.join(clash)})
                continue
            fresh = [a for a in aliases if a not in meaning]
            if not fresh:
                continue
            rows.append([','.join(fresh)] + r[1:])
            for a in fresh:
                meaning[a] = r[1] if len(r) > 1 else ''
            added += 1
        report['glossary'] = {'added': added, 'total': len(rows)}

        def write_jsonl(name, data):
            with open(os.path.join(out, name), 'w', encoding='utf-8') as fh:
                for d in data:
                    fh.write(json.dumps(d, ensure_ascii=False) + '\n')
        write_jsonl('methods.jsonl', methods)
        write_jsonl('lore.jsonl', lore)
        buf = io.StringIO()
        csv.writer(buf, delimiter='\t', lineterminator='\n').writerows([head] + rows)
        with open(os.path.join(out, 'glossary.tsv'), 'w', encoding='utf-8') as fh:
            fh.write(buf.getvalue())
        # Прочие файлы базы (правила и т. п.) переносим как есть.
        for name in os.listdir(base):
            if name not in ('methods.jsonl', 'lore.jsonl', 'glossary.tsv') and \
                    os.path.isfile(os.path.join(base, name)):
                with open(os.path.join(base, name), 'rb') as src, open(os.path.join(out, name), 'wb') as dst:
                    dst.write(src.read())
        write_jsonl('conflicts.jsonl', conflicts)
        report['conflicts'] = len(conflicts)
        self.stdout.write(json.dumps(report, ensure_ascii=False))
