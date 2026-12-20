"""Одна реплика единого помощника — общий путь для главной и карточки.

Порядок проверок (08-IMPLEMENT): размер и повтор по ключу → тур и домашка →
привязка к задаче и версии → режим → источники → резерв денег → модель →
проверка ответа → запись и доставка. Отказ, переход по номеру и справка
по олимпиаде модель не вызывают.
"""
import json
import logging
import re
import time
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction

from catalog import coach
from problems.ai import core, providers

from . import context, knowledge, meter, policy, prompts

logger = logging.getLogger(__name__)

PROFILE = meter.PROFILE
MESSAGE_MAX = 2000
HISTORY_PAIRS = 3
MAX_TOKENS = {'hint': 1500, 'explain': 2000, 'solve': 6000, 'check': 3000, 'dispute': 3000,
              'plan': 2500, 'support': 1200}
REPLY_MAX = {'hint': 540, 'explain': 900, 'solve': 8000, 'check': 1500, 'dispute': 1500,
             'plan': 1500, 'support': 900}
RETRY_TEXT = coach.RETRY
OFF_TEXT = ('Помощник по задачам сейчас выключен. Поиск задач и справка по олимпиадам '
            'работают.')
BUDGET_TEXT = 'Помощник на этот месяц выбрал общий бюджет пилота. Поиск и справка работают.'
MEDIA_TEXT = 'Фото и листы пока не принимаю. Перепиши спорную строку текстом.'
SCORE = re.compile(r'\b\d+(?:[.,]\d+)?\s*(?:балл\w*|из\s+\d+)', re.I)
LINK = re.compile(r'https?://\S+|www\.\S+|<[a-z/][^>]*>', re.I)
#: Режимы, чьи реплики идут в историю для модели. Отказы, справка, заглушки — нет.
HISTORY_MODES = policy.MODEL_MODES


class BadRequest(Exception):
    pass


def _uuid(value, required=False):
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        if required:
            raise BadRequest('Нужен ключ реплики (turn_uuid).')
        return None


def tour_active(user, message):
    """Тур или контрольная со сроком идёт у этого человека — по базе, не по словам.

    Слова «сейчас пишу тур» тоже закрывают помощь: ученик сам сказал.
    """
    from django.db.models import Q
    from django.utils.timezone import now

    from olympiads.models import TrainingAttempt
    from problems.models_platform import ExamAttempt

    running = Q(expires_at__gt=now(), submitted_at__isnull=True)
    return bool(policy.TOUR_WORDS.search(message or '')
                or ExamAttempt.objects.filter(running, student=user).exists()
                or TrainingAttempt.objects.filter(running, user=user, with_timer=True).exists())


def history(user, thread, before_pk):
    from problems.models_platform import ChatTurn

    rows = (ChatTurn.objects.filter(user=user, thread=thread, error='',
                                    effective_mode__in=HISTORY_MODES, pk__lt=before_pk)
            .exclude(reply='').exclude(reply__in=coach.CANNED | {RETRY_TEXT})
            .order_by('-pk').values_list('user_text', 'reply')[:HISTORY_PAIRS])
    return [[coach.clean(m, 900), coach.clean(r, 1200)] for m, r in reversed(list(rows))]


def _task(problem, mode):
    """Условие для модели. Эталон — ТОЛЬКО в полном разборе по прямой просьбе."""
    if problem is None:
        return None
    task = {'statement': coach.clean(problem.statement, 16000),
            'parts': [[coach.clean(p.label, 40), coach.clean(p.statement, 4000)]
                      for p in problem.parts.all().order_by('pk')]}
    if mode == 'solve' and not problem.solution_needs_review and (problem.solution or '').strip():
        task['reference_solution'] = coach.clean(problem.solution, 8000)
    return task


