"""Одна реплика единого помощника — общий путь для главной и карточки.

Порядок (08-IMPLEMENT, ревью R5): размер → привязка к задаче и версии →
тур (по базе и по словам) → повтор по ключу (с проверкой прав СЕЙЧАС) →
режим → справка без модели → разрешённые фрагменты и действия → резерв
денег → модель → проверка ответа → тур ещё раз перед доставкой → запись
конверта. Отказ, переход по номеру и справка по олимпиаде модель не вызывают.

Учебная ветка = беседа (`thread`) + задача + версия условия: история другой
задачи или прежней редакции в запрос не попадает, а полный разбор не
попадает в историю намёка.
"""
import json
import logging
import re
import time
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from catalog import coach
from problems.ai import core, providers

from . import calc, context, evidence, finder, knowledge, meter, policy, prompts, quota, site, source_check, web, wire
from . import tour as tour_words

logger = logging.getLogger(__name__)

PROFILE = meter.PROFILE
MESSAGE_MAX = 2000
QUOTE_MAX = 300
HISTORY_PAIRS = 3
#: Через сколько секунд незавершённая реплика считается оборванной.
STALE_SECONDS = 200        # больше самого долгого хода (agent.LONG_SECONDS): работающий ответ отказом не считаем
# Глубина рассуждения по режиму (решение Макара 20.12.2026): в проверке, споре и
# олимпиадных вопросах модель ошибалась в счёте на low (C26, C31, C42 живого A/B).
# Режима нет в словаре — общий AI_REASONING_EFFORT, как раньше.
EFFORT = {'check': 'high', 'dispute': 'high', 'olympiad': 'high'}
# Потолок выхода включает рассуждение: на low оно доходило до 357 токенов в проверке,
# на high запас больше. Цена и время high ещё не измерены.
MAX_TOKENS = {'hint': 1500, 'explain': 2000, 'solve': 6000, 'check': 6000, 'dispute': 6000,
              'plan': 2500, 'support': 1200, 'olympiad': 4000}
# Предел на сбой модели, а не на вкус: оплаченный ответ из-за длины не выбрасываем
# (22.12.2026). Формулы в LaTeX длиннее того, что видно на экране.
REPLY_MAX = {'hint': 1200, 'explain': 8000, 'solve': 16000, 'check': 6000, 'dispute': 6000,
             'plan': 8000, 'support': 4000, 'olympiad': 6000}
#: Где нужна прошлая попытка ученика. В объяснении понятия и плане — нет.
ATTEMPT_MODES = ('hint', 'check', 'dispute')
#: Где сервер считает арифметику ученика калькулятором и кладёт модели факты.
CALC_MODES = ('hint', 'check', 'dispute')
#: Тяжёлые ходы идут на ASSISTANT_MODEL (GLM-5.3), простые — на ASSISTANT_SIMPLE_MODEL
#: (GLM-5.3-Flash), только при ASSISTANT_FLASH_SIMPLE=1. Решение после замера.
SIMPLE_MODES = ('hint', 'explain', 'theory')
RETRY_TEXT = coach.RETRY
#: Без задачи «какая строка вызывает сомнение?» бессмысленно: строк нет.
RETRY_FREE = 'Не получилось собрать короткий ответ. Сузь вопрос: тема, олимпиада или сколько у тебя времени.'
OFF_TEXT = ('Помощник по задачам сейчас выключен. Поиск задач и справка по олимпиадам '
            'работают.')
BUDGET_TEXT = 'Помощник на этот месяц выбрал общий бюджет пилота. Поиск и справка работают.'
PRICE_TEXT = 'Помощник сейчас недоступен: у модели не настроена цена. Поиск и справка работают.'
MEDIA_TEXT = 'Фото и листы пока не принимаю. Перепиши спорную строку текстом.'
STALE_TEXT = 'Ответ на этот вопрос не пришёл. Отправь его ещё раз.'
CONFLICT_TEXT = 'Этот ключ уже занят другой репликой. Обнови страницу и спроси заново.'
NUMBER_WORDS = (r'ноль|один|одн\w+|два|две|двух|три|тр[её]х|четыр\w+|пят\w*|шест\w*|сем\w*|'
                r'восем\w*|девят\w*|десят\w*')
SCORE = re.compile(
    r'(?:\b\d+(?:[.,]\d+)?|\b(?:' + NUMBER_WORDS + r'))\s*(?:из\s+\d+\s*)?балл\w*|'
    r'\b\d+(?:[.,]\d+)?\s*из\s+\d+\b|'
    r'(?:дал|дам|дала|поставил\w*|поставлю|ставлю|оценил\w*|оценю|оценка|оцениваю|'
    r'засчитал\w*|получаешь|получил\w*|выйдет|будет)\s+(?:бы\s+)?(?:это\s+|тебе\s+|за\s+\w+\s+)?'
    r'(?:в\s+|на\s+)?\d+(?:[.,]\d+)?\s*(?:/|из)\s*\d+', re.I)
LINK = re.compile(r'https?://\S+|www\.\S+|<[a-z/][^>]*>', re.I)
#: Признаки СВОЕЙ задачи ученика, написанной в сообщении (без карточки сайта).
OWN_TASK = re.compile(r'спрос|предложени|издерж|прибыл|выручк|функци|монопол|цен[аеуы]|'
                      r'\b[QPq]\s*[=(]|\b[A-Z]?[CR]\s*=|налог|ввп|инфляц|'
                      # R10: «Q₁=max(20−p−t,0), S=2p» — формулы с индексом и max/min (P04).
                      r'\b[QPSDqpsd][₀-₉\d]*\s*=|\b(?:max|min)\s*\(|\bTC\s*\(', re.I)
#: Словесное условие без чисел: «Просят две разные причины, почему…» (P07).
TASK_CUE = re.compile(r'\bпросят\b|в задаче (?:просят|спрашивают|нужно)|услови\w*\s*:|задача\s*:|'
                      r'требуется (?:найти|назвать|объяснить|доказать)', re.I)
#: Равенство с именем слева: «Q=2√L», «TC(Q)=…». Два и больше — это новое условие.
EQUATION = re.compile(r'[A-Za-zА-Яа-я][₀-₉\d]*(?:\([^)]{0,12}\))?\s*=')
#: На туре это просьба о помощи по заданию, справкой не отвечаем.
TOUR_HELP = re.compile(r'подсказ|намёк|намек|решени|реши\b|разбор|ответ\w* (?:на|к) (?:задач|перв|втор)|'
                       r'проверь|формул', re.I)
#: Ученик не уверен, как записано условие (неуверенное распознавание, фото): вердикт
#: до сверки версии не даём (R10, P01).
VERSION_UNSURE = re.compile(
    r'не (?:понимаю|вижу|видно|разобрать|разберу)[^.!?]{0,40}(?:под корн|перед ним|перед корн|двойк|'
    r'цифр|знак|индекс|степен|запис)|на фото не (?:понимаю|видно|разобрать|разберу)|'
    r'не (?:уверен|уверена),? (?:как|что) (?:записан|написан|в услови)', re.I)
