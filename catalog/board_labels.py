"""«Ровный график» доски: прочитать рукописные подписи (P, Q*, 120, МПВ).

Линии доска выпрямляет сама (`board/client/neat.js`), без сервера. Сюда уходят
только подписи: рисунок с пронумерованными рамками и те же подписи крупно, по
одной в клетке. Обратно — {номер: строка}; что не прочитано уверенно, того в
ответе нет, и на доске оно остаётся почерком человека.

Почему четыре чтения: одна модель ошибается примерно в каждой шестой подписи, а
одинаково ошибиться двум разным чтениям трудно. Берём то, что совпало хотя бы у
двух. Замер 01.01.2027 на 196 размеченных подписях с 56 графиков, среднее двух
прогонов: верно 167, неверно 5; прежние три чтения — 158 и 7. Готовые
распознаватели рукописи (TrOCR, PaddleOCR, GLM-OCR) на этих подписях хуже.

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
- На осях обычно P, Q, x, y, K, L, q; у линий D, S, MC, MR, AC, ATC, AVC, AFC, TC, VC, FC, TR, у областей CS, PS, DWL, Ex, Im, Tx, GS; у засечек числа. Используй это, чтобы различить похожие буквы и цифры, но не выдумывай: пиши то, что нарисовано. Бывают русские слова и сокращения: МПВ, КПВ, рынок, фирма, потолок, пол, дефицит, излишек, налог, субсидия.
- Если внутри не подпись (стрелка, точка, штриховка, кусок линии, скобка) или прочесть уверенно нельзя, ставь null.
- Если рамка захватила только часть числа или слова, тоже null.
Верни один JSON-объект: ключ — номер, значение — строка или null."""
SCENE = ('На картинке график по экономике, нарисованный от руки. Розовыми рамками с номерами '
         'отмечены места, где может быть подпись. Прочитай, что написано внутри каждой рамки.\n' + RULES)
TILES = ('На картинке клетки с номерами. В каждой клетке крупно показана одна рукописная подпись '
         'с графика по экономике. Прочитай каждую.\n' + RULES)

_NAME = (r'(?:\d+(?:[.,]\d+)?|MC|MR|AC|ATC|AVC|AFC|TC|TR|VC|FC|CS|PS|DWL|SW|GS|NE|Ex|Im|Tx|Pr|min|max|MU|MRS'
         r'|[A-Za-z]\d?|π)')
_INDEX = r'(?:_(?:\{[^}]{1,4}\}|\w)|\^(?:\{[^}]{1,4}\}|[\w*])|\*)*'
#: Как выглядит подпись графика: 120, P_2^*, MR=D=AR, 200-2t.
_LABEL = re.compile(r'^[-(]?%s%s(?:[-+=/·;,()]?%s%s[;)]*)*$' % (_NAME, _INDEX, _NAME, _INDEX))
WORDS = {'мпв', 'кпв', 'рынок', 'фирма', 'потолок', 'пол', 'дефицит', 'излишек', 'налог', 'субсидия'}
#: Где стоит подпись (`roleOf` в neat-labels.js) и чего там ждать. Счёт по
#: 729 графикам с уроков (28.12.2026), подписаны оси у 541: вертикальная —
#: P 272, y 165, TC 16, π 9, q 7; горизонтальная — Q 309, x 184, q 15, L 4.
PLACES = {
    'up': 'имя вертикальной оси, чаще всего P или y, реже TC, π, MC, q',
    'right': 'имя горизонтальной оси, чаще всего Q или x, реже q, L, t',
    'left': 'у засечки вертикальной оси: число или P с индексом',
    'below': 'у засечки горизонтальной оси: число или Q с индексом',
}
#: Русские буквы, неотличимые на письме от латинских.
_TWINS = str.maketrans('АВЕКМНОРСТХУ', 'ABEKMHOPCTXY')
_DIGIT = {'S': '5', 's': '5', 'O': '0', 'o': '0', 'I': '1', 'l': '1', '|': '1', 'Z': '2', 'B': '8'}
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


_PAIR = re.compile(r'"(\d{1,3})"\s*:\s*(null|"[^"\\\n]*")(?=\s*[,}])')


def _parse(text):
    """JSON из ответа, хотя бы и обёрнутый текстом. Мусор — пустой ответ, а не
    исключение: иначе расход этого чтения не попал бы в суточный потолок."""
    try:
        data = json.loads(text[text.find('{'):text.rfind('}') + 1])
    except ValueError:
        # GLM-4.6V иногда теряет кавычку у одного номера: остальные целы.
        return {n: None if v == 'null' else v[1:-1] for n, v in _PAIR.findall(text)}
    return data if isinstance(data, dict) else {}


