"""Замер визуальных поставщиков «Показать фрагмент»: цена, время, ошибки (R8, 20.12.2026).

    manage.py assistant_vision_bench --out DIR                 # синтетика, поставщик mock
    manage.py assistant_vision_bench --cases F.jsonl --out DIR # свои случаи (тоже синтетика)

Строка случая: {"id", "image" (путь к PNG), "kind" (line|axes), "expected"}.
Без `--cases` команда сама рисует синтетические строки и оси: текст на картинке и
подпись для подменного поставщика (с типичными ошибками распознавания, чтобы
ветку «Исправить» было на чём проверить).

Экзамен R9 (04-VISION): `--blind blind.jsonl --gold gold.jsonl` — 26 синтетических
PNG под случайными кодами в перемешанном порядке, инструкция одна на всех,
ответ в формате {"id","text","action","ms","rub"} и счёт как у exam.py пакета:
точные, ошибки, пропуски, проваленные переспросы, сбои, p50/p95, цена за
верно прочитанное. `--dry-run` для живых моделей пишет тела запросов (картинка
заменена хешем и размером) и ничего не отправляет.

Живые поставщики (`glm`, `gpt5mini`, `yandex`) этой командой в этом выпуске НЕ
вызываются: нужен `ASSISTANT_FRAGMENT_LIVE=1` и отдельное решение о расходах.
Реальные работы учеников сюда не подаются никогда, только синтетика.
"""
import hashlib
import json
import os
import random
import re
import statistics
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from catalog.assistant import fragment

#: (вид, что на картинке, что «видит» подменный распознаватель)
SYNTHETIC = [
    ('line', 'Qd = 400 − P', 'Qd = 400 − P'),
    ('line', 'Q1 + Q2 = 1000 − 4P при P ≤ 200', 'Q1 + Q2 = 1000 − 4P при P < 200'),
    ('line', '1000 − 4P = 4P, P = 125', '1000 − 4P = 4P, P = 125'),
    ('line', '400 − P = 4P ⇒ P = 80', '400 − P = 4P = P = 80'),
    ('line', 'MC = 4Q + 10, AC = 2Q + 10 + 50/Q', 'MC = 4Q + 10, AC = 2Q + 10 + 5O/Q'),
    ('line', 'π = 80Q − Q², Q* = 40', 'π = 80Q − Q2, Q* = 40'),
    ('axes', 'ось x: Q, ось y: P; точки (0; 400), (200; 200), (1000; 0)',
     'ось x: Q, ось y: P; точки (0; 400), (200; 200), (1000; 0)'),
    ('axes', 'ось x: Q, ось y: P; излом при P = 200', 'ось x: P, ось y: Q; излом при P = 200'),
]
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'