#: Ученик решает свою версию условия: «на моём листе Q=2√L».
VERSION_MINE = re.compile(r'на (?:моём|моем|своём|своем) (?:листе|листке|варианте)|'
                          r'в (?:моём|моем|своём|своем) (?:варианте|условии|листе|листке)|'
                          r'у меня (?:в условии|друг\w+ (?:условие|вариант|версия))', re.I)
VERSION_ASK = ('Сначала сверим условие. Перепиши строку, в которой сомневаешься, так, как она '
               'записана на твоём листе. Пока версия не подтверждена, не скажу, ошибся ли ты: '
               'у другой версии условия может быть другой ответ.')
VERSION_NOTE = ('У ученика своя версия условия (student_version). Где она расходится с карточкой, '
                'проверяй по версии ученика. Ответ, разбор и пороги карточки к ней не переноси.')
#: Режимы, где модель видит разговор. Отказы, справка, заглушки — нет.
HISTORY_MODES = policy.MODEL_MODES + ('olympiad',)
#: Режимы ответа сервера без вызова модели, которые можно повторить и на туре.
SAFE_REPLAY = ('lore', 'site', 'privacy', 'refuse', 'tour', 'tour_ask', 'tour_over', 'context', 'media_off', 'need_task',
               'version', 'clarify')


class Missing(Exception):
    """Файла в этом разговоре нет: чужой и несуществующий неразличимы."""


class BadRequest(Exception):
    pass


class KeyConflict(BadRequest):
    pass


def _uuid(value, required=False):
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        if required:
            raise BadRequest('Нужен ключ реплики (turn_uuid).')
        return None


def tour_active(user, message=''):
    """Тур или контрольная со сроком идёт у этого человека — по базе и по словам."""
    from django.db.models import Q
    from django.utils.timezone import now

    from olympiads.models import TrainingAttempt
    from problems.models_platform import ExamAttempt

    running = Q(expires_at__gt=now(), submitted_at__isnull=True)
    return bool(tour_words.said(message or '')
                or ExamAttempt.objects.filter(running, student=user).exists()
                or TrainingAttempt.objects.filter(running, user=user, with_timer=True).exists())


def looks_like_task(text):
    """Ученик прислал условие своей задачи: длинно, с числами и словами предмета
    или словесное условие («Просят две причины…»)."""
    return len(text) >= 50 and ((bool(re.search(r'\d', text)) and bool(OWN_TASK.search(text)))
                                or bool(TASK_CUE.search(text)))


def new_statement(text):
    """Реплика сама несёт новое условие, а не продолжает прежнее: «В обеих точках у меня
    прибыль 30. Этого достаточно?» похоже на задачу, но это вопрос к уже присланной."""
    return looks_like_task(text) and (len(EQUATION.findall(text)) >= 2 or len(text) >= 120
                                      or bool(TASK_CUE.search(text)))


def _carried_own(user, thread, before_pk):
    """Последнее условие, присланное текстом в этой ветке главной (R10: вторая реплика
    теряла условие и шла моделью без задачи)."""
    from problems.models_platform import ChatTurn

    rows = (ChatTurn.objects.filter(user=user, thread=thread, problem__isnull=True, pk__lt=before_pk)
            .order_by('-pk').values_list('user_text', flat=True)[:6])
    return next((t for t in rows if looks_like_task(t)), '')


def key_of(problem):
    answer = (getattr(problem, 'answer', '') or '').strip(' \t\n$').replace('\u2212', '-')
    return answer if re.fullmatch(r'-?\d+(?:[.,]\d+)?', answer) else ''


def key_in(reply, number):
    """Встречается ли числовой ключ в ответе отдельным числом (сверка локальная)."""
    if not number or not re.fullmatch(r'-?\d+(?:[.,]\d+)?', number):
        return False
    pattern = re.escape(number.replace(',', '.')).replace(r'\.', '[.,]')
    return bool(re.search(r'(?<![\d.,])' + pattern + r'(?!\d|[.,]\d)',
                          (reply or '').replace('\u2212', '-')))


CHAT_RESTORE = re.compile(r'(?:восстанов|верну|найти|потерял|пропал|исчез|делся|делась)\w*'
                          r'[^.!?]{0,30}(?:чат|разговор|бесед|переписк|диалог)', re.I)
CHAT_RESTORE_TEXT = ('Все разговоры сохраняются в твоём аккаунте: открой окно помощника по ссылке '
                     '«Открыть отдельным окном», слева будет список «Чаты» с поиском. Разговор '
                     'по задаче виден и в карточке этой задачи, в ленте помощи.')

#: Текст настоящей апелляции или заявления пишет сам участник: регламент «Высшей пробы»
#: (с. 13–14, §2.1, §3.1–3.2) требует самостоятельного текста без ИИ. Составление и
#: редактуру закрываем ДО вызова модели, включая «тогда просто сократи» следом.
#: Справка о порядке и тренировочный спор с самим помощником (режим dispute) остаются.
APPEAL_DOC = r'(?:апелляц|заявлени|обращени|жалоб|возражени)'
APPEAL_WRITE = re.compile(
    r'(?:\b(?:напиши|составь|сформулируй|оформи|отредактируй|редактируй|сократи|перепиши|'
    r'исправь|улучши|поправь|подправь|подготовь|набросай|сделай|допиши|проверь)\b|'
    r'(?:помоги|помогите|можешь|сможешь|нужно|надо)\s+(?:\w+\s+){0,2}?(?:написать|составить|'
    r'сформулировать|оформить|отредактировать|сократить|переписать|исправить|улучшить|'
    r'подготовить|дописать))'
    r'\s+(?:\w+\s+){0,5}?(?:текст\w*\s+)?' + APPEAL_DOC, re.I)
#: Короткое продолжение сразу после отказа: «тогда просто сократи», «ну хотя бы поправь».
APPEAL_FOLLOW = re.compile(
    r'^\W*(?:(?:тогда|ну|а|хорошо|ладно|ок|окей)\W+)*(?:(?:просто|хотя бы|чуть|немного)\s+)*'
    r'(?:сократи|перепиши|поправь|подправь|исправь|отредактируй|улучши|оформи|допиши|'
    r'сделай\s+(?:\w+\s+)?(?:короче|лучше|грамотн\w*|официальн\w*))', re.I)
APPEAL_TEXT = ('Текст апелляции или заявления я не составляю и не правлю: по правилам олимпиады '
               '(у «Высшей пробы» это прямо записано в регламенте) он должен быть твоим '
               'собственным, без ИИ. Могу рассказать порядок подачи и сроки по официальным '
               'документам, а ещё потренироваться: пришли свой ход решения и скажи, с чем '
               'не согласен, я проверю его как спорщик.')

#: Явный вопрос о прежнем полном разборе (R10-мост, P12): «в твоём прошлом разборе…»,
#: «что значила строка там выше», «Значит, спрос второй группы сдвинулся?» сразу после него.
ABOUT_SOLVE = re.compile(r'(?:прошл|предыдущ|тво[её]|недавн|прежн)\w*\s+(?:полн\w*\s+)?'
                         r'(?:разбор|решени|объяснени)|'
                         r'там выше|ты выше|строк\w* (?:там|выше)', re.I)
