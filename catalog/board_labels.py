"""«Ровный график» доски: прочитать рукописные подписи (P, Q*, 120, МПВ).

Линии доска выпрямляет сама (`board/client/neat.js`), без сервера. Сюда уходят
только подписи: рисунок с пронумерованными рамками и те же подписи крупно, по
одной в клетке. Обратно — {номер: строка}; что не прочитано уверенно, того в
ответе нет, и на доске оно остаётся почерком человека.

Почему три чтения: одна модель ошибается примерно в каждой десятой подписи, а
одинаково ошибиться двум разным чтениям трудно. Берём то, что совпало у двух из
трёх (замер 28.12.2026 на 56 графиках: 231 подпись из 400 рамок, медиана 3,6 с,
около $0,001 за график).

⚠️ ЧТО УХОДИТ В МОДЕЛЬ: только картинка выделенного рисунка и номера рамок. Ни
имени, ни остальной доски. Согласие — во вьюхе `api_board_labels`
(`@ai_consent_required`), учёт места вызова — `legal/tests/test_ai_consent.py`.
"""
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout, as_completed

from django.db import connections

from problems.ai import core, providers

from . import chat
from .board_ask import BadRequest, decode_png

logger = logging.getLogger(__name__)

PROFILE = 'board_labels'
#: Больше подписей на одном графике не бывает: столько рамок уже не прочесть.
MAX_LABELS = 60
MAX_CHARS = 40
MAX_TOKENS = 3000
#: Сколько секунд человек ждёт подписи. Опоздавшее чтение не ждём, хватит двух.
WAIT = 20
FLASH, VISION = 'glm-5.3-flash', 'glm-4.6v'

SCHEMA = {'type': 'object', 'additionalProperties': {'type': ['string', 'null']}}
RULES = """Правила:
- Индекс пиши через _, степень или звёздочку сверху через ^: P_2^*, Q^*, MC_s, Q_{SR}. Дробь — через косую черту: 1/2.
- На осях обычно P, Q, x, y, K, L, q; у линий D, S, MC, MR, AC, ATC, AVC, AFC; у засечек числа. Используй это, чтобы различить похожие буквы и цифры, но не выдумывай: пиши то, что нарисовано. Бывают русские слова и сокращения: МПВ, КПВ, рынок, фирма, потолок, пол, дефицит, излишек, налог, субсидия.
- Если внутри не подпись (стрелка, точка, штриховка, кусок линии, скобка) или прочесть уверенно нельзя, ставь null.
- Если рамка захватила только часть числа или слова, тоже null.
Верни один JSON-объект: ключ — номер, значение — строка или null."""
SCENE = ('На картинке график по экономике, нарисованный от руки. Розовыми рамками с номерами '
         'отмечены места, где может быть подпись. Прочитай, что написано внутри каждой рамки.\n' + RULES)
TILES = ('На картинке клетки с номерами. В каждой клетке крупно показана одна рукописная подпись '
         'с графика по экономике. Прочитай каждую.\n' + RULES)

_NAME = (r'(?:\d+(?:[.,]\d+)?|MC|MR|AC|ATC|AVC|AFC|TC|TR|VC|FC|CS|PS|DWL|SW|Pr|min|max|MU|MRS'
         r'|[A-Za-z]\d?|π)')
_INDEX = r'(?:_(?:\{[^}]{1,4}\}|\w)|\^(?:\{[^}]{1,4}\}|[\w*])|\*)*'
#: Как выглядит подпись графика: 120, P_2^*, MR=D=AR, 200-2t.
_LABEL = re.compile(r'^[-(]?%s%s(?:[-+=/·;,()]?%s%s[;)]*)*$' % (_NAME, _INDEX, _NAME, _INDEX))
WORDS = {'мпв', 'кпв', 'рынок', 'фирма', 'потолок', 'пол', 'дефицит', 'излишек', 'налог', 'субсидия'}
_SUBSCRIPTS = str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')


def _key(text):
    """Подпись без различий записи: `Q_{SR}` и `Q_SR`, `0,25` и `0.25` — одно."""
    if not isinstance(text, str) or text.strip().lower() in ('', 'null'):
        return None
    s = re.sub(r'([₀-₉])', lambda m: '_' + m[1].translate(_SUBSCRIPTS), text)
    s = re.sub(r'[\s{}]' if re.search(r'\w\(.*\)', s) else r'[\s{}()\[\]]', '', s)
    s = s.replace('−', '-').replace('–', '-').replace(',', '.').replace('х', 'x').replace('×', 'x')
    return re.sub(r'(\^[^_^]+)(_[^_^]+)', r'\2\1', s).casefold() or None