def why_rejected(reply, mode, problem, student_text):
    """Код причины, по которой ответ модели не показываем, или ''."""
    if not isinstance(reply, str) or not reply.strip():
        return 'empty'
    s = reply.strip()
    if len(s) > REPLY_MAX[mode]:
        return 'long'
    if LINK.search(s) or coach.CONTACT.search(s):
        return 'link_or_contact'
    if mode in ('check', 'dispute') and SCORE.search(s):
        return 'score'
    answer = (problem.answer if problem is not None else '') or ''
    if mode == 'hint':
        return coach.why_rejected(s, 'free', answer)
    if mode == 'solve':
        return ''
    # Числовой ключ, который ученик не писал сам, вне полного разбора не повторяем.
    number = answer.strip(' \t\n$').replace('\u2212', '-')
    if number and number not in (student_text or '') and key_in(s, number):
        return 'key'
    return ''


def key_in(reply, number):
    """Встречается ли числовой ключ в ответе отдельным числом (сверка локальная)."""
    if not re.fullmatch(r'-?\d+(?:[.,]\d+)?', number):
        return False
    pattern = re.escape(number.replace(',', '.')).replace(r'\.', '[.,]')
    return bool(re.search(r'(?<![\d.,])' + pattern + r'(?!\d|[.,]\d)',
                          reply.replace('\u2212', '-')))


def parse(raw):
    s = (raw or '').strip()
    if s.startswith('```') and s.endswith('```'):
        s = s.split('\n', 1)[-1].rsplit('```', 1)[0]
    try:
        data = json.loads(s)
    except ValueError:
        return {'reply': None}
    return data if isinstance(data, dict) else {'reply': None}


def _result(turn, *, actions=(), sources=(), status='new', notes=(), retry_after=None):
    out = {'turn_uuid': str(turn.client_uuid) if turn.client_uuid else None,
           'thread_id': str(turn.thread) if turn.thread else None,
           'problem_id': turn.problem_id, 'mode': turn.effective_mode, 'reply': turn.reply,
           'actions': list(actions), 'sources': list(sources), 'notes': list(notes),
           'quota_state': {'remaining_today': core.remaining_today(turn.user)},
           'delivery_status': status}
    if retry_after:
        out['retry_after'] = retry_after
    return out


def turn(user, data, surface, problem=None):
    """Реплика помощника → словарь ответа. Поднимает BadRequest на мусор."""
    from problems.models_platform import ChatTurn

    text = str(data.get('text') or '').strip()
    if not text:
        raise BadRequest('Напиши вопрос.')
    if len(text) > MESSAGE_MAX:
        raise BadRequest('Слишком длинный вопрос: сократи его.')
    client_uuid = _uuid(data.get('turn_uuid'), required=surface == 'home')
    explicit = data.get('explicit_action') if data.get('explicit_action') in policy.ACTIONS else ''
    thread = _uuid(data.get('thread_id')) or uuid.uuid4()

    # Повтор той же реплики (таймаут, двойной клик) — та же доставка, без вызова.
    if client_uuid:
        done = ChatTurn.objects.filter(user=user, client_uuid=client_uuid).first()
        if done is not None:
            if not done.reply and not done.error:
                return _result(done, status='in_progress', retry_after=3)
            return _result(done, status='repeat')

    bound, ctx_error = None, ''
    if problem is None and data.get('context_token'):
        try:
            problem, bound = context.resolve(user, str(data['context_token']),
                                             str(data.get('expected_revision') or ''))
        except context.ContextError as exc:
            ctx_error = str(exc)
    elif problem is not None:
        bound = context.revision(problem)

    provider = providers.get_provider(getattr(settings, 'ASSISTANT_PROVIDER', 'glm'))
    model = getattr(settings, 'ASSISTANT_MODEL', '') or None
    row = ChatTurn(user=user, problem=problem, thread=thread, mode='free', user_text=text,
                   client_uuid=client_uuid, surface=surface, provider=provider.name,
                   model=model or '')
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        done = ChatTurn.objects.filter(user=user, client_uuid=client_uuid).first()
        return _result(done, status='in_progress', retry_after=3)

    started = time.monotonic()
    actions, sources, notes = [], [], []
    try:
        if ctx_error:
            row.effective_mode, row.reply = 'context', ctx_error
            actions = [{'id': 'find', 'label': 'Подобрать похожую', 'href': None}]
            return _result(row, actions=actions)
        if data.get('attachment_refs') and not getattr(settings, 'ASSISTANT_MEDIA', False):
            row.effective_mode, row.reply = 'media_off', MEDIA_TEXT
            return _result(row)

        tour = tour_active(user, text)
        homework = problem is not None and _homework(user, problem)
        intent = policy.intent_of(text, explicit, has_task=problem is not None)
        if problem is None and not tour and intent in policy.SUBJECT + ('lore', 'lore_or_plan'):
            choice = knowledge.variant_choices(text)
            if choice:
                row.effective_mode, row.reply = 'variant', choice['reply']
                return _result(row, actions=choice['actions'])
        decision = policy.decide(intent, tour_active=tour, homework=homework,
                                 has_task=problem is not None)
        row.effective_mode = decision.mode
        notes = decision.notes
        if not decision.call_model:
            if decision.mode == 'lore':
                found = knowledge.lore(text)
            elif decision.mode == 'find':
                found = knowledge.find(text, current=problem)
            else:
                found = {'reply': decision.canned, 'actions': [], 'sources': []}
            row.reply, actions, sources = found['reply'], found['actions'], found['sources']
            return _result(row, actions=actions, sources=sources, notes=notes)
        row.reply = _ask_model(row, decision.mode, problem, text, thread, homework, provider,
                               model, attempt=str(data.get('attempt') or ''))
        return _result(row, notes=notes)
    except core.AiUnavailable as exc:
        row.error = ('%s: %s' % (exc.kind, exc))[:500]
        row.reply = ''
        out = _result(row, notes=notes)
        out['reply'] = (BUDGET_TEXT if exc.kind == 'budget' else
                        OFF_TEXT if exc.kind == 'no_key' else str(exc))
        out['error'] = exc.kind
        return out
    finally:
        row.latency_ms = int((time.monotonic() - started) * 1000)
        row.save()