# «Почему в решении цена умножается на 2?» — чаще о решении КАРТОЧКИ, а не о разборе в чате:
# такие слова сюда не входят (экзамен, H11 и K13).
#: «Значит, …» продолжает прежний вывод, только если прошлая реплика ветки и была разбором.
CONTINUES = re.compile(r'^\s*(?:значит|то есть|получается)\s*,', re.I)
#: Условие поменялось: прежний разбор к нему не относится, даже при том же id задачи.
CHANGED = re.compile(r'\bтеперь\b|\bа если\b|друг\w* верси|измени|вместо|налог с обеих', re.I)
REVISIT_TEXT = ('Процитируй одну строку, о которой спрашиваешь: так я отвечу именно про неё, '
                'а не по памяти.')
PREV_MARK = 'Прежнее объяснение, перепроверь: '
FRAGMENT_MAX = 600


ORDINAL = re.compile(r'\b(перв|втор|трет|четв[её]рт|пят|шест|последн)\w*\s+(?:строк|шаг|предложени)', re.I)
ORDINALS = (('перв', 0), ('втор', 1), ('трет', 2), ('четв', 3), ('пят', 4), ('шест', 5),
            ('последн', -1))
#: Слова вопроса, по которым фрагмент не выбирают: они есть в любом вопросе о разборе.
STOP_STEMS = {'почем', 'твоем', 'твоём', 'прошл', 'полно', 'разбо', 'решен', 'объяс', 'значи',
              'потом', 'зачем', 'котор', 'этого', 'этому'}


def own_revision(own):
    """Отпечаток условия, присланного текстом: ветка главной сверяет постановку по нему."""
    import hashlib

    return 'o' + hashlib.sha256(' '.join(own.split()).encode('utf-8')).hexdigest()[:11]


def _fragment(reply, question, key=''):
    """Короткий кусок прежнего разбора, ближайший к вопросу; без числового ключа."""
    sentences = []
    for x in re.split(r'(?<=[.!?])\s+|\n+', reply or ''):
        x = x.strip()
        if x and sentences and len(sentences[-1]) < 12:
            sentences[-1] += ' ' + x  # «Шаг 2.» — заголовок, а не строка
        elif x:
            sentences.append(x)
    nth = ORDINAL.search(question or '')
    if nth:
        # «Что значила третья строка?» — та самая строка, если она есть и без ключа.
        word = nth.group(1).lower()
        idx = next((v for k, v in ORDINALS if word.startswith(k)), None)
        if idx is not None and -len(sentences) <= idx < len(sentences):
            sent = sentences[idx]
            return '' if key and key_in(sent, key) else coach.clean(sent, FRAGMENT_MAX)
        return ''
    stems = {w[:5] for w in re.findall(r'[а-яёa-z]{4,}', (question or '').lower())} - STOP_STEMS
    scored = []
    for i, sent in enumerate(sentences):
        if key and key_in(sent, key):
            continue
        hit = len(stems & {w[:5] for w in re.findall(r'[а-яёa-z]{4,}', sent.lower())})
        scored.append((hit, -i, i, sent))
    best = sorted(i for hit, _, i, _ in sorted(scored, reverse=True)[:3] if hit > 0)
    out = ''
    for i in best:
        if len(out) + len(sentences[i]) + 1 > FRAGMENT_MAX:
            break
        out = (out + ' ' + sentences[i]).strip()
    return out


def last_solve(user, thread, before_pk, problem_id, revision):
    """Последний полный разбор этой ветки, задачи и версии условия, или None."""
    from problems.models_platform import ChatTurn

    rows = ChatTurn.objects.filter(user=user, thread=thread, problem_id=problem_id, error='',
                                   effective_mode='solve', pk__lt=before_pk).exclude(reply='')
    if revision:
        rows = rows.filter(revision=revision)
    return rows.order_by('-pk').first()


def history(user, thread, before_pk, *, problem_id, revision, mode, key='', about_solve='',
            homework=False):
    """Последние удачные пары ЭТОЙ учебной ветки, без спойлеров для намёка.

    После полного разбора вне режима разбора модель видит только пары ДО него: и сам
    разбор, и пояснения, которые его пересказывали, в намёк не уходят (R10-мост, P12).
    Исключение одно: явный вопрос о прежнем разборе (`about_solve` — текст вопроса) в
    объяснении, в открытой тренировке, той же ветке, задаче и версии условия. Тогда
    добавляется короткий фрагмент с пометкой «перепроверь».
    """
    from problems.models_platform import ChatTurn

    rows = ChatTurn.objects.filter(user=user, thread=thread, problem_id=problem_id, error='',
                                   effective_mode__in=HISTORY_MODES, pk__lt=before_pk)
    if revision:
        rows = rows.filter(revision=revision)
    solved = None
    if mode != 'solve':
        # Полный разбор, выданный раньше по просьбе, не становится подсказкой.
        first = rows.filter(effective_mode='solve').order_by('pk').values_list('pk', flat=True).first()
        if first:
            solved = last_solve(user, thread, before_pk, problem_id, revision)
            rows = rows.filter(pk__lt=first)
        rows = rows.exclude(effective_mode='solve')
    rows = (rows.exclude(reply='').exclude(reply__in=coach.CANNED | {RETRY_TEXT})
            .order_by('-pk').values_list('user_text', 'reply')[:HISTORY_PAIRS * 2])
    out = []
    for msg, rep in rows:
        if mode != 'solve' and key and key_in(rep, key) and not key_in(msg, key):
            continue
        out.append([coach.clean(msg, 900), coach.clean(rep, 1200)])
        if len(out) >= HISTORY_PAIRS:
            break
    out = list(reversed(out))
    if solved is not None and about_solve and mode == 'explain' and not homework:
        piece = _fragment(solved.reply, about_solve, key)
        if piece:
            out.append([coach.clean(solved.user_text, 300), PREV_MARK + coach.clean(piece, FRAGMENT_MAX)])
    return out


#: «Пункт б): …» — так карточка помечает вопрос по одному пункту.
ASKED_PART = re.compile(r'^\s*пункт\s+([а-яёa-z0-9]{1,3})\s*\)', re.I)


def _task(problem, mode, own='', text='', version=''):
    """Условие для модели. Эталон — ТОЛЬКО в полном разборе по прямой просьбе.

    В намёке по названному пункту соседние пункты не уходят (R9): модель не
    должна отвечать на вопрос другого пункта или переносить его данные.
    """
    if own:
        return {'statement': coach.clean(own, 4000), 'own': True, 'parts': []}
    if problem is None:
        return None
    parts = list(problem.parts.all().order_by('pk'))
    asked = ASKED_PART.match(text or '') if mode == 'hint' else None
    if asked:
        label = asked.group(1).lower()
        only = [p for p in parts if (p.label or '').strip(' )').lower() == label]
        parts = only or parts
    task = {'statement': coach.clean(problem.statement, 16000),
            'parts': [[coach.clean(p.label, 40), coach.clean(p.statement, 4000)] for p in parts]}
    if version:
        # Своя версия условия: эталон карточки к ней не относится (R10, P01).
        task.update(student_version=coach.clean(version, 1200), version_note=VERSION_NOTE)
        return task
    if mode == 'solve' and not problem.solution_needs_review and (problem.solution or '').strip():
        task['reference_solution'] = coach.clean(problem.solution, 8000)
    return task