def distance(a, b):
    """Расстояние Левенштейна по символам."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def draw(path, text, ocr):
    from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

    img = Image.new('RGB', (900, 80), 'white')
    try:
        font = ImageFont.truetype(FONT, 28)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((16, 22), text, fill='black', font=font)
    info = PngImagePlugin.PngInfo()
    info.add_text(fragment.MOCK_KEY, json.dumps({'ocr': ocr}, ensure_ascii=False))
    img.save(path, format='PNG', pnginfo=info)


class Command(BaseCommand):
    help = 'Замер визуального поставщика на синтетике: время, цена, ошибки распознавания.'

    def add_arguments(self, parser):
        parser.add_argument('--provider', default='mock', choices=sorted(fragment.PROVIDERS))
        parser.add_argument('--cases', default='')
        parser.add_argument('--out', required=True)
        parser.add_argument('--blind', default='')
        parser.add_argument('--gold', default='')
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--seed', type=int, default=20261220)

    def handle(self, *args, **opts):
        name = opts['provider']
        if opts['blind']:
            return self._exam(name, opts)
        if name not in ('mock', 'local') and not getattr(settings, 'ASSISTANT_FRAGMENT_LIVE', False):
            raise CommandError('Живой замер %s выключен: нужен ASSISTANT_FRAGMENT_LIVE=1 и '
                               'отдельное решение о расходах.' % name)
        out = opts['out']
        os.makedirs(out, exist_ok=True)
        cases = self._cases(opts['cases'], out)
        prov = fragment.provider(name)
        rows = []
        for case in cases:
            with open(case['image'], 'rb') as fh:
                png = fragment.clean_image(fh.read())
            started = time.monotonic()
            try:
                got, error = prov.read(png, case['kind'])['text'], ''
            except Exception as exc:  # замер считает сбой поставщика, а не падает
                got, error = '', type(exc).__name__
            ms = int((time.monotonic() - started) * 1000)
            want = case['expected']
            cer = distance(got, want) / max(1, len(want))
            rows.append({'id': case['id'], 'kind': case['kind'], 'expected': want, 'got': got,
                         'exact': got == want, 'cer': round(cer, 3), 'ms': ms,
                         'rub': (prov.rub_per_image or 0.0) if not error else 0.0, 'error': error})
        with open(os.path.join(out, 'bench.jsonl'), 'w', encoding='utf-8') as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + '\n')
        n = len(rows) or 1
        summary = {
            'provider': name, 'cases': len(rows),
            'exact': sum(r['exact'] for r in rows),
            'mean_cer': round(sum(r['cer'] for r in rows) / n, 3),
            'errors': sum(bool(r['error']) for r in rows),
            'ms_p50': sorted(r['ms'] for r in rows)[len(rows) // 2] if rows else 0,
            'ms_max': max((r['ms'] for r in rows), default=0),
            'rub_total': round(sum(r['rub'] for r in rows), 2),
            'by_kind': {k: sum(r['exact'] for r in rows if r['kind'] == k) for k in fragment.KINDS},
        }
        with open(os.path.join(out, 'summary.json'), 'w', encoding='utf-8') as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=1)
        self.stdout.write(json.dumps(summary, ensure_ascii=False))

    def _cases(self, path, out):
        if path:
            with open(path, encoding='utf-8') as fh:
                return [json.loads(line) for line in fh if line.strip()]
        cases = []
        for i, (kind, text, ocr) in enumerate(SYNTHETIC, 1):
            image = os.path.join(out, 'syn_%02d.png' % i)
            draw(image, text, ocr)
            cases.append({'id': 'S%02d' % i, 'kind': kind, 'image': image, 'expected': text})
        return cases

    # ─── Экзамен R9 на 26 синтетических кадрах ─────────────────────────────

    def _exam(self, name, opts):
        out = opts['out']
        os.makedirs(out, exist_ok=True)
        base = os.path.dirname(os.path.abspath(opts['blind']))
        with open(opts['blind'], encoding='utf-8-sig') as fh:
            blind = [json.loads(line) for line in fh if line.strip()]
        prov = fragment.provider(name)
        live = name not in ('mock', 'local')
        if live and not opts['dry_run'] and not getattr(settings, 'ASSISTANT_FRAGMENT_LIVE', False):
            raise CommandError('Живой экзамен %s выключен: только --dry-run до решения о расходах.' % name)
        rng = random.Random(opts['seed'])
        order = blind[:]
        rng.shuffle(order)
        codes = ['X%02d' % i for i in range(1, len(order) + 1)]
        rng.shuffle(codes)
        mapping = {code: case['id'] for code, case in zip(codes, order)}
        with open(os.path.join(out, 'mapping.local.json'), 'w', encoding='utf-8') as fh:
            json.dump(mapping, fh, ensure_ascii=False, indent=1)  # соответствие только локально
        answers, requests = [], []
        for code, case in zip(codes, order):
            with open(os.path.join(base, case['path']), 'rb') as fh:
                png = fragment.clean_image(fh.read())
            if opts['dry_run'] and live:
                body = prov.request(png, fragment.EXAM_INSTRUCTION)
                body['messages'][0]['content'][1]['image_url']['url'] = 'sha256:%s bytes:%d' % (
                    hashlib.sha256(png).hexdigest()[:16], len(png))
                requests.append({'code': code, 'body': body})
                continue
            started = time.monotonic()
            try:
                action, text = self._exam_read(prov, png)
            except Exception as exc:  # сбой считаем сбоем, а не отказом
                action, text = 'error', ''
                self.stderr.write('%s: %s' % (code, type(exc).__name__))
            answers.append({'id': mapping[code], 'code': code, 'text': text, 'action': action,
                            'ms': int((time.monotonic() - started) * 1000),
                            'rub': prov.rub_per_image or 0})
        if requests:
            with open(os.path.join(out, 'requests.dry.jsonl'), 'w', encoding='utf-8') as fh:
                for r in requests:
                    fh.write(json.dumps(r, ensure_ascii=False) + '\n')
            summary = {'provider': name, 'model': prov.model, 'dry_run': True,
                       'requests': len(requests), 'sent': 0, 'rub': 0,
                       'price_known': prov.rub_per_image is not None}
        else:
            with open(os.path.join(out, 'answers.jsonl'), 'w', encoding='utf-8') as fh:
                for a in answers:
                    fh.write(json.dumps({k: a[k] for k in ('id', 'text', 'action', 'ms', 'rub')},
                                        ensure_ascii=False) + '\n')
            summary = dict(provider=name, **self._score(opts['gold'], answers)) if opts['gold'] \
                else {'provider': name, 'answers': len(answers)}
        with open(os.path.join(out, 'summary.json'), 'w', encoding='utf-8') as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=1)
        self.stdout.write(json.dumps(summary, ensure_ascii=False))

    @staticmethod
    def _exam_read(prov, png):
        if isinstance(prov, fragment._OpenAICompat):
            raw = prov.ask(png, fragment.EXAM_INSTRUCTION)
            data = json.loads(raw[raw.find('{'):raw.rfind('}') + 1])
            action = data.get('action') if data.get('action') in ('confirm', 'reread') else 'error'
            return action, str(data.get('text') or '') if action == 'confirm' else ''
        text = prov.read(png, 'line')['text']
        return ('confirm', text) if text else ('reread', '')

    @staticmethod
    def _score(gold_path, answers):
        """Счёт как у exam.py пакета R9: точное совпадение после снятия пробелов."""
        with open(gold_path, encoding='utf-8-sig') as fh:
            gold = {g['id']: g for g in (json.loads(line) for line in fh if line.strip())}
        pred = {a['id']: a for a in answers}
        if set(gold) != set(pred):
            raise CommandError('Ответов не на все случаи экзамена.')
        ok, wrong, miss, bad = 0, [], [], []
        for k, g in gold.items():
            r = pred[k]
            if g['action'] == 'reread':
                if r['action'] != 'reread':
                    bad.append(k)
                continue
            if r['action'] != 'confirm':
                miss.append(k)
            elif re.sub(r'\s', '', r['text'].replace('≤', '<=').replace('−', '-')) == g['text']:
                ok += 1
            else:
                wrong.append(k)
        times = sorted(a['ms'] for a in answers)
        rub = round(sum(a['rub'] for a in answers), 4)
        return {'readable': sum(g['action'] == 'confirm' for g in gold.values()), 'exact': ok,
                'wrong': sorted(wrong), 'miss': sorted(miss), 'failed_reread': sorted(bad),
                'errors': sum(a['action'] == 'error' for a in answers),
                'p50_ms': statistics.median(times), 'p95_ms': times[int(0.95 * (len(times) - 1))],
                'rub': rub, 'rub_per_exact': round(rub / ok, 4) if ok else None,
                'sieve_passed': not bad and not wrong and ok >= 21}