def by_place(text, place):
    """Прочитанное с поправкой на место: D у верха вертикальной оси — это P."""
    if not isinstance(text, str):
        return None
    s = text.strip()
    if 0 < len(s) <= 3 and s.translate(_TWINS).isascii():
        s = s.translate(_TWINS)
    # Средние и предельные издержки: скруглённая C читается как e.
    s = re.sub(r'^(M|A|AV|AF|AT)[eе]$', r'\1C', s)
    if s.upper() in ('MC', 'MR', 'AC', 'ATC', 'AVC', 'AFC', 'TC', 'TR', 'VC', 'FC', 'DWL'):
        s = s.upper()
    base, rest = s[:1], s[1:]
    star = rest in ('', '*', '^*')
    if place == 'up' and star and base in tuple('DRpρþÞ'):
        return 'P' + rest
    if place == 'right' and star and base in tuple('DRaGO&@ΩЯ'):
        return 'Q' + rest
    if place == 'left' and rest[:1] in tuple('_^*') and base in tuple('DRpρþÞ'):
        return 'P' + rest
    if place == 'below' and rest[:1] in tuple('_^*') and base in tuple('DRaGO&@Ω'):
        return 'Q' + rest
    if place in ('left', 'below') and not rest:
        return _DIGIT.get(s, s)
    return s


def vote(answers):
    """Что показали хотя бы два чтения и больше, чем что-нибудь другое.
    `None` — читать не взялись."""
    keys = [_key(a) for a in answers]
    ranked = sorted({k for k in keys if k}, key=keys.count, reverse=True)
    best = ranked[0] if ranked else None
    if best is None or keys.count(best) < 2 or (len(ranked) > 1 and keys.count(ranked[1]) == keys.count(best)):
        return None
    raw = answers[keys.index(best)].strip()
    # Индекс из двух цифр — это буква оси, слипшаяся с числом под ней.
    if len(raw) > MAX_CHARS or re.search(r'_\{?\d{2}', raw):
        return None
    if keys.count(best) < 3:
        # Всего два голоса: лишняя осторожность, неверное число хуже почерка.
        if any(best in k or (re.search(r'\d', best) and re.search(r'\d', k)) for k in ranked[1:]):
            return None
        if not _LABEL.match(raw.replace(' ', '')) and raw.casefold() not in WORDS:
            return None
        if re.fullmatch('[FfiIlо]', raw):
            return None
    return _tidy(raw)


def _one(provider, model, system, image, count, hint):
    media, body, digest = image
    text = 'Номера: %s.%s\n[картинка подписей, sha256 %s]' % (', '.join(map(str, range(1, count + 1))), hint, digest)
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


def _hint(places):
    """Подсказка о местах: только наши слова, из запроса берётся лишь выбор места."""
    lines = []
    for place, words in PLACES.items():
        numbers = [str(i) for i, p in enumerate(places, 1) if p == place]
        if numbers:
            lines.append('%s — %s.' % (', '.join(numbers), words))
    return '\nГде стоят (это подсказка, пиши то, что нарисовано):\n' + '\n'.join(lines) if lines else ''


def read(user, scene, tiles, count, places=None):
    """Прочитать `count` подписей. Возвращает {номер строкой: текст}."""
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 0
    if not 1 <= count <= MAX_LABELS:
        raise BadRequest('Не понял, сколько подписей на рисунке.')
    # Места необязательны: старая вкладка доски их не присылает.
    places = places if isinstance(places, list) and len(places) == count else [None] * count
    hint = _hint(places)
    scene, tiles = decode_png(scene), decode_png(tiles)
    provider = chat.chat_provider()
    if not provider.is_available():
        raise core.AiUnavailable(provider.unavailable_reason(), kind='no_key')
    if core.used_today(user) >= core.daily_limit():
        raise core.AiUnavailable('На сегодня лимит обращений исчерпан.', kind='limit')
    if core.budget_exceeded(PROFILE):
        raise core.AiUnavailable('На сегодня исчерпан суточный бюджет чтения подписей.', kind='budget')

    jobs = [(FLASH, SCENE, scene), (VISION, SCENE, scene), (FLASH, TILES, tiles), (VISION, TILES, tiles)]
    started = time.monotonic()
    answers, spent = [], {}
    pool = ThreadPoolExecutor(len(jobs), thread_name_prefix='board-labels')
    try:
        futures = {pool.submit(_one, provider, model, system, image, count, hint): model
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
    out = {str(n): vote([by_place(a.get(str(n)), places[n - 1]) for a in answers]) for n in range(1, count + 1)}
    return {n: text for n, text in out.items() if text}