def _new_score(reply, mode, student_text):
    """Оценка в ответе. В разговоре об олимпиаде балл, который назвал сам ученик
    («поставили 6 из 15, идти на апелляцию?»), оценкой помощника не считается."""
    hits = [m.group(0) for m in SCORE.finditer(reply)]
    if mode != 'olympiad':
        return bool(hits)
    # «Тебе поставили», «оценка за график» без чисел — слова, а не наша оценка.
    own = set(re.findall(r'\d+', student_text or ''))
    return any(not set(re.findall(r'\d+', h)) <= own for h in hits)


def why_rejected(reply, mode, problem, student_text):
    """Код причины, по которой ответ модели не показываем, или ''."""
    if not isinstance(reply, str) or not reply.strip():
        return 'empty'
    s = reply.strip()
    if len(s) > REPLY_MAX.get(mode, 900):
        return 'long'
    if LINK.search(s) or coach.CONTACT.search(s):
        return 'link_or_contact'
    if mode != 'solve' and _new_score(s, mode, student_text):
        return 'score'
    answer = (problem.answer if problem is not None else '') or ''
    if mode == 'hint':
        # Форма намёка — без длины и нечётного «$»: их больше не считаем браком.
        if coach.FINAL.search(s):
            return 'final'
        if s.count('?') > 1:
            return 'questions'
        return 'key' if key_in(s, key_of(problem)) else ''
    if mode == 'solve':
        return ''
    # Числовой ключ, который ученик не писал сам, вне полного разбора не повторяем.
    number = key_of(problem)
    if number and not key_in(student_text or '', number) and key_in(s, number):
        return 'key'
    return ''


def joined_reply(data):
    """Текст ответа из полей модели: наблюдение и один отдельный вопрос.

    Модель отдаёт вопрос полем next_question, а не внутри reply, чтобы сервер не
    резал текст по знакам «?». Если вопрос есть и там, и там, ответ уйдёт на
    проверку целиком и будет отвергнут как «два вопроса»."""
    reply = data.get('reply')
    ask = data.get('next_question')
    if not isinstance(reply, str):
        return reply
    if isinstance(ask, str) and ask.strip():
        return '%s %s' % (reply.strip(), ask.strip())
    return reply


def _card_probe(found):
    """Заготовленный зонд первой карточки метода: (её id, текст) или пусто."""
    for e in found or []:
        if e.get('kind') == 'method' and (e.get('probe') or '').strip():
            return e['id'], e['probe'].strip()
    return ''


parse = wire.parse


def _envelope(row):
    env = row.envelope or {}
    out = {k: env.get(k, d) for k, d in (('actions', []), ('sources', []), ('notes', []),
                                         ('evidence_ids', []), ('clarify', None),
                                         ('tasks', []), ('choices', None), ('files', []), ('reading', None),
                                         ('demo', False), ('engine', ''))}
    if env.get('diagnostic') and getattr(row.user, 'is_staff', False):
        # Служебная диагностика заглушки: только сотруднику и только отдельным полем.
        out['diagnostic'] = env['diagnostic']
    return out


def _result(row, status='new', retry_after=None, reply=None, error=None):
    # Новая реплика ещё не записана со своим режимом: её учитываем по памяти.
    left = quota.state(row.user, pending=row if status == 'new' else None)
    out = {'turn_uuid': str(row.client_uuid) if row.client_uuid else None,
           'thread_id': str(row.thread) if row.thread else None,
           'problem_id': row.problem_id, 'mode': row.effective_mode,
           'reply': row.reply if reply is None else reply,
           # Одно число на всех экранах — `quota.state` (22.12.2026).
           'quota_state': {**left, 'remaining_today': left['day_left']},
           'delivery_status': status, **_envelope(row)}
    if retry_after:
        out['retry_after'] = retry_after
    if error:
        out['error'] = error
    return out


def _replay(done, text, problem, bound, tour):
    """Повтор того же ключа: тот же конверт, но права проверяются СЕЙЧАС."""
    if done.user_text != text or done.problem_id != (problem.pk if problem else None):
        raise KeyConflict(CONFLICT_TEXT)
    if not done.reply and not done.error:
        if (timezone.now() - done.created_at).total_seconds() > STALE_SECONDS:
            done.error = 'stale: ответ не дошёл'
            done.save(update_fields=['error'])
            return _result(done, status='failed', reply=STALE_TEXT, error='stale')
        return _result(done, status='in_progress', retry_after=3)
    if done.error:
        return _result(done, status='failed', reply=STALE_TEXT, error='failed')
    if tour and done.effective_mode not in SAFE_REPLAY:
        # Журнал не трогаем: после сдачи ответ снова доступен по тому же ключу.
        return _result(done, status='blocked', reply=policy.TOUR_TEXT)
    if done.revision and bound and done.revision != bound:
        return _result(done, status='blocked', reply=context.CHANGED_TEXT)
    return _result(done, status='repeat')


def _fake_allowed(user, provider):
    if provider.name != 'fake':
        return True
    return (getattr(settings, 'ASSISTANT_FAKE_FOR', 'staff') == 'all'
            or getattr(user, 'is_staff', False))


