"""«Показать фрагмент»: строка или оси с картинки → «Верно / Исправить» → проверка одного перехода.

Режим для сотрудников за флагом `ASSISTANT_FRAGMENT` (R8, 20.12.2026). Шаги:

1. `read` — картинка фрагмента уходит визуальному поставщику, назад приходит
   распознанная строка (`line`) или описание осей (`axes`). Человек видит её и
   жмёт «Верно» или правит текст. Подписанный жетон держит распознанное и задачу.
2. `check` — подтверждённая строка идёт в обычный сервис помощника режимом
   проверки с ходом ученика. Тур, домашка и запрет баллов работают как везде.

Поставщики сменные (`ASSISTANT_VISION_PROVIDER`): `mock` — без сети, читает
подпись из синтетической картинки; `glm` и `yandex` — заготовки живых вызовов,
они ОТКАЗЫВАЮТ, пока не включён `ASSISTANT_FRAGMENT_LIVE`. В этом выпуске живые
вызовы не разрешены: никаких реальных работ во внешние API без отдельного решения.
"""
import base64
import io
import json
import time

from django.conf import settings
from django.core import signing

SALT = 'assistant.fragment.v1'
TOKEN_AGE = 30 * 60
MAX_BYTES = 5 * 1024 * 1024
MAX_SIDE = 1600
MOCK_KEY = 'weco-mock'
KINDS = ('line', 'axes')


class Refused(Exception):
    """Поставщик не вызван: живые вызовы выключены или картинка не годится."""


def enabled(user):
    return bool(getattr(settings, 'ASSISTANT_FRAGMENT', False)) and \
        getattr(user, 'is_authenticated', False) and getattr(user, 'is_staff', False)


def clean_image(raw):
    """PNG без метаданных (EXIF, геометка) и не больше MAX_SIDE по стороне.

    Подпись подменного поставщика (`weco-mock`) сохраняется: это синтетика из
    нашего же генератора, а не данные человека.
    """
    from PIL import Image, PngImagePlugin

    if not raw or len(raw) > MAX_BYTES:
        raise Refused('Картинка пустая или больше 5 МБ.')
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception as exc:  # Pillow поднимает разные классы на битом файле
        raise Refused('Не картинка.') from exc
    if img.format not in ('PNG', 'JPEG', 'WEBP'):
        raise Refused('Нужен PNG, JPEG или WEBP.')
    mock = (getattr(img, 'text', None) or {}).get(MOCK_KEY, '')
    img = img.convert('RGB')
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    info = PngImagePlugin.PngInfo()
    if mock:
        info.add_text(MOCK_KEY, mock)
    out = io.BytesIO()
    img.save(out, format='PNG', pnginfo=info)
    return out.getvalue()


class Mock:
    """Без сети. Читает подпись из синтетической картинки, иначе честно «не распознано»."""
    name, rub_per_image = 'mock', 0.0

    def read(self, png, kind):
        from PIL import Image

        text = (getattr(Image.open(io.BytesIO(png)), 'text', None) or {}).get(MOCK_KEY, '')
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            data = {}
        seen = data.get('ocr', data.get('text', ''))
        return {'kind': kind, 'text': seen, 'confidence': 0.9 if seen else 0.0}


class _Live:
    """Общее у живых поставщиков: отказ, пока живые вызовы не разрешены."""
    name, rub_per_image = 'live', 0.0

    def _allow(self):
        if not getattr(settings, 'ASSISTANT_FRAGMENT_LIVE', False):
            raise Refused('Живые визуальные вызовы выключены (ASSISTANT_FRAGMENT_LIVE).')

    @staticmethod
    def prompt(kind):
        if kind == 'axes':
            return ('На картинке фрагмент графика. Перепиши подписи осей, отмеченные точки и '
                    'уравнения линий, как они написаны. Ничего не решай и не дополняй.')
        return ('На картинке одна строка решения по экономике. Перепиши её дословно в виде '
                'текста с формулами, без исправлений и без решения.')


class Glm(_Live):
    """GLM с картинкой через совместимый с OpenAI интерфейс. Не проверен вживую."""
    name = 'glm'
    rub_per_image = 0.5  # оценка до замера: пересчитать по счёту поставщика

    def read(self, png, kind):
        self._allow()
        import os

        from openai import OpenAI

        from problems.ai.providers import GLMProvider

        client = OpenAI(api_key=os.environ.get('GLM_API_KEY', ''), base_url=GLMProvider.BASE_URL,
                        max_retries=0, timeout=60)
        url = 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')
        resp = client.chat.completions.create(
            model=getattr(settings, 'ASSISTANT_VISION_GLM_MODEL', 'glm-4.5v'), max_tokens=400,
            messages=[{'role': 'user', 'content': [
                {'type': 'text', 'text': self.prompt(kind)},
                {'type': 'image_url', 'image_url': {'url': url}}]}])
        return {'kind': kind, 'text': (resp.choices[0].message.content or '').strip(),
                'confidence': None}


class Yandex(_Live):
    """Yandex Vision OCR (распознавание текста). Не проверен вживую."""
    name = 'yandex'
    rub_per_image = 0.15  # оценка до замера: пересчитать по тарифу

    def read(self, png, kind):
        self._allow()
        import os
        import urllib.request

        body = json.dumps({'mimeType': 'PNG', 'languageCodes': ['ru', 'en'], 'model': 'page',
                           'content': base64.b64encode(png).decode('ascii')}).encode()
        req = urllib.request.Request(
            'https://ocr.api.cloud.yandex.net/ocr/v1/recognizeText', data=body, method='POST',
            headers={'Content-Type': 'application/json',
                     'Authorization': 'Api-Key %s' % os.environ.get('YANDEX_VISION_API_KEY', '')})
        # Адрес постоянный и https, ввод человека в него не попадает.
        with urllib.request.urlopen(req, timeout=30) as resp:  # nosec B310
            data = json.loads(resp.read())
        text = ((data.get('result') or {}).get('textAnnotation') or {}).get('fullText', '')
        return {'kind': kind, 'text': text.strip(), 'confidence': None}


PROVIDERS = {'mock': Mock, 'glm': Glm, 'yandex': Yandex}


def provider(name=''):
    name = name or getattr(settings, 'ASSISTANT_VISION_PROVIDER', 'mock')
    return PROVIDERS.get(name, Mock)()


def read(user, problem, raw, kind='line', name=''):
    """Распознать фрагмент. Возвращает распознанное, жетон и замер времени."""
    kind = kind if kind in KINDS else 'line'
    png = clean_image(raw)
    prov = provider(name)
    started = time.monotonic()
    seen = prov.read(png, kind)
    ms = int((time.monotonic() - started) * 1000)
    token = signing.dumps({'u': user.pk, 'p': problem.pk, 'k': kind, 't': seen['text'][:600],
                           'v': prov.name}, salt=SALT)
    return {'kind': kind, 'text': seen['text'], 'confidence': seen.get('confidence'),
            'provider': prov.name, 'ms': ms, 'rub': prov.rub_per_image, 'token': token}


def unpack(user, token):
    """Жетон этого же человека не старше 30 минут, иначе None."""
    try:
        data = signing.loads(token or '', salt=SALT, max_age=TOKEN_AGE)
    except signing.BadSignature:
        return None
    return data if data.get('u') == user.pk else None


def line_for_check(data, verdict, corrected):
    """Строка, которую проверяем: распознанная («Верно») или исправленная человеком."""
    if verdict == 'ok':
        return data['t']
    return str(corrected or '').strip()[:600]
