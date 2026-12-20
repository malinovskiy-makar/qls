"""Замер визуальных поставщиков «Показать фрагмент»: цена, время, ошибки (R8, 20.12.2026).

    manage.py assistant_vision_bench --out DIR                 # синтетика, поставщик mock
    manage.py assistant_vision_bench --cases F.jsonl --out DIR # свои случаи (тоже синтетика)

Строка случая: {"id", "image" (путь к PNG), "kind" (line|axes), "expected"}.
Без `--cases` команда сама рисует синтетические строки и оси: текст на картинке и
подпись для подменного поставщика (с типичными ошибками распознавания, чтобы
ветку «Исправить» было на чём проверить).

Живые поставщики (`glm`, `yandex`) этой командой в этом выпуске НЕ вызываются:
нужен `ASSISTANT_FRAGMENT_LIVE=1` и отдельное решение владельца о расходах.
Реальные работы учеников сюда не подаются никогда, только синтетика.
"""
import json
import os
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

    def handle(self, *args, **opts):
        name = opts['provider']
        if name != 'mock' and not getattr(settings, 'ASSISTANT_FRAGMENT_LIVE', False):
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
                         'rub': prov.rub_per_image if not error else 0.0, 'error': error})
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