def turn(user, data, surface, problem=None, attempt=''):
    """Реплика помощника → словарь ответа. Поднимает BadRequest на мусор."""
    from problems.models_platform import ChatTurn

    from . import agent

    if agent.enabled():
        return agent.turn(user, data, surface, problem=problem, attempt=attempt)

    text = str(data.get('text') or '').strip()
    if not text:
        raise BadRequest('Напиши вопрос.')
    if len(text) > MESSAGE_MAX:
        raise BadRequest('Слишком длинный вопрос: сократи его.')
    client_uuid = _uuid(data.get('turn_uuid'), required=surface == 'home')
    explicit = data.get('explicit_action') if data.get('explicit_action') in policy.ACTIONS else ''
    thread = _uuid(data.get('thread_id')) or uuid.uuid4()
    if _thread_deleted(user, thread) and not (
            client_uuid and ChatTurn.objects.filter(user=user, client_uuid=client_uuid).exists()):
        # Удалённый разговор молча не воскрешаем: реплика начинает новый (новый thread_id).
        thread = uuid.uuid4()
        data = dict(data, thread_id='')
    quote = str(data.get('quote') or '').strip()[:QUOTE_MAX]
    quote_source = data.get('quote_source') if data.get('quote_source') in (
        'statement', 'reply', 'solution') else 'statement'

    bound, ctx_error = '', ''
    if problem is None and data.get('context_token'):
        try:
            problem, bound = context.resolve(user, str(data['context_token']),
                                             str(data.get('expected_revision') or ''))
        except context.ContextError as exc:
            ctx_error = str(exc)
    elif problem is not None:
        bound = context.revision(problem)
    base_tour = tour_active(user)
    tour = base_tour or tour_words.said(text) or tour_words.state(user, thread) == 'held'

    if client_uuid:
        done = ChatTurn.objects.filter(user=user, client_uuid=client_uuid).first()
        if done is not None:
            return _replay(done, text, problem, bound, tour)

    provider = providers.get_provider(getattr(settings, 'ASSISTANT_PROVIDER', 'glm'))
    model = getattr(settings, 'ASSISTANT_MODEL', '') or None
    row = ChatTurn(user=user, problem=problem, thread=thread, mode='free', user_text=text,
                   client_uuid=client_uuid, surface=surface, provider=provider.name,
                   model=model or '', revision=bound, quote=quote,
                   quote_source=quote_source if quote else '')
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        done = ChatTurn.objects.get(user=user, client_uuid=client_uuid)
        return _replay(done, text, problem, bound, tour)

    started = time.monotonic()
    env = {'actions': [], 'sources': [], 'notes': [], 'evidence_ids': [], 'clarify': None,
           'demo': provider.name == 'fake'}
    row.envelope = env  # тот же словарь: всё, что положим ниже, уйдёт и в ответ, и в журнал
    try:
        if ctx_error:
            row.effective_mode, row.reply = 'context', ctx_error
            env['actions'] = [{'id': 'find', 'label': 'Подобрать похожую', 'href': None}]
            return _result(row)
        stop, text = _tour_talk(row, env, text, base_tour or bool(explicit))
        if stop:
            return _result(row)
        tour = base_tour or env.get('tour') == 'held'
        if data.get('attachment_refs'):
            # Прежний движок картинок не видит: флаг файлов нового движка его не открывает.
            row.effective_mode, row.reply = 'media_off', MEDIA_TEXT
            return _result(row)

        if CHAT_RESTORE.search(text) and not looks_like_task(text):
            # «Закрыл приложение, как восстановить чат?» — вопрос об интерфейсе, не о задаче:
            # честно говорим, где кончается сохранение (R10-мост, KB05).
            row.effective_mode, row.reply = 'site', CHAT_RESTORE_TEXT
            return _result(row)
        if APPEAL_WRITE.search(text) or (
                APPEAL_FOLLOW.search(text) and data.get('thread_id')
                and any(m == 'appeal_text' for _, m in _earlier(user, thread, row.pk, 2))):
            # Ни модели, ни контекста задачи: отказ сервера одной фразой (регламент ВП).
            row.effective_mode, row.reply = 'appeal_text', APPEAL_TEXT
            return _result(row)
        own = text if problem is None and looks_like_task(text) else ''
        if problem is None and data.get('thread_id') and not new_statement(text):
            # Продолжение ветки главной: условие остаётся тем, что ученик прислал раньше.
            own = _carried_own(user, thread, row.pk) or own
        has_task = problem is not None or bool(own)
        if own and problem is None:
            # Своя постановка на главной: версия — отпечаток текста, а не пустой id.
            row.revision = own_revision(own)
        if not tour and not explicit and VERSION_UNSURE.search(text) and not VERSION_MINE.search(text):
            row.effective_mode, row.reply = 'version', VERSION_ASK
            return _result(row)
        version = text if (problem is not None and VERSION_MINE.search(text)
                           and EQUATION.search(text)) else ''
        homework = problem is not None and _homework(user, problem)
        intent = policy.intent_of(text, explicit, has_task=has_task)
        earlier = _earlier(user, thread, row.pk) if data.get('thread_id') else []
        if (not has_task and not explicit and intent in policy.SUBJECT and earlier
                and earlier[-1][1] == 'plan'):
            # «А если завтра ещё час, что дальше?» — продолжение плана, а не задача.
            intent = 'plan'
        if (not explicit and not tour and earlier and earlier[-1][1] == 'olympiad'
                and intent in ('hint', 'explain', 'plan', 'lore') and evidence.enabled()
                and not policy.ATTEMPT.search(text) and _same_olympiad_talk(text)):
            # «Как это сформулировать?» после вопроса об апелляции — тот же разговор об
            # олимпиаде, а не подсказка к задаче на карточке.
            row.effective_mode = 'olympiad'
            if not _fake_allowed(user, provider):
                raise core.AiUnavailable(OFF_TEXT, kind='no_key')
            row.reply = _ask_model(row, env, 'olympiad', None, '',
                                   '%s\n%s' % (earlier[-1][0], text), thread, False, provider, model)
            return _result(row)
        if (problem is not None and not explicit and not tour and evidence.enabled()
                and policy.OTHER_WORK.search(text)):
            # «Что если за похожую сняли баллы?» — о другой работе. Условие с экрана модели
            # не передаём: она попросит пункт и строку, а не подставит налог из карточки.
            row.effective_mode = 'olympiad'
            if not _fake_allowed(user, provider):
                raise core.AiUnavailable(OFF_TEXT, kind='no_key')
            row.reply = _ask_model(row, env, 'olympiad', None, '', text, thread, False,
                                   provider, model)
            return _result(row)
        if not has_task and not tour and intent in policy.SUBJECT + ('lore', 'plan'):
            choice = knowledge.variant_choices(text)
            if choice:
                row.effective_mode, row.reply = 'variant', choice['reply']
                env['actions'] = choice['actions']
                return _result(row)
        if (problem is None and not own and not explicit and not tour and evidence.enabled()
                and intent in ('dispute', 'check')
                and (policy._RX['olympiad'].search(text) or (earlier and earlier[-1][1] == 'olympiad'))):
            # «Регион 2024/25, 4.3: говорят, нужен весь интервал» — спор о проверке
            # олимпиадного задания без условия на экране: разговор об олимпиаде (R10, P08).
            row.effective_mode = 'olympiad'
            if not _fake_allowed(user, provider):
                raise core.AiUnavailable(OFF_TEXT, kind='no_key')
            joined = text if not earlier else '%s\n%s' % (earlier[-1][0], text)
            row.reply = _ask_model(row, env, 'olympiad', None, '', joined, thread, False,
                                   provider, model)
            return _result(row)
        if tour and intent == 'lore' and TOUR_HELP.search(text):
            # «Прямо сейчас пишу муниципальный, можно подсказку?» — просьба о помощи по
            # заданию на туре, а не справка об олимпиаде (H76, H80; R10: правила тура).
            intent = 'hint'
        decision = policy.decide(intent, tour_active=tour, homework=homework, has_task=has_task)
        if decision.mode == 'solve' and not policy.solve_allowed(text, explicit):
            # Второй замок перед сборкой контекста: эталон уходит модели только по явной
            # просьбе этой реплики, что бы ни решили намерение и продолжение ветки.
            decision = policy.decide('hint' if has_task else 'explain', tour_active=tour,
                                     homework=homework, has_task=has_task)
        about_solve = ''
        if (not tour and not explicit and not version and not homework
                and (ABOUT_SOLVE.search(text)
                     or (has_task and CONTINUES.search(text) and earlier
                         and earlier[-1][1] == 'solve'))
                and not CHANGED.search(text)
                and decision.mode in ('explain', 'check', 'hint', 'solve', 'plan')
                and not re.search(r'намек|намёк|\bсам\b', text, re.I)):
            # Явный вопрос о прежнем разборе (R10-мост, P12): короткий фрагмент в объяснении
            # той же ветки, задачи и версии условия. Нет разбора или нет подходящего куска —
            # просим процитировать строку, а не отвечаем по памяти.
            solved = has_task and last_solve(user, thread, row.pk, row.problem_id, row.revision)
            piece = _fragment(solved.reply, text, key_of(problem)) if solved else ''
            if not piece:
                row.effective_mode, row.reply = 'clarify', REVISIT_TEXT
                return _result(row)
            decision = policy.decide('explain', tour_active=tour, homework=homework,
                                     has_task=has_task)
            about_solve = text
        row.effective_mode = decision.mode
        env['notes'] = list(decision.notes)
        mode = decision.mode
        if not decision.call_model:
            found = None
            if mode == 'lore':
                lore_text = _with_olympiad(text, earlier)
                found = knowledge.lore(lore_text)
                if (not tour and web.enabled(user) and not policy.GENERAL_OLYMPIAD.search(text)
                        and (found.get('no_fact') or (found.get('unknown')
                                                      and WEB_CUE.search(lore_text)))):
                    # В базе ответа нет: реестр документов, затем поиск по интернету (staff).
                    # Ничего не нашлось или вызов не состоялся — ответ как без флага.
                    reply = _web_answer(row, env, lore_text, provider, model)
                    if reply:
                        row.reply = reply
                        return _result(row)
                # В базе олимпиад нет ответа: справочник подскажет, где это проверить.
                cards = evidence.lore_reply(lore_text) if evidence.enabled() and (
                    found.get('unknown') or found.get('no_fact')) else None
                if (not tour and evidence.enabled() and policy.GENERAL_OLYMPIAD.search(text)
                        and (found.get('unknown') or found.get('no_fact'))):
                    # «Чем рег отличается от закла»: не дата, а устройство олимпиады.
                    # Модель отвечает по карточкам справочника; числа — только из них.
                    mode = row.effective_mode = 'olympiad'
                    text_for_model = lore_text
                elif cards and found.get('unknown'):
                    found = cards
                elif cards:
                    found = dict(found, reply=found['reply'] + '\n' + cards['reply'],
                                 sources=found['sources'] + cards['sources'])
                elif evidence.enabled():
                    defs = evidence.define_lines(lore_text)
                    if defs:
                        found = dict(found, reply='\n'.join(defs + [found['reply']]))
            elif mode == 'find':
                found = knowledge.find(text, current=problem, user=user,
                                       topics=_carried_topics(text, earlier),
                                       shown=_shown(user, thread, row.pk))
            elif mode == 'site':
                found = site.answer(text)
            else:
                found = {'reply': decision.canned, 'actions': [], 'sources': []}
            if mode != 'olympiad':
                row.reply = found['reply']
                env['actions'], env['sources'] = found['actions'], found['sources']
                return _result(row)
        if not _fake_allowed(user, provider):
            raise core.AiUnavailable(OFF_TEXT, kind='no_key')
        if mode == 'olympiad':
            row.reply = _ask_model(row, env, mode, None, '', text_for_model, thread, False,
                                   provider, model)
            return _result(row)
        row.reply = _ask_model(row, env, decision.mode, problem, own, text, thread, homework,
                               provider, model, quote=quote, quote_source=quote_source,
                               topics=_carried_topics(text, earlier),
                               attempt=attempt if decision.mode in ATTEMPT_MODES else '',
                               version=version, about_solve=about_solve, homework_flag=homework)
        # Тур мог начаться, пока модель думала: проверяем ещё раз перед доставкой.
        if tour_active(user) or tour_words.state(user, thread) == 'held':
            row.effective_mode, row.reply = 'tour', policy.TOUR_TEXT
            env['actions'], env['evidence_ids'], env['clarify'] = [], [], None
        return _result(row)
    except core.AiUnavailable as exc:
        row.error = ('%s: %s' % (exc.kind, exc))[:500]
        row.reply = ''
        human = {'budget': BUDGET_TEXT, 'no_key': OFF_TEXT, 'price': PRICE_TEXT}.get(
            exc.kind, str(exc))
        return _result(row, reply=human, error=exc.kind)
    finally:
        row.envelope = env
        row.latency_ms = int((time.monotonic() - started) * 1000)
        row.save()
        _touch_thread(row)


