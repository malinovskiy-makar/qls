"""Файлы разговора: фото, скриншоты и PDF ученика (22.12.2026, ADR 0184).

Одна страница — одно `ChatAttachment`, поэтому страницы можно переставить и удалить поштучно.
Хранится только пересобранный JPEG: сведений камеры, места съёмки и слоёв PDF в нём нет. Исходный
файл нигде не остаётся. Страница привязана к разговору (`thread`): открыть её можно в нём и нигде ещё.
"""
import base64
import io
import secrets
import uuid

from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from catalog import attachments

#: Страниц в одной работе и у человека за сутки.
WORK_MAX = 10
DAY_MAX = 40
SIDE = 1600
#: Больше точек в картинке не разворачиваем: защита памяти.
PIXELS_MAX = 60_000_000
QUALITY = 88
LINK_SECONDS = 600

TOO_MANY = 'В одной работе до %d страниц. Убери лишние или отправь их следующим сообщением.' % WORK_MAX
TOO_MANY_TODAY = 'На сегодня страниц достаточно: новые можно прислать завтра.'
BROKEN = 'Файл не открылся. Пришли фото или скриншот в JPG, PNG, WebP или PDF без пароля.'


class Refused(Exception):
    """Файл не принят: текст для ученика."""


def enabled():
    from . import agent

    return agent.enabled() and bool(getattr(settings, 'ASSISTANT_MEDIA', True))


def _jpeg(image):
    """Картинка → JPEG без сведений о съёмке, повёрнутая как надо, на белом фоне."""
    from PIL import Image, ImageOps

    if image.width * image.height > PIXELS_MAX:
        raise Refused('Картинка слишком большая. Сделай скриншот или уменьши фото.')
    image = ImageOps.exif_transpose(image)
    if image.mode not in ('RGB', 'L'):
        image = image.convert('RGBA')
        white = Image.new('RGB', image.size, (255, 255, 255))
        white.paste(image, mask=image.getchannel('A'))
        image = white
    image = image.convert('RGB')
    image.thumbnail((SIDE, SIDE))
    clean = Image.new('RGB', image.size)
    clean.paste(image)                  # новая картинка: прежние метаданные остаются в старой
    out = io.BytesIO()
    clean.save(out, 'JPEG', quality=QUALITY)
    return out.getvalue()


def pages_of(uploaded):
    """Файл → [(имя страницы, JPEG)]. Поднимает Refused."""
    kind, error = attachments.validate_upload(uploaded)
    if error:
        raise Refused(error)
    name = (uploaded.name or 'файл').replace('\\', '/').rsplit('/', 1)[-1][-60:]
    raw = uploaded.read()
    try:
        if kind != 'application/pdf':
            from PIL import Image

            with Image.open(io.BytesIO(raw)) as image:
                return [(name, _jpeg(image))]
        import fitz

        with fitz.open(stream=raw, filetype='pdf') as doc:
            if doc.needs_pass:
                raise Refused(BROKEN)
            if len(doc) > WORK_MAX:
                raise Refused('В файле %d страниц, а можно до %d. Пришли нужные страницы отдельно.' % (len(doc), WORK_MAX))
            out = []
            for n, page in enumerate(doc, 1):
                side = max(page.rect.width, page.rect.height)
                if side <= 0:
                    raise Refused(BROKEN)
                shot = page.get_pixmap(matrix=fitz.Matrix(SIDE / side, SIDE / side), alpha=False)
                out.append(('%s, стр. %d' % (name, n) if len(doc) > 1 else name,
                            shot.tobytes('jpeg', jpg_quality=QUALITY)))
            if not out:
                raise Refused(BROKEN)
            return out
    except Refused:
        raise
    except Exception:  # noqa: BLE001 — битый или хитрый файл: человеку нужен один понятный текст
        raise Refused(BROKEN) from None


def _today(user):
    from problems.models_platform import ChatAttachment

    start = timezone.localtime(timezone.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    return ChatAttachment.objects.filter(user=user, thread__isnull=False, created_at__gte=start).count()


def unsent(user, thread):
    """Загружено в этот разговор, но ещё не отправлено."""
    from problems.models_platform import ChatAttachment

    return ChatAttachment.objects.filter(user=user, thread=thread, turns_all__isnull=True).order_by('pk')


def add(user, thread, uploads):
    """Принять файлы в разговор → [ChatAttachment]. Все или ни одного."""
    from problems.models_platform import ChatAttachment

    pages = [page for one in uploads for page in pages_of(one)]
    if unsent(user, thread).count() + len(pages) > WORK_MAX:
        raise Refused(TOO_MANY)
    if _today(user) + len(pages) > DAY_MAX:
        raise Refused(TOO_MANY_TODAY)
    out = []
    try:
        with transaction.atomic():
            for name, data in pages:
                path = default_storage.save(
                    'chat/%s/%s.jpg' % (timezone.localdate().strftime('%Y/%m'), uuid.uuid4().hex), ContentFile(data))
                out.append(ChatAttachment(user=user, thread=thread, file=path, mime='image/jpeg', size=len(data),
                                          name=name[:80], pages=1, pages_json=[path]))
                out[-1].save()
    except Exception:
        for row in out:
            default_storage.delete(row.file.name)
        raise
    return out


def remove(row):
    path = row.file.name
    row.delete()
    if path:
        default_storage.delete(path)


def pick(user, thread, ids):
    """Страницы этого разговора в порядке `ids`; чего-то нет — None."""
    from problems.models_platform import ChatAttachment

    try:
        ids = list(dict.fromkeys(int(i) for i in ids))
    except (TypeError, ValueError):
        return None
    rows = ChatAttachment.objects.filter(user=user, thread=thread).in_bulk(ids)
    return [rows[i] for i in ids] if len(rows) == len(ids) else None


def card(row):
    return {'id': row.pk, 'name': row.name, 'size': row.size, 'at': row.created_at.isoformat(),
            'url': reverse('catalog:chat_attachment', args=[row.pk])}


def raw(row):
    """Байты сохранённой страницы или None, если файла уже нет."""
    try:
        with default_storage.open(row.file.name, 'rb') as handle:
            return handle.read()
    except OSError:
        return None


def parts(rows, label='Страница %d', first=1):
    """Страницы для модели: подпись и картинка парами. Имён файлов модели не говорим."""
    out = []
    for n, row in enumerate(rows, first):
        data = raw(row)
        if data is None:
            continue
        out += [{'type': 'text', 'text': label % n},
                {'type': 'image_url', 'image_url': {
                    'url': 'data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')}}]
    return out


# ─── Съёмка с телефона ─────────────────────────────────────────────────────

def _link_key(token):
    return 'assistant:photo:%s' % token


def make_link(user, thread):
    """Одноразовый ключ на десять минут: только загрузка и только в этот разговор."""
    token = secrets.token_urlsafe(16)
    cache.set(_link_key(token), {'user': user.pk, 'thread': str(thread)}, LINK_SECONDS)
    return token


def read_link(token):
    return cache.get(_link_key(token))


def burn_link(token):
    cache.delete(_link_key(token))