def _tidy(text):
    """Одна запись для доски: степень через ^, длинный индекс в скобках."""
    s = re.sub(r'([₀-₉])', lambda m: '_' + m[1].translate(_SUBSCRIPTS), text.strip())
    # Звёздочку от руки модель часто видит как x или k.
    s = re.sub(r'\^[xхkк]$', '^*', s)
    s = re.sub(r'(?<=[\w}])\*$', lambda m: '*' if '^' in s else '^*', s)
    s = re.sub(r'_([A-Za-z]{2,})', r'_{\1}', s)
    return re.sub(r'\s*,\s*(?=[A-Z])', ', ', s)


def _parse(text):
    """JSON из ответа, хотя бы и обёрнутый текстом. Мусор — пустой ответ, а не
    исключение: иначе расход этого чтения не попал бы в суточный потолок."""
    try:
        data = json.loads(text[text.find('{'):text.rfind('}') + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def vote(answers):
    """Что показали хотя бы два чтения из трёх. `None` — читать не взялись."""
    keys = [_key(a) for a in answers]
    best = next((k for k in keys if k and keys.count(k) > 1), None)
    if best is None:
        return None
    raw = answers[keys.index(best)].strip()
    # Индекс из двух цифр — это буква оси, слипшаяся с числом под ней.
    if len(raw) > MAX_CHARS or re.search(r'_\{?\d{2}', raw):
        return None
    if keys.count(best) < 3:
        # Два голоса из трёх: лишняя осторожность, неверное число хуже почерка.
        other = next((k for k in keys if k and k != best), None)
        if other and (best in other or (re.search(r'\d', best) and re.search(r'\d', other))):
            return None
        if not _LABEL.match(raw.replace(' ', '')) and raw.casefold() not in WORDS:
            return None
        if re.fullmatch('[FfiIlо]', raw):
            return None
    return _tidy(raw)


def _one(provider, model, system, image, count):
    media, body, digest = image
    text = 'Номера: %s.\n[картинка подписей, sha256 %s]' % (', '.join(map(str, range(1, count + 1))), digest)
    try:
        # Без рассуждения (где модель это умеет) и без повторов: человек ждёт.
        # Чтения идут в потоках, поэтому расход пишет поток запроса (`log=False`).
        with providers.reasoning('none'), providers.no_retries():
            return core.run(PROFILE, text, SCHEMA, None, images=[{'media_type': media, 'data': body}],
                            provider=provider, model=model, system=[system], max_tokens=MAX_TOKENS,
                            timeout=WAIT, check_limit=False, check_budget=False, log=False, parse=_parse)
    finally:
        # Сбой поставщика `core.run` записывает в журнал сам, прямо отсюда:
        # соединение с базой, открытое в этом потоке, больше закрыть некому.
        connections.close_all()


def read(user, scene, tiles, count):
    """Прочитать `count` подписей. Возвращает {номер строкой: текст}."""
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 0
    if not 1 <= count <= MAX_LABELS:
        raise BadRequest('Не понял, сколько подписей на рисунке.')
    scene, tiles = decode_png(scene), decode_png(tiles)
    provider = chat.chat_provider()
    if not provider.is_available():
        raise core.AiUnavailable(provider.unavailable_reason(), kind='no_key')
    if core.used_today(user) >= core.daily_limit():
        raise core.AiUnavailable('На сегодня лимит обращений исчерпан.', kind='limit')
    if core.budget_exceeded(PROFILE):
        raise core.AiUnavailable('На сегодня исчерпан суточный бюджет чтения подписей.', kind='budget')

    jobs = [(FLASH, SCENE, scene), (VISION, SCENE, scene), (FLASH, TILES, tiles)]
    started = time.monotonic()
    answers, spent = [], {}
    pool = ThreadPoolExecutor(len(jobs), thread_name_prefix='board-labels')
    try:
        futures = {pool.submit(_one, provider, model, system, image, count): model
                   for model, system, image in jobs}
        for future in as_completed(futures, timeout=WAIT + 2):
            try:
                result = future.result()
            except core.AiUnavailable:
                continue
            if result.data:
                answers.append(result.data)
            if not result.cached:
                spent.setdefault(futures[future], []).append(result.usage)
    except FuturesTimeout:
        logger.warning('Подписи доски: успели %d чтения из %d', len(answers), len(jobs))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        # У моделей разные цены, поэтому строк расхода до двух, а человеку
        # засчитывается одно обращение: вторая строка — без пользователя.
        for i, (model, usages) in enumerate(sorted(spent.items())):
            core.record_usage(PROFILE, provider.name, model, usages, time.monotonic() - started,
                              user=None if i else user)
    if len(answers) < 2:
        raise core.AiUnavailable('Подписи прочитать не удалось: они остались как были.')
    out = {str(n): vote([a.get(str(n)) for a in answers]) for n in range(1, count + 1)}
    return {n: text for n, text in out.items() if text}
