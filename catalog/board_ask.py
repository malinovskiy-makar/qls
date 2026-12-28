"""Синий ящик доски: вопрос помощнику про обведённый кусок листа.

Ученик обводит на доске (`/board/`) кусок решения и выбирает, что сделать:
объяснить, найти ошибку или переписать в конспект. Доска присылает картинку
ТОЛЬКО обведённого куска; если рядом лежит карточка задачи каталога — её
номер, и тогда к запросу добавляется условие видимой задачи.

⚠️ ЧТО УХОДИТ В МОДЕЛЬ: картинка куска и текст условия. Ни имени, ни класса,
ни остальной доски (правило слоя ИИ, problems/ai/CLAUDE.md). Защита согласием —
во вьюхе `api_board_ask` (`@ai_consent_required`), учёт места вызова —
`legal/tests/test_ai_consent.py::CallSiteInventoryTests`.

Поставщик и модель — те же, что у чата на задаче (`catalog.chat`): тот же
суточный денежный потолок `catalog_chat` считает и эти вопросы.
"""
import base64
import binascii
import hashlib

from django.conf import settings

from problems.ai import core, prompts

from . import chat

MODES = {
    'explain': 'Объясни, что здесь происходит, по шагам и простыми словами. '
               'Готовый ответ к задаче не называй, если его нет на картинке.',
    'mistake': 'Найди первую ошибку в этом куске решения. Назови строку и что '
               'не так, подскажи, как исправить, но не решай задачу за ученика. '
               'Ошибок нет — так и скажи.',
    'notes': 'Перепиши этот кусок в аккуратный короткий конспект: определения, '
             'формулы, вывод. Ничего не добавляй от себя.',
}
#: Свой вопрос человека: доска шлёт `mode: ask` и текст в `question`.
QUESTION_MAX = 1000
#: Потолок картинки после base64: доска шлёт PNG куска не больше 1600 px.
IMAGE_MAX_BYTES = 3 * 1024 * 1024
SCHEMA = chat.CHAT_SCHEMA
MAX_TOKENS = 1500

SYSTEM = """ЗАДАЧА: помочь ученику с куском рукописного решения на онлайн-доске урока
экономики. Тебе дают картинку куска, который ученик обвёл, иногда условие
задачи и просьбу: объяснить, найти ошибку или сделать конспект.

1. Отвечай по-русски, коротко, по делу. Формулы — простым текстом
   (Q = 100 − 2P), без LaTeX.
2. Опирайся на то, что видно на картинке. Не видно или не читается — так и
   скажи, не угадывай.
3. Верни только `reply`."""


class BadRequest(ValueError):
    """Запрос доски не годится: слова для человека в тексте исключения."""


def decode_png(data_url):
    """`data:image/png;base64,…` → base64 без префикса. Только PNG и JPEG."""
    raw = str(data_url or '')
    for media in ('image/png', 'image/jpeg'):
        prefix = 'data:%s;base64,' % media
        if raw.startswith(prefix):
            body = raw[len(prefix):]
            if len(body) > IMAGE_MAX_BYTES:
                raise BadRequest('Кусок слишком большой: обведите поменьше.')
            try:
                blob = base64.b64decode(body, validate=True)
            except (binascii.Error, ValueError):
                raise BadRequest('Картинка повреждена.')
            magic = b'\x89PNG' if media == 'image/png' else b'\xff\xd8\xff'
            if not blob.startswith(magic):
                raise BadRequest('Картинка повреждена.')
            return media, body, hashlib.sha256(blob).hexdigest()
    raise BadRequest('Нужна картинка обведённого куска.')


def ask(user, mode, image, problem=None, question=''):
    """Один вопрос синего ящика. Возвращает текст ответа или бросает AiUnavailable."""
    question = str(question or '').strip()[:QUESTION_MAX]
    if mode == 'ask' and question:
        todo = 'Ответь на вопрос ученика про этот кусок, не решая задачу за него. Вопрос: ' + question
    elif mode in MODES:
        todo = MODES[mode]
    elif mode == 'ask':
        raise BadRequest('Напишите вопрос.')
    else:
        raise BadRequest('Не понял, что сделать с куском.')
    media, body, digest = decode_png(image)
    lines = [todo]
    if problem is not None:
        lines.append('УСЛОВИЕ ЗАДАЧИ (№%d):\n%s' % (problem.pk, problem.statement or ''))
        for part in problem.parts.all():
            lines.append('%s %s' % (part.label or '', part.statement or ''))
    # Хеш картинки в тексте — ключ кэша ответов (как у фото в `catalog/attachments.py`).
    lines.append('[картинка куска доски, sha256 %s]' % digest)
    vision_model = getattr(settings, 'CATALOG_CHAT_VISION_MODEL', '') or None
    result = core.run(chat.PROFILE, '\n\n'.join(lines), SCHEMA, user,
                      images=[{'media_type': media, 'data': body}],
                      provider=chat.chat_provider(), model=vision_model,
                      system=[prompts.CORE, SYSTEM], max_tokens=MAX_TOKENS)
    reply = str((result.data or {}).get('reply') or '').strip()
    if not reply:
        raise core.AiUnavailable('Помощник не ответил. Попробуйте обвести иначе.')
    return reply[:6000]
