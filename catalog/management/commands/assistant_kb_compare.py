"""Сравнить выдачу карточек помощника на разных папках знаний (R9, 01-INTEGRATE).

    manage.py assistant_kb_compare --dir empty= --dir old=DIR --dir new=DIR \\
        --tags catalog-index.jsonl [--phrases routing.jsonl ...] [--keys cases.jsonl] --out OUT

Только чтение, без модели и без сети. Для каждой папки: готовность (версия, число
записей), выдача `methods_for` на реальных названиях тегов каталога — как
условие задачи и как слова ученика, попадания на репликах с известным тегом,
устойчивость к перемешанному порядку карточек и проверка, что в намёк (hint) не
уходят приём целиком и закрытые ключи примеров.
"""
import json
import os
import random

from django.core.management.base import BaseCommand
from django.test.utils import override_settings

from catalog.assistant import evidence


def _jsonl(path):
    with open(path, encoding='utf-8-sig') as fh:
        return [json.loads(line) for line in fh if line.strip()]


class Command(BaseCommand):
    help = 'Выдача карточек на разных папках знаний: до и после, без модели.'

    def add_arguments(self, parser):
        parser.add_argument('--dir', action='append', required=True, help='имя=папка (пусто — пустая)')
        parser.add_argument('--tags', required=True)
        parser.add_argument('--phrases', action='append', default=[])
        parser.add_argument('--keys', default='')
        parser.add_argument('--out', required=True)

    def handle(self, *args, **o):
        os.makedirs(o['out'], exist_ok=True)
        tags = _jsonl(o['tags'])
        tag_of = {t['id']: t['tag_id'] for t in tags}
        phrases = [p for path in o['phrases'] for p in _jsonl(path)]
        keys = _jsonl(o['keys']) if o['keys'] else []
        summary, rows = {}, []
        for spec in o['dir']:
            name, _, folder = spec.partition('=')
            with override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder):
                evidence._CACHE.clear()
                summary[name] = self._one(name, folder, tags, tag_of, phrases, keys, rows)
        evidence._CACHE.clear()
        with open(os.path.join(o['out'], 'rows.jsonl'), 'w', encoding='utf-8') as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + '\n')
        with open(os.path.join(o['out'], 'summary.json'), 'w', encoding='utf-8') as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=1)
        self.stdout.write(json.dumps(summary, ensure_ascii=False, indent=1))

    def _one(self, name, folder, tags, tag_of, phrases, keys, rows):
        state = evidence.status(folder)
        cards = evidence._jsonl('methods.jsonl')
        by_tag = {}
        for c in cards:
            if c.get('tag_id') is not None:
                by_tag.setdefault(int(c['tag_id']), []).append('m:%s' % c['id'])
        as_text = as_word = own_card = 0
        for t in tags:
            got_text = [e['id'] for e in evidence.methods_for(t['name'], 'hint')]
            got_word = [e['id'] for e in evidence.methods_for('', 'hint', message=t['name'])]
            as_text += bool(got_text)
            as_word += bool(got_word)
            own_card += bool(set(got_word) & set(by_tag.get(t['tag_id'], [])))
            rows.append({'dir': name, 'case': 'tag', 'id': t['id'], 'tag_id': t['tag_id'],
                         'as_statement': got_text, 'as_student': got_word})
        # Положительные фразы (тег есть) и контроль (tag = null) считаются раздельно: на
        # контроле «попадание» — пустая выдача. Иначе пустая база выигрывала бы контроль, а
        # пересечение с пустым множеством ожидаемых карточек всегда давало промах (R10-мост).
        hits = pos = pos_hits = neg = neg_empty = covered = 0
        for p in phrases:
            got = [e['id'] for e in evidence.methods_for('', 'hint', message=p['text'])]
            covered += bool(got)
            if p.get('tag') is None:
                neg += 1
                hit = not got
                neg_empty += hit
            else:
                pos += 1
                want = set(by_tag.get(tag_of.get(p['tag'], -1), []))
                hit = bool(want & set(got))
                pos_hits += hit
            hits += hit
            rows.append({'dir': name, 'case': 'phrase', 'tag': p.get('tag'), 'text': p['text'],
                         'got': got, 'hit': hit})
        # Порядок карточек в файле не должен решать выдачу по словам ученика.
        unstable = 0
        if cards:
            shuffled = cards[:]
            random.Random(9).shuffle(shuffled)
            path = os.path.join(folder, 'methods.jsonl')
            key = path
            original = evidence._CACHE.get(key)
            for p in phrases + [{'text': t['name']} for t in tags]:
                a = [e['id'] for e in evidence.methods_for('', 'hint', message=p['text'])]
                evidence._CACHE[key] = (original[0], shuffled) if original else None
                b = [e['id'] for e in evidence.methods_for('', 'hint', message=p['text'])]
                evidence._CACHE[key] = original
                unstable += a != b
        # Намёк: только ориентир и граница применимости, без приёма и закрытых ключей.
        leaks, whole = [], 0
        for k in keys:
            for e in evidence.methods_for('', 'hint', message=k['question']):
                whole += bool(set(e) & {'method', 'proof'})
                blob = ' '.join(str(e.get(f, '')) for f in ('probe', 'watch'))
                for sentence in str(k.get('private_key', '')).split('. '):
                    if len(sentence) > 25 and sentence.strip('. ') in blob:
                        leaks.append({'case': k['id'], 'card': e['id'], 'key': sentence[:80]})
        return {'status': state, 'tags': len(tags), 'tags_with_card_as_statement': as_text,
                'tags_with_card_as_student': as_word, 'tags_with_own_card': own_card,
                'phrases': len(phrases), 'phrase_hits': hits,
                'positive_top2': [pos_hits, pos], 'negative_empty': [neg_empty, neg],
                'coverage': [covered, len(phrases)],
                'order_sensitive_selections': unstable,
                'hint_with_full_method': whole, 'key_leaks': leaks}