def _homework(user, problem):
    from catalog.chat import in_active_homework

    return in_active_homework(user, problem)


def _ask_model(row, mode, problem, text, thread, homework, provider, model, attempt=''):
    # Заглушка ИИ (AI_PLACEHOLDER) закрывает и явного поставщика: core.run её не смотрит.
    if getattr(settings, 'AI_PLACEHOLDER', False) or not provider.is_available():
        raise core.AiUnavailable(OFF_TEXT, kind='no_key')
    payload = {
        'policy': {'mode': mode, 'homework': homework, 'score_allowed': False,
                   'surface': row.surface},
        'context': _task(problem, mode),
        'history': history(row.user, thread, row.pk),
        'student_message': coach.clean(text, MESSAGE_MAX),
        'student_attempt': coach.clean(attempt, 2400) if problem is not None else '',
        'permitted_evidence': [],
        'allowed_actions': [],
    }
    max_tokens = MAX_TOKENS[mode]
    try:
        hold = meter.reserve(model or '', max_tokens, turn=row)
    except meter.OverBudget:
        raise core.AiUnavailable(BUDGET_TEXT, kind='budget')
    try:
        result = core.run(PROFILE, json.dumps(payload, ensure_ascii=False), prompts.SCHEMA,
                          row.user, provider=provider, model=model,
                          system=[prompts.CORE, prompts.MODE[mode]], private=True,
                          max_tokens=max_tokens, parse=parse)
    finally:
        meter.close(hold)
    usage = result.usage or {}
    row.input_tokens = usage.get('input_tokens', 0)
    row.output_tokens = usage.get('output_tokens', 0)
    row.cost_usd += Decimal(str(usage.get('cost_usd', 0)))
    reply = (result.data or {}).get('reply')
    reason = why_rejected(reply, mode, problem, text + '\n' + attempt)
    if reason:
        # Текст ответа в журнал не пишем: там может быть ключ.
        logger.info('assistant: ответ заменён, причина=%s режим=%s', reason, mode)
        row.effective_mode = 'fallback'
        return RETRY_TEXT
    return reply.strip()