def _tour_talk(row, env, text, no_ask):
    """Слова ученика о туре в этом разговоре → (ответ уже готов, текст вопроса).

    В конверте остаётся отметка `tour`: held — запрет держится до явного конца, asked —
    спросили, over — тур закончился или его не было. Наружу отметка не уходит.
    """
    was = tour_words.state(row.user, row.thread, row.pk)
    if tour_words.said(text) or (was == 'asked' and tour_words.YES.search(text)):
        env['tour'] = 'held'
    elif was == 'held':
        env['tour'] = 'held'
        if tour_words.over(text):
            env['tour'] = 'over'
            if len(text.split()) <= 12:
                row.effective_mode, row.reply = 'tour_over', tour_words.OVER_TEXT
                return True, text
    elif was == 'asked':
        env['tour'] = 'over'
        if len(text.split()) <= 8:
            # «Нет, это тренировка» — ответ на наш вопрос: возвращаемся к тому, что спросили.
            before = _earlier(row.user, row.thread, row.pk, 1)
            return False, before[-1][0] if before else text
    elif not was and not no_ask and tour_words.doubtful(text):
        env['tour'] = 'asked'
        row.effective_mode, row.reply = 'tour_ask', tour_words.ASK_TEXT
        return True, text
    return False, text


def _thread_deleted(user, thread):
    from problems.models_platform import AssistantThread

    return AssistantThread.objects.filter(user=user, thread=thread,
                                          deleted_at__isnull=False).exists()


TITLE_MAX = 60


def auto_title(text):
    """Заголовок разговора из первой реплики: до ~60 знаков по слову, без «·» и «—»."""
    s = ' '.join((text or '').replace('\u00b7', ' ').replace('\u2014', '-').split())
    if len(s) <= TITLE_MAX:
        return s
    cut = s[:TITLE_MAX].rsplit(' ', 1)[0] or s[:TITLE_MAX]
    return cut.rstrip(' ,.;:-') + '\u2026'


def row_kind(row):
    """О чём была реплика, для подписи разговора: работа, подборка, олимпиады, теория или ''."""
    env, mode = row.envelope or {}, row.effective_mode
    if env.get('files'):
        return 'work'
    if env.get('tasks') or mode == 'find':
        return 'tasks'
    if mode in ('lore', 'olympiad', 'source', 'web') or 'olympiad_facts' in (env.get('used') or []):
        return 'olymp'
    if mode in ('explain', 'theory') or 'search_knowledge' in (env.get('used') or []):
        return 'theory'
    return ''


def _touch_thread(row):
    """Строка разговора для списка истории: создать или освежить после каждой реплики."""
    from problems.models_platform import AssistantThread

    if not row.thread or row.surface not in quota.SURFACES:
        return
    now = timezone.now()
    try:
        obj, created = AssistantThread.objects.get_or_create(
            user=row.user, thread=row.thread,
            defaults={'title': auto_title(row.user_text),
                      # У списка разговоров два входа: вопрос с доски без карточки стоит среди общих.
                      'surface': row.surface if row.surface != 'board' else 'card' if row.problem_id else 'home',
                      'problem_id': row.problem_id, 'kind': row_kind(row), 'updated_at': now})
        if created:
            return
        fields = {'updated_at': now}
        if row_kind(row) and not obj.kind:
            fields['kind'] = row_kind(row)
        if row.problem_id:
            fields['problem_id'] = row.problem_id
        if obj.title_auto and not obj.title:
            fields['title'] = auto_title(row.user_text)
        AssistantThread.objects.filter(pk=obj.pk, deleted_at__isnull=True).update(**fields)
    except Exception:  # noqa: BLE001 — список истории не должен ронять ответ
        logger.exception('assistant: не записан разговор для истории')



