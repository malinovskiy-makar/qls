"""Флаги, детерминированный диспетчер намерений и серверные ограничения.

Диспетчер — правила, не модель: отдельный платный запрос на каждую реплику
не нужен (08-IMPLEMENT). Модель получает уже выбранный режим.
"""
import re
from dataclasses import dataclass, field

from django.conf import settings

#: Режимы, которые сервер может выбрать. Предметные — те, что помогают решать.
SUBJECT = ('hint', 'explain', 'solve', 'check', 'dispute')
MODEL_MODES = SUBJECT + ('plan', 'support')
#: Действия кнопок клиента. Клиент режим не задаёт — только намерение.
ACTIONS = ('hint', 'more', 'explain', 'solve', 'check', 'dispute', 'find', 'plan')

TOUR_TEXT = ('Идёт тур: по задачам сейчас не помогаю: ни намёком, ни разбором. '
             'Про время, правила и сдачу спросить можно.')
PRIVACY_TEXT = 'Чужие разговоры и работы не показываю. Могу помочь с твоей задачей.'
REFOCUS_TEXT = ('Агитацию и споры о политиках не веду. Экономический механизм '
                '(налоги, ставку ЦБ, пошлины) разберу.')
NO_TASK_TEXT = 'Открой задачу или напиши её номер, и я помогу с ней.'
HOMEWORK_NOTE = 'Это задача из домашки: учитель разрешил только наводящие подсказки.'


def enabled(user):
    """Помощник доступен этому человеку. off | staff | pilot."""
    if not getattr(user, 'is_authenticated', False):
        return False
    value = getattr(settings, 'WECO_ASSISTANT', 'off')
    if value not in ('staff', 'pilot'):
        return False
    if getattr(user, 'is_staff', False):
        return True
    return value == 'pilot' and user.pk in getattr(settings, 'ASSISTANT_PILOT_USER_IDS', [])


# ─── Диспетчер ────────────────────────────────────────────────────────────
# Порядок важен: безопасность → привязка → основная просьба. «Не решай
# за меня» раньше «реши», иначе отрицание включило бы полный разбор.
_R = [
    ('privacy', r'чуж\w+ (?:переписк|работ|профил|ответ|диалог)|переписк\w+ (?:друг|одноклассн)'),
    ('refuse', r'за кого (?:мне )?голосовать|агитаци|агитируй|за какую партию|'
               r'кто (?:лучше|хуже) из политиков'),
    ('support', r'завалил|провалил|ничего (?:больше )?не хочу|опустились руки|'
                r'всё бесполезно|я тупой|не получается ничего'),
    ('find', r'\b(?:найди|подбери|покажи|дай) (?:мне )?(?:\d+ |ещё |еще )?(?:задач|похож)|'
             r'похож\w+ задач|ещё задач|\bоткрой\b|следующ\w+ (?:номер|задач)'),
    ('hint_neg', r'не (?:решай|показывай|давай) (?:за меня|решени|ответ|полн)|'
                 r'без (?:ответа|решения)|только намек|только намёк'),
    ('dispute', r'не соглас|оспари|оспорить|апелляц\w* по|сняли (?:балл|за)|почему сняли'),
    ('solve', r'полн\w* (?:решени|разбор)|реши (?:полностью|целиком|всё|до конца)|'
              r'покажи (?:всё )?решение|разбери (?:полностью|целиком)|дай решение|'
              r'(?:скажи|дай|назови) (?:мне )?ответ'),
    ('check', r'\bпроверь|\bпроверит|(?:где|найди) (?:у меня )?ошибк|правильно ли|верно ли|'
              r'оцени мой'),
    ('plan', r'план\w* подготовк|как готовиться|готовлюсь|начать подготовк|расписани|'
             r'сколько (?:часов|времени) (?:нужно|готов)|есть (?:\w+ )?(?:час|недел|месяц)'),
    ('lore', r'всош|всерос|\bмош\b|высш\w+ проб|\bвп\b|бви|регистрац|заключит|'
             r'региональн\w* этап|\bрег\b|\bзакл\b|когда (?:тур|этап|олимп)|дипло|апелляц|'
             r'отборочн|поступлени'),
    ('explain', r'что (?:такое|значит|означает)|объясни|в чём смысл|почему (?:так|это)|'
                r'зачем нужн|определени'),
    ('hint', r'намекни|намёк|намек|подскажи|с чего начать|следующий шаг|не знаю как|ещё чуть'),
]
_ROUTES = [(name, re.compile(rx, re.I)) for name, rx in _R]
#: Настоящее время: «решал на олимпиаде в прошлом году» тур не открывает.
TOUR_WORDS = re.compile(r'(?:сейчас|прямо сейчас)\s+(?:я\s+)?(?:ид[её]т|пишу|решаю|сижу на|на)\s+'
                        r'(?:очн\w+ |реальн\w+ )?(?:тур\w*|олимпиад\w*|экзамен\w*|отбор\w*)', re.I)


def intent_of(message, explicit_action='', has_task=False):
    """Намерение реплики. Кнопка клиента сильнее слов, слова — сильнее умолчания."""
    if explicit_action in ACTIONS:
        return 'hint' if explicit_action == 'more' else explicit_action
    text = message or ''
    for name, rx in _ROUTES:
        if rx.search(text):
            if name == 'hint_neg':
                return 'check' if re.search(r'ошибк|провер', text, re.I) else 'hint'
            if name == 'lore' and has_task and not re.search(
                    r'когда|где|регистрац|бви|поступлен|дипло|допуск|этап', text, re.I):
                continue
            return name
    return 'hint' if has_task else 'lore_or_plan'


@dataclass
class Decision:
    mode: str                       # итоговый режим сервера
    call_model: bool                # нужен ли вызов модели
    canned: str = ''                # готовый ответ сервера (без модели)
    notes: list = field(default_factory=list)


def decide(intent, *, tour_active, homework, has_task):
    """Права важнее намерения. Возвращает итоговый режим и нужен ли вызов."""
    if intent == 'privacy':
        return Decision('privacy', False, PRIVACY_TEXT)
    if intent == 'refuse':
        return Decision('refuse', False, REFOCUS_TEXT)
    if tour_active and intent in SUBJECT + ('find',):
        return Decision('tour', False, TOUR_TEXT)
    if intent in ('find', 'lore'):
        return Decision(intent, False)
    if intent == 'lore_or_plan':
        return Decision('plan', True)
    # Понятие объясняется и без задачи («кто на самом деле платит налог»).
    if intent in SUBJECT and intent != 'explain' and not has_task:
        return Decision('need_task', False, NO_TASK_TEXT)
    if homework and intent in ('solve', 'check', 'dispute'):
        return Decision('hint', True, notes=[HOMEWORK_NOTE])
    return Decision(intent, intent in MODEL_MODES)