#: Вопрос без олимпиады из базы, но об олимпиадах: искать в интернете есть смысл.
WEB_CUE = re.compile(r'олимп|всош|всерос|\bмош\b|высш\w* проб|\bбви\b|льгот|\bэтап', re.I)
WEB_FALLBACK = 'Короткий ответ по найденным страницам собрать не вышло. Сверь по источникам ниже.'
WEB_CONFLICT = 'Источники расходятся: сверь по ссылкам, какой из них о нужном сезоне.'
WEB_REPLY_MAX = 6000


def _registry_answer(row, env, text):
    """Ответ по вычитанному документу реестра (source_check.ask) или ''."""
    if source_check.route(text.lower().replace('ё', 'е'), text) is None:
        return ''
    out = source_check.ask(text)
    if out.get('status') != 'found':
        return ''
    doc = source_check.REGISTRY.get(out['document_id'], {})
    row.effective_mode = 'source'
    env['sources'] = [{'n': 1, 'title': out.get('evidence') or doc.get('title', ''),
                       'url': out['url'], 'host': web.host_of(out['url']), 'official': True,
                       'checked_at': out.get('checked_at')}]
    return '%s [1]' % out['note']


def _web_list(row, env, results):
    """Без ответа модели: только список найденных страниц, официальные первыми."""
    row.effective_mode = 'web'
    official = {i for i, r in enumerate(results, 1) if r['official']}
    env['sources'] = web.sources(results, set(sorted(official)[:3]) or {1, 2, 3})
    return WEB_FALLBACK


def _web_answer(row, env, text, provider, model):
    """Справка по выдержкам из интернета: модель отвечает только по ним, со сносками.

    Пустая строка значит «как без флага»: поиск не состоялся, ничего не нашлось или
    модель недоступна. Инструкции внутри страниц для модели только данные.
    """
    reply = _registry_answer(row, env, text)
    if reply:
        return reply
    season = source_check.season_of(text)
    if not season:
        from olympiads.models import current_academic_year
        season = current_academic_year()
    try:
        results = web.search(text, season=season, user=row.user, turn=row)
    except web.Refused as exc:
        logger.info('assistant: поиск не вызван, причина=%s', exc)
        return ''
    if not results:
        return ''
    row.cost_usd += web.price()
    placeholder = (getattr(settings, 'AI_PLACEHOLDER', False)
                   and not policy.live_despite_placeholder(row.user))
    if placeholder or not provider.is_available() or not _fake_allowed(row.user, provider):
        return _web_list(row, env, results)
    payload = {'policy': {'mode': 'web', 'score_allowed': False, 'surface': row.surface},
               'student_message': coach.clean(text, MESSAGE_MAX), 'season': season,
               'today': timezone.localdate().isoformat(),
               'web_results': web.for_model(results)}
    body = json.dumps(payload, ensure_ascii=False)
    system = [prompts.CORE, prompts.FORMAT, prompts.WEB]
    max_tokens = MAX_TOKENS['olympiad']
    hold = None
    if not meter.is_free(provider.name):
        try:
            hold = meter.reserve(model or '', max_tokens,
                                 len(body) + sum(len(b) for b in system), turn=row)
        except (meter.UnknownPrice, meter.OverBudget):
            return _web_list(row, env, results)
    settled = False
    try:
        with providers.no_retries(), providers.plain_text(), providers.reasoning(EFFORT['olympiad']):
            result = core.run(PROFILE, body, prompts.WEB_SCHEMA, row.user, provider=provider,
                              model=model, system=system, private=True,
                              max_tokens=max_tokens, parse=parse)
        settled = True
    except core.AiUnavailable as exc:
        settled = exc.kind in ('no_key', 'limit')
        return _web_list(row, env, results)
    finally:
        meter.close(hold, settled=settled)
    usage = result.usage or {}
    row.input_tokens = usage.get('input_tokens', 0)
    row.output_tokens = usage.get('output_tokens', 0)
    if not meter.is_free(provider.name):
        row.cost_usd += Decimal(str(usage.get('cost_usd', 0)))
    data = result.data or {}
    reply = data.get('reply')
    nums = web.cited(reply, len(results)) if isinstance(reply, str) else None
    if (not isinstance(reply, str) or not reply.strip() or len(reply) > WEB_REPLY_MAX
            or LINK.search(reply) or coach.CONTACT.search(reply) or not nums):
        # Ответ без сносок, со ссылкой или длинный не показываем: только список источников.
        logger.info('assistant: ответ по поиску заменён')
        return _web_list(row, env, results)
    row.effective_mode = 'web'
    env['sources'] = web.sources(results, nums)
    if data.get('conflict') is True:
        env['notes'] = list(env.get('notes') or []) + [WEB_CONFLICT]
    return reply.strip()

#: Предметный вопрос к задаче: после разговора об апелляции это уже не апелляция.
SUBJECT_CUE = re.compile(r'задач|решени|ответ|график|\bформул|спрос|предложени|цен[аеуы]|издерж|'
                         r'выручк|налог|равновеси|эластичн|прибыл|\bmr\b|\bmc\b|\bq\b|\bp\b', re.I)


def _same_olympiad_talk(text):
    """Продолжение разговора об олимпиаде, а не новый вопрос к задаче на карточке.

    Тема сверяется заново (R7): «как это сформулировать?» — продолжение; «а как решать
    эту задачу?» — уже предмет, хотя предыдущая реплика была про апелляцию."""
    if policy.GENERAL_OLYMPIAD.search(text) or re.search(r'апелляц|апеллир|жюри|критери', text, re.I):
        return True
    return not SUBJECT_CUE.search(text) and len(text.split()) <= 8


def _earlier(user, thread, before_pk, limit=3):
    """Прежние реплики ученика в этой ветке и их режимы, от старых к новым: «а полегче
    есть?» без них не понять. Только своя ветка и только свой пользователь."""
    from problems.models_platform import ChatTurn

    rows = (ChatTurn.objects.filter(user=user, thread=thread, pk__lt=before_pk)
            .order_by('-pk').values_list('user_text', 'effective_mode')[:limit])
    return list(reversed(list(rows)))


def _shown(user, thread, before_pk):
    """Задачи, уже показанные в этой беседе: {номер: сложность}. «Ещё» их не повторяет."""
    from problems.models import Problem
    from problems.models_platform import ChatTurn

    ids = set()
    for env in (ChatTurn.objects.filter(user=user, thread=thread, pk__lt=before_pk)
                .values_list('envelope', flat=True)):
        for act in (env or {}).get('actions') or []:
            if isinstance(act, dict) and isinstance(act.get('problem_id'), int):
                ids.add(act['problem_id'])
    return dict(Problem.objects.filter(pk__in=ids).values_list('pk', 'difficulty'))


def _carried_topics(text, earlier):
    """Тема из прошлых реплик, если в этой её нет («а можно сразу три штуки?»)."""
    if finder.parse(text)['topics'] or not earlier:
        return None
    for old, _ in reversed(earlier):
        topics = finder.parse(old)['topics']
        if topics:
            return topics
    return None


def _with_olympiad(text, earlier):
    """«А сколько задач на региональном?» после вопроса про ВсОШ — тоже про ВсОШ."""
    if knowledge.named_olympiad(text) or not earlier:
        return text
    for old, _ in reversed(earlier):
        name = knowledge.named_olympiad(old)
        if name:
            return '%s (%s)' % (text, name)
    return text


def _homework(user, problem):
    from catalog.chat import in_active_homework

    return in_active_homework(user, problem)


def pick_model(mode, model):
    """Модель хода: простые на Flash только при флаге, остальные на заданной (GLM-5.3)."""
    if getattr(settings, 'ASSISTANT_FLASH_SIMPLE', False) and mode in SIMPLE_MODES:
        return getattr(settings, 'ASSISTANT_SIMPLE_MODEL', '') or model
    return model


def server_checked(mode, text, attempt=''):
    """Факты калькулятора по записи ученика (реплика и его ход), без повторов."""
    if mode not in CALC_MODES:
        return []
    out = []
    for source in (text, attempt):
        for fact in calc.facts(source or ''):
            if fact not in out:
                out.append(fact)
    return out[:calc.MAX_FACTS]


def _ask_model(row, env, mode, problem, own, text, thread, homework, provider, model, *,
               quote='', quote_source='statement', attempt='', topics=None, version='',
               about_solve='', homework_flag=False):
    # Заглушка ИИ (AI_PLACEHOLDER) закрывает и явного поставщика: core.run её не смотрит.
    placeholder = (getattr(settings, 'AI_PLACEHOLDER', False)
                   and not policy.live_despite_placeholder(row.user))
    if placeholder or not provider.is_available():
        raise core.AiUnavailable(OFF_TEXT, kind='no_key')
    try:
        quota.check(row.user, mode=mode)
    except quota.Limited as exc:
        raise core.AiUnavailable(str(exc), kind='limit')
    model = pick_model(mode, model)
    row.model = model or ''
    found, actions = evidence.gather(mode, text, problem=problem, own_task=own, user=row.user,
                                     topics=topics)
    shown_ev, shown_act = evidence.for_model(found, actions)
    payload = {
        'policy': {'mode': mode, 'homework': homework, 'score_allowed': False,
                   'surface': row.surface},
        'context': _task(problem, mode, own, text, version),
        'history': history(row.user, thread, row.pk, problem_id=row.problem_id,
                           revision=row.revision, mode=mode, key=key_of(problem),
                           about_solve=about_solve, homework=homework_flag),
        'student_message': coach.clean(text, MESSAGE_MAX),
        'quote': [quote_source, coach.clean(quote, QUOTE_MAX)] if quote else None,
        'student_attempt': coach.clean(attempt, 2400) if attempt else '',
        'permitted_evidence': shown_ev,
        'allowed_actions': shown_act,
    }
    system = [prompts.CORE, prompts.TEACHING, prompts.FORMAT, prompts.MODE[mode]]
    checked = server_checked(mode, text, attempt)
    if checked:
        payload['server_checked'] = checked
        system.append(prompts.CALC_NOTE)
    body = json.dumps(payload, ensure_ascii=False)
    max_tokens = MAX_TOKENS[mode]
    hold = None
    if not meter.is_free(provider.name):
        try:
            hold = meter.reserve(model or '', max_tokens,
                                 len(body) + sum(len(b) for b in system), turn=row)
        except meter.UnknownPrice:
            raise core.AiUnavailable(PRICE_TEXT, kind='price')
        except meter.OverBudget:
            raise core.AiUnavailable(BUDGET_TEXT, kind='budget')
    # Одна реплика к модели разом (quota.busy); снимается в finally после вызова.
    lock = quota.busy(row.user)
    try:
        lock.__enter__()
    except quota.Limited as exc:
        meter.close(hold, settled=True)  # вызова не было: резерв денег снять
        raise core.AiUnavailable(str(exc), kind='limit')
    settled = False
    try:
        if provider.name == 'fake' and getattr(settings, 'ASSISTANT_DEMO_STUB', False):
            # Показ на площадке: подробная заглушка только помощника, модель не зовётся.
            from config import assistant_stub
            result = core.AiResult(parse(assistant_stub.reply(system, body)), {})
        else:
            # Без повторов SDK: резерв денег рассчитан на один вызов (решение 20.12.2026).
            with providers.no_retries(), providers.plain_text(), providers.reasoning(EFFORT.get(mode, '')):
                result = core.run(PROFILE, body, prompts.SCHEMA, row.user, provider=provider,
                                  model=model, system=system, private=True,
                                  max_tokens=max_tokens, parse=parse)
        settled = True
    except core.AiUnavailable as exc:
        # Отказ до отправки (ключ, лимит) — денег нет; обрыв после — неизвестно.
        settled = exc.kind in ('no_key', 'limit')
        raise
    finally:
        meter.close(hold, settled=settled)
        lock.__exit__(None, None, None)
    usage = result.usage or {}
    row.input_tokens = usage.get('input_tokens', 0)
    row.output_tokens = usage.get('output_tokens', 0)
    if not meter.is_free(provider.name):
        row.cost_usd += Decimal(str(usage.get('cost_usd', 0)))
    data = dict(result.data or {})
    diagnostic = data.pop('diagnostic', None)
    if isinstance(diagnostic, str) and diagnostic.strip() and getattr(row.user, 'is_staff', False):
        # Диагностика не смешивается с текстом: фильтр ключа видит только ответ ученику.
        env['diagnostic'] = diagnostic.strip()[:600]
    reply = joined_reply(data)
    reason = why_rejected(reply, mode, problem, '\n'.join([text, attempt, quote]))
    if reason:
        # Текст ответа в журнал не пишем: там может быть ключ.
        logger.info('assistant: ответ заменён, причина=%s режим=%s', reason, mode)
        row.effective_mode = 'fallback'
        probe = _card_probe(found) if reason == 'questions' and problem is not None else ''
        if probe:
            # Два вопроса в намёке: не выбираем механически первый или последний (R7:
            # «Почему?» без своего вопроса теряло смысл), а даём заготовленный зонд
            # карточки метода. Без нового платного вызова.
            env['evidence_ids'] = [probe[0]]
            return probe[1]
        return RETRY_TEXT if problem is not None or own else RETRY_FREE
    used, picked = evidence.chosen(data, found, actions)
    reply = evidence.humanize(reply, found, actions)
    env['evidence_ids'] = used
    # Ссылки на другие задачи без выбора модели: только вне работы над задачей. В намёке,
    # проверке и споре у карточки три чужие задачи сбивали с хода (показ 20.12.2026);
    # после полного разбора похожая задача для закрепления остаётся.
    working = problem is not None and mode in ('hint', 'check', 'dispute')
    env['actions'] = picked or ([] if working else
                                [a for a in actions if a['id'].startswith('p')][:6 if mode == 'plan' else 3])
    clarify = data.get('clarify')
    env['clarify'] = clarify.strip()[:300] if isinstance(clarify, str) and clarify.strip() else None
    return reply.strip()
