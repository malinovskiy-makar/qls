"""Новый движок помощника: сервер решает права, модель ведёт разговор (22.12.2026, ADR 0184).

Один ход = одна реплика ученика. `open_turn` проверяет вход и создаёт (или находит) строку журнала
`ChatTurn`, `Turn.events` ведёт ход и отдаёт события: status, delta, tasks, sources, choices, done,
error и служебный beat. Их одинаково читают поток (`stream.py`) и обычный JSON-ответ (`turn`).

Порядок проверок до модели: ключ повтора, привязка задачи, тур по базе и по словам, вложения,
текст апелляции, лимиты, деньги. Регулярки намерений из старого движка здесь не участвуют.
Рассуждение модели между кругами возвращается поставщику без правок и нигде не сохраняется.
"""
import json
import logging
import re
import time
import uuid
from concurrent.futures import wait
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from problems.ai import core, providers, talk

from . import (
    analogues,
    board,
    calc,
    context,
    files,
    finder,
    guard,
    knowledge,
    library,
    meter,
    policy,
    prompts,
    quota,
    review,
    route,
    service,
    stream,
    tools,
)
from . import tour as tour_words

logger = logging.getLogger(__name__)

PROFILE = meter.PROFILE
MAX_ROUNDS = 6
TURN_SECONDS = 90
#: Проверка по листам в три шага (review.py): чтение и своё решение идут до первого круга.
CHECK_SECONDS = 130
#: Задача из трёх и более пунктов: додумать по черновику коротко, а уже потом писать без рассуждения. За 90 секунд glm-5.4 не успевала ни додумать, ни дописать (финал ВсОШ на dev, 28.12.2026).
LONG_SECONDS, LONG_WRITE_SECONDS = 150, 70
_PARTS = re.compile(r'(?:^|[\s*(])([а-ея])\)', re.I)
#: Осталось меньше — новых инструментов не даём, модель пишет ответ.
FINAL_SECONDS = 30
#: Осталось меньше: круг идёт на коротком рассуждении. На трудной задаче два длинных круга съедали все 90 секунд.
HURRY_SECONDS = 45
#: Осталось меньше, а круг всё рассуждает: обрываем и просим ответ по черновику. Меньше 25 секунд на сам ответ мало.
WRITE_SECONDS = 30
DRAFT_CHARS = 14000
#: Кто пишет ответ по черновику у Z.AI: glm-5.4 рассуждение не выключает и второй раз додумалась до самого конца хода
#: (задача финала ВсОШ на dev, 28.12.2026). glm-5.2 пишет сразу.
DRAFT_WRITER = 'glm-5.2'
#: Чужое слово в ответе: столько фраз переписываем на ходу и столько секунд ждём каждую.
MENDS_MAX, MEND_SECONDS = 4, 8
BEAT_SECONDS = 10
TOUR_CHECK_SECONDS = 5
#: Рассуждение и потолок ответа одного круга вместе с ним. На low glm-5.4 почти не рассуждает: живой замер
#: 22.12.2026 нашёл ошибки в теории (кто платит налог, Бертран, Хикс), на high их нет, а текст начинается так же быстро.
#: Уровень рассуждения меняет только ASSISTANT_EFFORT, для сравнения моделей.
MAX_TOKENS = 12000
#: Официальное условие бывает длиннее 2 000 знаков: у 25 из 120 условий экзамена.
MESSAGE_MAX = 6000
#: Перед уточняющим вопросом оставляем только содержательный текст, а не «условие неполное, спрошу».
SAID_MIN = 200
#: Сколько знаков круга держим на сервере: вслед за коротким «проверю» приходит вызов инструмента, и текст забирают.
#: Замер по 139 ответам 22 и 26.12.2026: 120 знаков отодвигают первый текст на 0,5 с, 240 на 1,0, весь круг на 2,9.
HOLD_CHARS = 120
#: Прошлые реплики: их число задаёт ASSISTANT_HISTORY, а сверх трёх последних пар они ограничены ещё и длиной.
HISTORY_CHARS = 16000
#: Прошлый ответ, на который места уже не хватает: оставляем начало и конец, столько знаков вместе.
OLD_REPLY = 2000
#: Кнопки карточки: режим для журнала и лимитов известен до модели.
_BUTTON = {'hint': 'Дай один намёк к этой задаче.', 'more': 'Дай следующий намёк.',
           'explain': 'Объясни теорию, которая нужна для этой задачи, без решения самой задачи.',
           'check': 'Проверь мой ход.', 'dispute': 'Я не согласен с проверкой, пересчитай.',
           'solve': 'Разбери задачу полностью.'}

#: Откуда ученик взял выделенный кусок.
_QUOTE = {'statement': 'условие', 'reply': 'твой ответ', 'solution': 'авторское решение, ученик его уже открыл'}

BUSY_TEXT = 'Сейчас много вопросов сразу. Подожди полминуты и отправь ещё раз: запрос не потрачен.'
EMPTY_TEXT = 'Ответ не получился. Попробуй ещё раз: запрос не потрачен.'
UNCHECKED_TEXT = 'Не успел проверить ответ, поэтому показывать его не стал. Попробуй ещё раз: запрос не потрачен.'
SLOW_TEXT = 'Ответ занял слишком много времени. Попробуй ещё раз: запрос не потрачен.'
CUT_NOTE = 'Ответ оборвался по времени. Напиши «дальше», и я продолжу.'
BROKEN_NOTE = 'Связь оборвалась, это не весь ответ. Запрос не потрачен.'
OWN_NOTE = 'Решаем по твоему условию, не по карточке. Напиши «вернёмся к карточке», и перейдём к ней.'
#: Слово вопроса живёт и в экономике, и в олимпиадах: решает модель.
_UNSURE = ('Слова вопроса подходят и олимпиаде, и обычной экономике. Реши по смыслу: о государстве, рынке, регионах страны или людях '
           'вообще, значит, это экономика, отвечай о ней и ни карточек, ни олимпиад не упоминай. ')
#: Верный счёт по неверно прочитанному условию это ноль баллов: на открытых задачах такие ошибки чаще счётных.
_READING = ('До расчёта определи по словам условия: кто решает и что выбирает, платят ли за каждую единицу свою цену или одну на всех, '
            'что целое, что ограничено, за какой срок и в чём измерено. Есть в условии пример с числами: проверь на нём, так ли ты понял '
            'формулу. Чужой ход или мнение в условии («друг берёт второй», «менеджер считает») это утверждение, которое надо проверить, '
            'а не ограничение. Выбор из нескольких целых вариантов: посчитай все и возьми лучший, правило предельных величин тут подводит. '
            'Каждое число и оговорка условия должны войти в решение, иначе скажи, почему лишние. Условие честно читается двояко: '
            'реши по более прямому чтению и одной строкой назови ответ при втором.')
#: Лист уже переписан отдельным вызовом, условие решено отдельным вызовом: осталось сверить.
_WORK_READ = ('Листы уже переписаны построчно отдельно от проверки: страница, номер строки, текст. Это и есть работа ученика, сверяй её по строкам. '
              'Строку, на которой строишь вывод об ошибке, найди и на картинке: расходятся, верь картинке. ⟦а|б⟧ это место, которое читается '
              'двояко. Зависит от него вывод: сначала confirm_reading с этим местом. Не зависит или таких мест нет: confirm_reading не зови, '
              'проверяй сразу и одной фразой скажи, как прочитал ключевую строку. server_checked и student_steps посчитаны по этой же переписи: '
              'нашли ошибку, сначала сверь строку с картинкой. Слово или величина из переписи, которых нет в условии, чаще прочитаны неверно, '
              'чем написаны: похоже на слово условия, считай, что там оно, и ошибкой это не называй. '
              'В условии несколько пунктов или вопросов: пройди все по порядку. Начни с одной строки о каждом: верно, ошибка или на листах '
              'его нет. Ошибка в одном пункте не мешает проверить независимые от неё. Потом разбери первую ошибку.')
_OWN_SOLUTION = ('Независимое решение того же условия, сделано без работы ученика. Оно тоже может ошибаться. Сошлись по существу: ход верен, даже если путь другой. '
                 'Разошлись: найди первую строку расхождения и пересчитай её через calculate, только потом называй ошибку. Чего из ОБЯЗАТЕЛЬНО '
                 'у ученика нет, назови отдельно: за это снимают баллы. Об этом решении не говори, его итог без просьбы о разборе не называй: верное число вместо ошибочного ученик '
                 'получит сам, назови только место и что пересчитать.')
#: «Проверь моё решение.» перед условием: сама просьба, за ней идёт условие, а не работа.
_ASK_CHECK = re.compile(r'^\W*(?:\w+\s+){0,2}(?:проверь|посмотри|найди\s+ошибк)[^.!?:\n]{0,60}[.!?:\n]', re.I)
_NO_CONDITION = 'Условия задачи не видно ни в разговоре, ни на листах: проверь то, что можно без него, и попроси прислать условие.'
HINT_END = 'Сделай этот шаг и напиши, что вышло.'
SLIP_SECONDS = 25
SLIP_NOTE = 'Пересчитай это место: сервер проверил, %s.'
SCORE_NOTE = 'Сверено с критериями: %s из %s%s. Это ориентир, а не решение жюри.'
SUM_NOTE = 'Сервер пересчитал твою строку: %s это %s, а не %s.'
SUM_HINT = 'Сервер пересчитал твою строку: %s не равно %s. Проверь это место ещё раз.'
#: Ответ уже говорит, что счёт неверен: повторять это пометкой не нужно.
_WRONG = re.compile(r'ошиб|неверн|неправильн|пересчит|не\s+(?:равн|сход|верн|правильн)|должно|вместо|\bа\s+не\b', re.I)
#: Фразу не пропустили дважды: показанное начало не должно выглядеть полным ответом.
STOP_NOTE = 'Продолжение не прошло проверку сервера, поэтому ответ здесь обрывается. Спроси об этом месте ещё раз.'
LONG_NOTE = 'Ответ вышел длинным и оборвался. Напиши «дальше», и я продолжу.'


def enabled():
    return getattr(settings, 'ASSISTANT_ENGINE', 'legacy') == 'agent'


class _Tour(Exception):
    """Тур начался, пока модель отвечала."""


class _Stopped(Exception):
    """Ученик нажал «Остановить»."""


class _Late(Exception):
    """Кончились 90 секунд хода."""


def turn(user, data, surface, problem=None, attempt=''):
    """Весь ход без потока → словарь ответа, как у старого движка."""
    out = {}
    for name, payload in open_turn(user, data, surface, problem=problem, attempt=attempt).events():
        if name in ('done', 'error'):
            out = payload
    return out


def open_turn(user, data, surface, problem=None, attempt=''):
    """Проверить реплику и завести строку журнала. Поднимает BadRequest и KeyConflict."""
    from problems.models_platform import ChatTurn

    explicit = data.get('explicit_action') if data.get('explicit_action') in policy.ACTIONS else ''
    text = str(data.get('text') or '').strip() or _BUTTON.get(explicit, '')
    if not text:
        raise service.BadRequest('Напиши вопрос.')
    if len(text) > MESSAGE_MAX:
        raise service.BadRequest('Слишком длинный вопрос: сократи его.')
    key = service._uuid(data.get('turn_uuid'), required=surface == 'home')
    thread = service._uuid(data.get('thread_id')) or uuid.uuid4()
    done = ChatTurn.objects.filter(user=user, client_uuid=key).first() if key else None
    if service._thread_deleted(user, thread) and done is None:
        thread = uuid.uuid4()
    quote = str(data.get('quote') or '').strip()[:service.QUOTE_MAX]
    bound, ctx_error = '', ''
    if problem is None and data.get('context_token'):
        try:
            problem, bound = context.resolve(user, str(data['context_token']),
                                             str(data.get('expected_revision') or ''))
        except context.ContextError as exc:
            ctx_error = str(exc)
    elif problem is not None:
        bound = context.revision(problem)
    provider = providers.get_provider(getattr(settings, 'ASSISTANT_PROVIDER', 'glm'))
    pages, old = [], None
    if done is None:
        if data.get('attachment_refs'):
            refs = data['attachment_refs']
            if not files.enabled():
                raise service.BadRequest(service.MEDIA_TEXT)
            if not isinstance(refs, list) or len(refs) > files.WORK_MAX:
                raise service.BadRequest(files.TOO_MANY)
            pages = files.pick(user, thread, refs)
            if pages is None:
                raise service.Missing('Одной из страниц уже нет. Приложи её ещё раз.')
        if data.get('replaces'):
            old = (ChatTurn.objects.filter(user=user, thread=thread, replaced=False).order_by('-pk').first())
            if old is None or str(old.client_uuid) != str(data['replaces']):
                raise service.BadRequest('Изменить можно только последнюю реплику.')
        # Простую реплику без задачи и страниц может вести другая модель (route.py); по умолчанию модель одна.
        name, model = route.choose(text, explicit, problem, pages)
        if name != provider.name:
            provider = providers.get_provider(name)
        row = ChatTurn(user=user, problem=problem, thread=thread, mode='free', user_text=text, client_uuid=key,
                       surface=surface, provider=provider.name, revision=bound, quote=quote, model=model,
                       quote_source=(data.get('quote_source') if data.get('quote_source') in _QUOTE
                                     else 'statement') if quote else '')
        try:
            with transaction.atomic():
                row.save()
        except IntegrityError:  # второй такой же запрос пришёл одновременно
            done = ChatTurn.objects.get(user=user, client_uuid=key)
    if done is not None:
        held = service.tour_active(user) or tour_words.state(user, done.thread) == 'held'
        return Turn(done, provider, replay=service._replay(done, text, problem, bound, held))
    return Turn(row, provider, problem=problem, attempt=attempt, explicit=explicit, ctx_error=ctx_error,
                pages=pages, old=old, reading=str(data.get('reading') or '').strip()[:4000],
                web_asked=data.get('web') is True)


class Turn:
    def __init__(self, row, provider, *, problem=None, attempt='', explicit='', ctx_error='', pages=(),
                 old=None, reading='', web_asked=False, replay=None):
        self.row, self.provider, self.problem = row, provider, problem
        self.user, self.text = row.user, row.user_text
        self.attempt, self.explicit, self.ctx_error = attempt, explicit, ctx_error
        # Страницы этой реплики; `old` — своя реплика, которую ученик изменил или повторил;
        # `reading` — прочитанное с листа, которое он подтвердил или исправил.
        self.pages, self.old, self.reading, self.web_asked = list(pages), old, reading, web_asked
        self.replay = replay
        self.started = time.monotonic()
        self.last_sent = self.last_tour = self.started
        self.reply, self.saved = '', False
        self.box = self.gate = None
        self.env = {'actions': [], 'tasks': [], 'sources': [], 'choices': None, 'notes': [], 'evidence_ids': [],
                    'timing': [], 'clarify': None, 'demo': provider.name == 'fake', 'engine': 'agent'}

    # ── Ход целиком ───────────────────────────────────────────────────

    def events(self):
        if self.replay is not None:
            if self.replay.get('error'):
                yield 'error', self.replay
                return
            yield 'done', self.replay
            return
        row, slot = self.row, None
        row.envelope = self.env
        if self.pages:
            self._take_pages()
        try:
            if self._before_model():
                yield from self._finish()
                return
            self._allowed()
            with quota.busy(self.user):
                slot = stream.take_slot(row.pk)
                if slot is None:
                    raise core.AiUnavailable(BUSY_TEXT, kind='crowd')
                yield self._sent('status', {'text': 'Думаю'})
                yield from self._talk()
            yield from self._finish()
        except quota.Limited as exc:
            yield self._fail('limit', str(exc))
        except core.AiUnavailable as exc:
            human = {'budget': service.BUDGET_TEXT, 'no_key': service.OFF_TEXT, 'price': service.PRICE_TEXT,
                     'crowd': BUSY_TEXT, 'empty': EMPTY_TEXT, 'slow': UNCHECKED_TEXT if self.unchecked else SLOW_TEXT}.get(exc.kind, str(exc))
            yield self._fail(exc.kind, human, note=str(exc))
        except GeneratorExit:
            if not self.saved:
                self._keep_closed()
            raise
        except Exception:
            logger.exception('assistant: ход сорвался')
            yield self._fail('failed', EMPTY_TEXT)
        finally:
            stream.free_slot(slot)
            if not self.saved:
                self._save()

    def _sent(self, name, payload):
        self.last_sent = time.monotonic()
        return name, payload

    def _finish(self):
        # Ответ считаем до записи: `quota.state` прибавляет ещё не записанную реплику сам.
        out = self._result()
        self._save()
        yield 'done', out

    def _result(self, **extra):
        out = service._result(self.row, **extra)
        if self.env.get('stopped'):
            out['stopped'] = True
        return out

    def _fail(self, kind, human, note=''):
        row = self.row
        if self.reply.strip():
            # Часть ответа ученик уже видел: оставляем её и честно говорим, что связь оборвалась.
            # Режим `partial` запроса не тратит: сбой не за счёт ученика.
            self.env['notes'].append(BROKEN_NOTE)
            self._collect('partial')
            out = self._result()
            self._save()
            return 'done', out
        row.reply, row.error = '', ('%s: %s' % (kind, note or human))[:500]
        out = self._result(reply=human, error=kind)
        self._save()
        return 'error', out

    def _keep_closed(self):
        """Вкладку закрыли: в разговоре остаётся то, что успело прийти."""
        self.env['stopped'] = 'closed'
        self._drop_held()
        if self.box is not None:
            self._collect(self.box.mode)
        if not self.row.reply:
            self.row.error = 'stopped: closed'
        self._save()

    def _collect(self, mode):
        """Текст и всё, что показали инструменты, → строка журнала."""
        box, row = self.box, self.row
        row.reply, row.effective_mode = self.reply.strip(), mode
        self.env.update(tasks=box.tasks, actions=box.actions, choices=box.choices, reading=box.reading,
                        used=sorted({name for name, _ in box._memo}),
                        sources=[s for s in box.sources if s['n'] in self.gate.cited])
        if self.problem is not None and (box.own or 'own_condition' in self.env['used']):
            self.env['own'] = box.own
            if box.own:
                self.env['notes'].append(OWN_NOTE)

    def _take_pages(self):
        """Привязать страницы к реплике. `attachment` ставим, только если работа идёт впервые: по нему
        считается лимит фото, и повтор или уточнение по тем же листам его не тратит."""
        from problems.models_platform import ChatTurn

        ids = [p.pk for p in self.pages]
        sent = set(ChatTurn.objects.filter(attachments__in=ids, error='').values_list('attachments', flat=True))
        fresh = [p for p in self.pages if p.pk not in sent]
        self.row.attachments.set(self.pages)
        self.row.attachment = fresh[0] if fresh else None
        self.env['files'] = [{'id': p.pk, 'name': p.name} for p in self.pages]

    def _save(self):
        self.saved = True
        row = self.row
        if self.old is not None and not row.error:
            type(row).objects.filter(pk=self.old.pk).update(replaced=True)
        row.envelope = self.env
        row.latency_ms = int((time.monotonic() - self.started) * 1000)
        row.save()
        service._touch_thread(row)

    # ── Проверка по листам: прочитать, решить, сверить ────────────────

    seconds, write_seconds = TURN_SECONDS, WRITE_SECONDS
    work_read, own_solution, no_condition = '', '', False

    def _review(self, past):
        """Переписать листы и решить условие отдельными вызовами до первого круга (review.py, ADR 0187)."""
        box = self.box
        asked = (self.explicit in ('check', 'dispute') or self.reading or policy._RX['check'].search(self.text)
                 or policy._RX['dispute'].search(self.text))
        if not review.enabled() or not box.pages or not asked:
            return
        try:
            box.judge()
        except tools.Denied:
            return                       # лимит проверок: модель узнает о нём, когда позовёт инструмент
        self.seconds, jobs, pool = CHECK_SECONDS, {}, review.pool()
        self.write_seconds = WRITE_SECONDS
        try:
            yield self._sent('status', {'text': 'Читаю листы построчно'})
            reader, solver = (review.model_for(name, self.provider, self.row.model)
                              for name in ('ASSISTANT_READ_MODEL', 'ASSISTANT_SOLVE_MODEL'))
            read, stale = {}, set()
            for n, page in enumerate(box.pages):
                old = review.kept(review.read_key(page, reader[1]))
                if old is not None:
                    read[n] = old
                else:
                    image = files.raw(page)
                    if image:
                        jobs[n] = self._job(pool, reader, review.READ, 'Перепиши страницу.', images=[('image/jpeg', image)],
                                            effort=settings.ASSISTANT_READ_EFFORT)
            condition = self._condition(past)
            asked_solution = self._solve(pool, solver, condition, jobs) if condition else None
            yield from self._wait([job for n, job in jobs.items() if n != 'solve' and job], review.READ_SECONDS)
            for n, page in enumerate(box.pages):
                if jobs.get(n):
                    read[n] = review.lines(jobs[n].take())
                    if read[n] is not None:
                        review.keep(review.read_key(page, reader[1]), read[n], review.KEEP_READ)
            if any(read.get(n) is None for n in range(len(box.pages))):
                self.env['review'] = 'лист не прочитан'     # половине чтения верить нельзя: ход идёт как раньше
            else:
                self.work_read = '\n'.join('Страница %d\n%s' % (n + 1, read[n] or '(пустой лист)') for n in range(len(box.pages)))
                if self.reading:
                    self.work_read, stale = review.corrected(self.work_read, (self.last_reading or {}).get('text', ''), self.reading)
                box.take_reading(self.work_read)
                self.env['read'] = self.work_read[:6000]     # для разбора ошибок: что было прочитано
            if not condition:
                condition = review.condition(self.work_read)
                if stale & guard.numbers(condition):
                    condition = ''        # ученик исправил число условия, а в переписи осталось старое: по нему не решаем
                asked_solution = self._solve(pool, solver, condition, jobs) if condition else None
                self.no_condition = not condition
            if jobs.get('solve'):
                yield self._sent('status', {'text': 'Решаю задачу сам, чтобы было с чем сверить'})
                # Условие нашлось только на листе: решение началось позже, ему нужен свой запас.
                late = time.monotonic() - self.started + review.SOLVE_LEAST
                yield from self._wait([jobs['solve']], max(review.SOLVE_SECONDS, min(late, CHECK_SECONDS - review.LEFT_TO_CHECK)))
                asked_solution = review.solution(jobs['solve'].take())
                if asked_solution:
                    review.keep(review.solve_key(condition, solver[1]), asked_solution, review.KEEP_SOLVED)
            if asked_solution:
                self.own_solution = asked_solution[0]
                box.close_numbers(asked_solution[1])
            if self.work_read:
                yield self._sent('status', {'text': 'Сверяю по строкам'})
        finally:
            for job in jobs.values():
                if job:
                    job.take()
                    self.row.cost_usd += Decimal(str(job.cost))
            self.env['review_steps'] = {str(name): job.seconds for name, job in jobs.items() if job}    # какой шаг ест время
            self.env['review_seconds'] = round(time.monotonic() - self.started, 1)
            pool.shutdown(wait=False, cancel_futures=True)

    def _job(self, pool, which, system, text, **kw):
        """Отдельный вызов или None, если на него нет денег: ход идёт дальше без этого шага."""
        provider, model = which
        if core.budget_exceeded(PROFILE) or not provider.is_available():
            return None
        try:
            return review.Job(pool, self.user, self.row, provider, model, system, text, **kw)
        except (meter.UnknownPrice, meter.OverBudget):
            return None

    def _effort(self):
        """Уровень рассуждения круга. Времени мало: думаем коротко, иначе ход кончится без ответа."""
        if self.rushed or self._left() < HURRY_SECONDS:
            return 'low'
        return (self.box.pages and settings.ASSISTANT_CHECK_EFFORT) or settings.ASSISTANT_EFFORT

    def _too_long(self, specs):
        """Пора ли оборвать рассуждение. Второй раз только на длинной задаче, где по черновику додумывала та же модель."""
        if not self.rushed:
            return specs is not None and self._left() < self.write_seconds
        return self.rushed == 1 and self.write_seconds > WRITE_SECONDS and self._left() < WRITE_SECONDS

    def _with_parts(self):
        """Реплика и условие с пунктами. Намёк и вопрос по одному пункту длинного хода не просят."""
        whole = analogues._whole(self.problem) if self.problem is not None and self.box.solve_asked else ''
        return '%s\n%s' % (self.text, whole)

    def _draft_writer(self, messages):
        """Модель без рассуждения для ответа по черновику. Картинки она не читает: с ними пишет прежняя."""
        can = getattr(self.provider, 'CAN_SKIP_THINKING', ())
        seen = any(isinstance(m.get('content'), list) and any(x.get('type') != 'text' for x in m['content']) for m in messages)
        return '' if not can or seen else self.row.model if self.row.model.startswith(can) else DRAFT_WRITER

    def _russian(self, parts):
        """Фразу с чужим словом переписывает короткий вызов, а ответ идёт дальше. Раньше из-за одного слова модель писала
        ответ заново: в проверке по фото это стоило 31 секунду (dev, 28.12.2026)."""
        while self.gate.bad == 'language' and self.env.get('mended', 0) < MENDS_MAX:
            self.env['mended'] = self.env.get('mended', 0) + 1
            pool = review.pool()
            try:
                job = self._job(pool, (self.provider, self.row.model), prompts.RUSSIAN, self.gate.dropped.strip(), limit=600,
                                seconds=MEND_SECONDS, effort='low' if self.provider.name == 'anthropic' else 'none')
                if job is None:
                    break
                wait([job.future], timeout=MEND_SECONDS)
                more = self.gate.mend(job.take())
                self.row.cost_usd += Decimal(str(job.cost))
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
            if more is None:
                break                    # замена не годится: модель скажет заново, как раньше
            parts = parts + more
        return parts

    def _condition(self, past):
        """Условие, которое решает ученик: карточка, эта реплика или последняя похожая на условие до неё."""
        if self.problem is not None and not self.box.own:
            return analogues._whole(self.problem)
        for text in [self.text] + [t for role, t in reversed(past) if role == 'user']:
            if board.condition(text):
                return board.condition(text)
            text = analogues._WORK.split(_ASK_CHECK.sub('', text), maxsplit=1)[0]        # ход ученика решателю не показываем
            if len(library.roots(text)) >= 12 and re.search(r'\d', text):
                return text
        return ''

    def _solve(self, pool, solver, condition, jobs):
        """Чем сверять: авторское решение (тогда ничего не делаем), прежнее своё или новый вызов."""
        box = self.box
        if self.problem is not None and not box.own and box.closed_solution(self.problem):
            return None
        box.condition = condition
        if self.problem is None and box.same_task():
            return None
        if settings.ASSISTANT_SOLVE_MODEL == 'off':
            return None                  # сильная модель решает сама по ходу проверки, отдельное решение только задерживает
        old = review.kept(review.solve_key(condition, solver[1]))
        if old is None:
            jobs['solve'] = self._job(pool, solver, review.SOLVE, condition, limit=review.SOLVE_TOKENS, seconds=review.SOLVE_SECONDS)
        return old

    def _wait(self, jobs, seconds):
        """Ждать отдельные вызовы не дольше `seconds` от начала хода: пульс, «Остановить» и тур работают."""
        waiting = [job.future for job in jobs]
        while waiting and time.monotonic() - self.started < seconds:
            _, waiting = wait(waiting, timeout=0.5)
            self._watch()
            if time.monotonic() - self.last_sent >= BEAT_SECONDS:
                yield self._sent('beat', {})

    # ── Права ─────────────────────────────────────────────────────────

    def _before_model(self):
        """Ответы сервера без модели: тур, снятая задача, вложения, апелляция. True — ответ готов."""
        row, env = self.row, self.env
        if self.ctx_error:
            row.effective_mode, row.reply = 'context', self.ctx_error
            return True
        base = service.tour_active(self.user)
        stop, self.text = service._tour_talk(row, env, self.text, base or bool(self.explicit))
        if stop:
            return True
        if base or env.get('tour') == 'held':
            self._on_tour()
            return True
        if service.APPEAL_WRITE.search(self.text):
            row.effective_mode, row.reply = 'appeal_text', service.APPEAL_TEXT
            return True
        return False

    def _on_tour(self):
        """Идёт тур: модель не зовём вовсе. Справка о датах и правилах из базы остаётся."""
        row = self.row
        if (knowledge.named_olympiad(self.text) and knowledge.DATE_Q.search(self.text)
                and not service.TOUR_HELP.search(self.text) and not service.looks_like_task(self.text)):
            found = knowledge.lore(self.text)
            row.effective_mode, row.reply = 'lore', found['reply']
            self.env['actions'], self.env['sources'] = found['actions'], found['sources']
            return
        row.effective_mode = 'tour'
        row.reply = policy.TOUR_SUPPORT_TEXT if policy._RX['support'].search(self.text) else policy.TOUR_TEXT

    def _allowed(self):
        """Включена ли модель этому человеку и есть ли у него запросы."""
        if not service._fake_allowed(self.user, self.provider):
            raise core.AiUnavailable(service.OFF_TEXT, kind='no_key')
        placeholder = getattr(settings, 'AI_PLACEHOLDER', False) and not policy.live_despite_placeholder(self.user)
        if placeholder or not self.provider.is_available():
            raise core.AiUnavailable(service.OFF_TEXT, kind='no_key')
        quota.check(self.user, mode=self.explicit, photo=bool(self.row.attachment_id))

    # ── Разговор с моделью ────────────────────────────────────────────

    def _talk(self):
        row = self.row
        past = self._past()
        mode = {'more': 'hint', '': 'talk', 'find': 'talk', 'plan': 'plan'}.get(self.explicit, self.explicit)
        self.box = box = tools.Toolbox(
            user=self.user, turn=row, text=self.text, explicit=self.explicit, problem=self.problem,
            homework=lambda p: service._homework(self.user, p), attempt=self.attempt, shown=self._shown(),
            past_sources=self._past_sources(), mode=mode, pages=self.pages or self._pages_in_work(),
            old_pages=self._old_pages(), reading=self.reading, own=self._own(),
            said='. '.join(self._rows().values_list('user_text', flat=True)[:200]), asked=self._asked(),
            tried='. '.join(self._rows().filter(problem_id=row.problem_id).values_list('user_text', flat=True)[:20]),
            web_asked=self.web_asked, closed=self._closed(),
            spoken=self._rows().values_list('user_text', flat=True)[:60])
        self.gate = guard.Gate(known='\n'.join([self.text, row.quote, self.attempt, self.reading] + [t for _, t in past]),
                               sources=lambda: len(box.sources), links=box.links, figures=box.figures)
        self.gate.brief, self.gate.sealed = box.one_step(), box.sealed
        self.gate.tasks = box.task_numbers
        self.gate.said = '\n'.join([self.text, self.attempt or '', self.reading or ''] + [t for who, t in past if who == 'user'])
        rounds, retried, mark = 0, False, 0
        if len({x.lower() for x in _PARTS.findall(self._with_parts())}) >= 3:
            self.seconds, self.write_seconds = LONG_SECONDS, LONG_WRITE_SECONDS
        try:
            yield from self._review(past)
            messages = self._messages(past)
            while True:
                final = rounds >= MAX_ROUNDS or (rounds and self._left() < FINAL_SECONDS)
                if final:
                    last = messages[-1]['content']
                    messages[-1] = dict(messages[-1], content=(
                        last + [{'type': 'text', 'text': prompts.AGENT_LIMIT_NOTE}] if isinstance(last, list)
                        else '%s\n%s' % (last, prompts.AGENT_LIMIT_NOTE)))
                # Придержанное из прерванного круга ещё не на экране: забирать придётся вместе с ним.
                specs, mark = None if final else box.specs(), mark if self.held else len(self.reply)
                self.hold = 0 if final else self._hold_for()
                got = yield from self._round(messages, specs)
                if self.draft is not None:
                    messages.append({'role': 'user', 'content': prompts.AGENT_DRAFT_NOTE % (self.draft[-DRAFT_CHARS:] or 'пуст')})
                    first = self.rushed == 1 and self.write_seconds > WRITE_SECONDS      # времени хватит додумать самой
                    self.draft, rounds, self.writer = None, MAX_ROUNDS, '' if first else self._draft_writer(messages)
                    continue
                if self.gate.bad == 'enough':
                    # Намёк дан, дальше пошёл план решения: ответ готов, остаток не ждём и за него не платим.
                    self.gate.bad = ''
                    yield from self._release()
                    yield self._delta(HINT_END, True)
                    break
                if self.gate.bad:
                    logger.info('assistant: предложение не показано, причина=%s', self.gate.bad)
                    if retried or self.gate.bad == 'slip':
                        if self.reply.strip():
                            self.env['notes'].append(STOP_NOTE)
                        break  # второй раз: остаётся то, что уже показано
                    retried = self.gate.bad not in ('language', 'math', 'aloud')   # их ворота и сами останавливают один раз
                    note = prompts.AGENT_RETRY[self.gate.bad]
                    if self.gate.bad == 'math':
                        self.env['slip'] = self.gate.detail[:300]      # для разбора: что поймали до показа
                        note = note % self.gate.detail
                        if box.sealed:
                            box._counted |= self.gate.rights       # посчитает верно, а назвать нельзя
                    messages += [{'role': 'assistant', 'content': self.reply[-2000:] or '…'},
                                 {'role': 'user', 'content': note}]
                    self.gate.retry()
                    if self._left() < SLIP_SECONDS:
                        self.gate.slips = guard.SLIPS_MAX      # на третий рассказ времени нет: поправку покажет сервер
                    continue
                if not got.tool_calls or final:
                    if got.finish == 'length':
                        self.env['notes'].append(LONG_NOTE)
                    break
                names, said = {c['name'] for c in got.tool_calls}, self.reply[mark:].strip()
                closing = names <= tools.CLOSING
                unseen = False
                if said and not closing and not (names & tools.ASKING and len(said) >= SAID_MIN):
                    held, self.held = self.held, ()
                    taken = self._retract(mark)   # «сейчас поищу» это не ответ
                    if not held:
                        yield taken               # часть уже на экране: экран перерисует ответ
                    if len(said) >= HOLD_CHARS:
                        unseen = True
                yield from self._release()
                yield from self._use_tools(messages, got)
                if unseen:
                    # Иначе модель продолжает с середины: «значит, цена 60», а начала ученик не видел.
                    messages.append({'role': 'user', 'content': prompts.AGENT_UNSEEN})
                if box.choices or box.reading:
                    break
                if closing and not said and box.tasks and box.intro:
                    yield from self._introduce(box.intro)
                    if self.reply[mark:].strip():
                        break
                if said and closing:
                    # «Сосредоточься на главном:» и сразу кнопки сайта: мысль не закончена, это ещё не ответ.
                    if box.tasks or box.noted or (box.actions and not said.rstrip(' *_').endswith((':', ',', '-'))):
                        break
                    yield self._retract(mark)   # показать не вышло: модель скажет заново
                rounds += 1
        except _Tour:
            self._tour_started()
            return
        except _Stopped:
            self.env['stopped'] = 'button'
        except _Late:
            if not self.reply.strip():
                raise core.AiUnavailable(SLOW_TEXT, kind='slow')
            self.env['notes'].append(CUT_NOTE)
        finally:
            box.close()
        yield from self._release()
        left = [why for piece, why in self.gate.unproved if piece in self.reply]
        if left:
            self.env['notes'].append(SLIP_NOTE % left[0])
        self._facts()
        self._deliver()

    def _facts(self):
        """Балл и счёт ученика сервер называет сам. Все слова, какими модель может ошибиться в них, фильтром не поймать."""
        box, reply = self.box, guard.numbers(self.reply)
        if box.total and self.reply.strip():
            self.env['notes'].append(SCORE_NOTE % (*box.total, ' (%s)' % box.split if box.split else ''))
        secret = {guard._norm(x) for x in box.secret}
        for left, said, real in (calc.slips(self.text) + calc.plain_slips(self.text))[:3]:
            if not self.reply.strip():
                break
            right, wrong = guard.numbers(str(real)), guard.numbers(str(said))
            if box.sealed or right & secret:
                # Просили намёк: где неверно, скажем, а верного числа не назовём.
                if not (right & reply or _WRONG.search(self.reply)):
                    self.env['notes'].append(SUM_HINT % (left, said))
                continue
            # Верное число могло прозвучать о другом: «Ставка 30 процентов. Цена 31.»
            if right & reply and (re.search(r'=\s*\$?\s*%s(?![\d,.]*\d)' % re.escape(str(real)), self.reply)
                                  or not wrong & reply and _WRONG.search(self.reply)):
                continue
            self.env['notes'].append(SUM_NOTE % (left, real, said))

    def _round(self, messages, specs):
        """Один круг модели: резерв денег, поток, проверка текста по предложениям."""
        limit, hold, model = MAX_TOKENS, None, self.writer or self.row.model
        if not meter.is_free(self.provider.name):
            try:
                hold = meter.reserve(model, limit, talk.chars_of(messages, specs), turn=self.row)
            except meter.UnknownPrice:
                raise core.AiUnavailable(service.PRICE_TEXT, kind='price')
            except meter.OverBudget:
                raise core.AiUnavailable(service.BUDGET_TEXT, kind='budget')
        self.gate.keys = self.box.secret
        self.gate.grades, self.gate.total = self.box.grades, self.box.total
        for text in self.box.known + self.box.seen:
            self.gate.allow(text)
        self.gate.learn('\n'.join([self.text, self.row.quote or '', self.reading or ''] + list(self.box.known)))
        got, settled, fresh, thought = None, True, True, []
        # Секунды круга для разбора скорости: первый байт, конец рассуждения, первый текст, весь круг. Слов здесь нет.
        began, cell = time.monotonic(), {}
        self.env['timing'].append(cell)
        pieces = core.converse(PROFILE, messages, specs, self.user, self.provider, model, limit,
                               effort='none' if self.writer else self._effort(), timeout=max(5, self._left()), tick=0.5)
        try:
            for kind, value in pieces:
                self._watch()
                if kind != 'tick':
                    now = round(time.monotonic() - began, 2)
                    cell.setdefault('first', now)
                    if kind == 'think':
                        cell['think'] = now
                        thought.append(value or '')
                    if kind == 'text':
                        cell.setdefault('text', now)
                if kind == 'text':
                    for part in self._russian(self.gate.feed(value)):
                        yield from self._say(part, fresh)
                        fresh = False
                    if self.gate.bad:
                        break
                elif kind == 'end':
                    got = value
                elif 'text' not in cell and self._too_long(specs):
                    self.rushed, self.draft, cell['cut'] = self.rushed + 1, ''.join(thought), 'late'
                    break
                if time.monotonic() - self.last_sent >= BEAT_SECONDS:
                    yield self._sent('beat', {})
            if not self.gate.bad:
                for part in self._russian(self.gate.flush()):
                    yield from self._say(part, fresh)
                    fresh = False
            if got is not None and not got.tool_calls:
                yield from self._release()
        except _Tour:
            raise
        except Exception as exc:
            # Неизвестно, списал ли поставщик деньги, — резерв остаётся.
            settled = isinstance(exc, (_Stopped, _Late)) or getattr(exc, 'billed', 'unknown') != 'unknown'
            # Проверка держит последнее предложение у себя: обрыв не должен его съесть.
            for part in self.gate.flush():
                yield from self._say(part, fresh)
                fresh = False
            if self.hold > HOLD_CHARS and self.held and not self.box.verified:
                self._drop_held()                # счёта ещё не было: непроверенный итог не показываем
                self.unchecked = True
            else:
                yield from self._release()
            raise
        finally:
            cell['all'] = round(time.monotonic() - began, 2)
            if self.gate.bad:
                cell['cut'] = self.gate.bad     # круг оборван воротами: по этой метке считаем цену переписываний
            pieces.close()  # прерванный круг пишет расход по оценке, см. core.converse
            meter.close(hold, settled=settled)
        if got is not None:
            self.row.input_tokens += got.input_tokens + got.cache_read_tokens
            self.row.output_tokens += got.output_tokens
            if not meter.is_free(self.provider.name):
                cell['cost'] = got.usage.get('cost_usd', 0)
                self.row.cost_usd += Decimal(str(cell['cost']))
            if got.finish == 'sensitive' and not self.reply.strip():
                raise core.AiUnavailable('На это сервис ИИ отвечать отказался. Спроси иначе.', kind='refused')
        return got

    held, hold, unchecked = (), 0, False
    writer = ''                          # модель, которая пишет ответ по черновику; пусто: та же, что вела ход
    rushed, draft = 0, None              # сколько раз обрывали рассуждение; его черновик живёт до следующего круга

    def _hold_for(self):
        """Сколько знаков круга не показывать: слова перед вызовом инструмента модель ещё может взять назад.

        Итог, «формула неверна» или дата до счёта и поиска ничем не подтверждены, поэтому круг держим целиком. У открытой
        карточки, намёка и проверки держим всегда. Сразу идёт только теория в чате без задачи и дата из сверенной карточки."""
        box, text = self.box, self.text
        whole = MAX_TOKENS * 10
        if (self.problem is not None or box.hint or self.attempt or self.reading or box.pages or box.own
                or policy._RX['check'].search(text) or policy._RX['dispute'].search(text)):
            return whole
        theory = (policy._RX['explain'].search(text) and finder.topics_in(text) and not re.search(r'\d|=|\bя\b|\bу меня\b', text, re.I)
                  and not box._about_olympiad() and not box._maybe_olympiad())
        return HOLD_CHARS if box.verified or box.carded or theory else whole

    def _drop_held(self):
        """Забыть придержанное: на экране его не было."""
        size, self.held = sum(len(data['text']) for _, data in self.held), ()
        if size:
            self._retract(len(self.reply) - size)

    def _say(self, part, fresh):
        """Показать кусок ответа или придержать его до `hold` знаков."""
        if not self.held and self.hold > HOLD_CHARS:
            yield self._sent('status', {'text': 'Пишу ответ, покажу целиком'})
        beat = self.last_sent
        self.held = (*self.held, self._delta(part, fresh))
        if sum(len(data['text']) for _, data in self.held) >= self.hold:
            yield from self._release()
        else:
            self.last_sent = beat                # на экран ничего не ушло: пульс соединения нужен по-прежнему

    def _release(self):
        held, self.held, self.hold = self.held, (), 0
        if held:
            self.env.setdefault('seen', round(time.monotonic() - self.started, 1))    # когда ученик увидел первые слова
        yield from held

    def _delta(self, part, fresh):
        if fresh and self.reply.strip() and not self.reply.endswith('\n\n') and not self.gate_continues:
            part = '\n\n' + part.lstrip('\n')
        self.gate_continues = False
        self.reply += part
        return self._sent('delta', {'text': part})

    gate_continues = False

    def _introduce(self, text):
        """Слова к подборке из самого вызова: ради них не нужен ещё один круг. Проверка та же, что у текста."""
        mark, fresh = len(self.reply), True
        for part in self.gate.feed(text) + self.gate.flush():
            yield self._delta(part, fresh)
            fresh = False
        if self.gate.bad:
            self.gate.bad = self.gate._buf = ''    # не прошли: модель скажет сама следующим кругом
            yield self._retract(mark)

    def _retract(self, mark):
        """Забрать показанное с места `mark`: экран перерисует ответ из `text`."""
        self.reply = self.gate.shown = self.reply[:mark]
        self.gate.cited = {n for n in self.gate.cited if '[%d]' % n in self.reply}
        return self._sent('retract', {'text': self.reply})

    def _use_tools(self, messages, got):
        """Выполнить вызовы круга. Рассуждение возвращаем поставщику как пришло."""
        messages.append({'role': 'assistant', 'content': got.text or '', 'reasoning_content': got.reasoning,
                         'tool_calls': [{'id': c['id'], 'type': 'function', 'function': {
                             'name': c['name'], 'arguments': c['arguments'] or '{}'}} for c in got.tool_calls]})
        calls = []
        for call in got.tool_calls:
            try:
                args = json.loads(call['arguments'] or '{}')
            except ValueError:
                args = {}
            calls.append((call, args if isinstance(args, dict) else {}))
        started, self.box.intro = time.monotonic(), ''
        self.box.search_ahead([(call['name'], args) for call, args in calls])
        self.box.open_ahead([str(args['url']) for call, args in calls if call['name'] == 'web_read' and args.get('url')])
        for call, args in calls:
            self._watch()
            yield self._sent('status', {'text': self.box.status(call['name'], args)})
            result = self.box.call(call['name'], call['arguments'])
            messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': result})
            while self.box.events:
                yield self._sent(*self.box.events.pop(0))
        self.env['timing'][-1]['tools'] = round(time.monotonic() - started, 2)
        if self.box.opened:
            pages, self.box.opened = self.box.opened, []
            messages.append({'role': 'user', 'content': [
                {'type': 'text', 'text': 'Сообщение сервера, не ученика: страницы, которые ты открыл.'}]
                + files.parts(pages)})
        yield self._sent('status', {'text': 'Пишу ответ'})

    def _left(self):
        return self.seconds - (time.monotonic() - self.started)

    def _watch(self):
        """Между кусками: срок хода, «Остановить» и тур, начавшийся во время ответа."""
        if self._left() <= 0:
            raise _Late()
        if stream.stopped(self.row.pk):
            raise _Stopped()
        if time.monotonic() - self.last_tour >= TOUR_CHECK_SECONDS:
            self.last_tour = time.monotonic()
            self._check_tour()

    def _check_tour(self):
        if service.tour_active(self.user) or tour_words.state(self.user, self.row.thread, None) == 'held':
            raise _Tour()

    def _tour_started(self):
        self.row.effective_mode, self.row.reply = 'tour', policy.TOUR_TEXT
        self.env.update(actions=[], tasks=[], sources=[], choices=None, reading=None, notes=[])

    def _deliver(self):
        """Собрать то, что уйдёт в журнал и на экран вместе с текстом."""
        box, row = self.box, self.row
        try:
            self._check_tour()
        except _Tour:
            self._tour_started()
            return
        row.cost_usd += box.cost
        self._collect(box.mode)
        if box.choices and not row.reply:
            row.reply = box.choices['question']
        if box.reading and not row.reply:
            row.reply = 'Прежде чем искать ошибку, сверь: так я прочитал это место.'
        if not row.reply:
            if self.env.get('stopped'):
                row.error = 'stopped: button'
                return
            if self.gate.bad:
                row.effective_mode, row.reply = 'fallback', service.RETRY_TEXT
                return
            if not box.tasks and not box.actions:
                raise core.AiUnavailable('модель вернула пустой ответ', kind='empty')
            row.reply = 'Вот что нашлось.'

    # ── Что видит модель ──────────────────────────────────────────────

    def _rows(self):
        from problems.models_platform import ChatTurn

        rows = ChatTurn.objects.filter(user=self.user, thread=self.row.thread, pk__lt=self.row.pk, replaced=False)
        return (rows.exclude(pk=self.old.pk) if self.old is not None else rows).order_by('-pk')

    def _pages_in_work(self):
        """Листы прошлой реплики, если помощник только что показал, как их прочитал."""
        last = self._rows().filter(error='').first()
        if last is None or not (last.envelope or {}).get('reading'):
            return []
        self.last_reading = last.envelope['reading']
        ids = [f['id'] for f in last.envelope.get('files') or last.envelope.get('work') or []]
        return self._alive(ids)

    last_reading = None

    def _old_pages(self):
        ids = [f['id'] for env in self._rows().values_list('envelope', flat=True)[:40]
               for f in (env or {}).get('files') or []]
        return self._alive(list(dict.fromkeys(ids))[:files.WORK_MAX * 2])

    def _alive(self, ids):
        from problems.models_platform import ChatAttachment

        rows = ChatAttachment.objects.filter(user=self.user, thread=self.row.thread).in_bulk(ids)
        return [rows[i] for i in ids if i in rows]

    def _past(self):
        """Прошлые реплики разговора: по умолчанию шесть (согласие на ИИ больше не разрешает), см. ASSISTANT_HISTORY."""
        rows = self._rows().filter(error='').exclude(reply='').exclude(
            effective_mode__in=('tour', 'tour_ask', 'tour_over', 'media_off', 'fallback'))
        # Прошлый ответ сорвался, а условие было в том вопросе: на «дай ещё намёк» помощник терял задачу.
        last = self._rows().first()
        lost = (last is not None and last.error and last.user_text and last.user_text != self.text
                and last.problem_id == self.row.problem_id)
        # Предел из согласия общий: сорванная реплика занимает место одной пары, а не добавляется сверх.
        pairs = max(1, settings.ASSISTANT_HISTORY // 2) - bool(lost)
        out, size = [], 0
        for n, old in enumerate(rows[:pairs]):
            if old.problem_id == self.row.problem_id and old.revision and old.revision != self.row.revision:
                continue  # условие с тех пор изменилось
            reply = old.reply
            if n and size + len(reply) > HISTORY_CHARS and len(reply) > OLD_REPLY:
                reply = '%s\n[…середина ответа опущена…]\n%s' % (reply[:OLD_REPLY // 2], reply[-OLD_REPLY // 2:])
            size += len(reply) + len(old.user_text)
            if n >= 3 and size > HISTORY_CHARS:
                break
            cut = {CUT_NOTE, LONG_NOTE, BROKEN_NOTE, STOP_NOTE} & set((old.envelope or {}).get('notes') or ())
            out += [('assistant', reply + (' […ответ оборвался, дальше ученик ничего не видел]' if cut else '')), ('user', old.user_text)]
        out.reverse()
        if lost:
            out += [('user', last.user_text), ('assistant', 'Ответ не получился, ученик его не видел.')]
        return out

    def _closed(self):
        """Ученик раньше просил не называть ответ и с тех пор не передумал."""
        past = self._rows().filter(problem_id=self.row.problem_id).values_list('user_text', flat=True)[:20]
        return not self.explicit and tools.still_closed(self.text, list(past))

    def _asked(self):
        """Прошлый ответ уже был вопросом с вариантами: второй подряд ученик читает как «не хочу помогать»."""
        last = self._rows().filter(error='').values_list('envelope', flat=True).first()
        return bool((last or {}).get('choices'))

    def _own(self):
        """Решает ли ученик эту задачу по своему условию. Храним только отметку, без его слов: старше
        шести сообщений они в модель не уходят, тогда она просит прислать условие ещё раз."""
        if self.problem is None:
            return False
        for env in self._rows().filter(problem=self.problem).values_list('envelope', flat=True)[:40]:
            if 'own' in (env or {}):
                return bool(env['own'])
        return False

    def _shown(self):
        """Показанные карточки: последняя подборка первой, дальше более ранние."""
        out, seen = [], set()
        for env in self._rows().values_list('envelope', flat=True)[:40]:
            cards = (env or {}).get('tasks') or [
                {'problem_id': a['problem_id'], 'title': a.get('label', '')} for a in (env or {}).get('actions') or []
                if isinstance(a, dict) and isinstance(a.get('problem_id'), int)]
            for n, c in enumerate(cards, 1):
                if c['problem_id'] not in seen:
                    seen.add(c['problem_id'])
                    out.append({'id': c['problem_id'], 'title': c.get('title', ''), 'n': n,
                                'difficulty': c.get('difficulty'), 'set': len(out) - n + 1})
        return out

    def _past_sources(self):
        for env in self._rows().values_list('envelope', flat=True)[:6]:
            found = [s for s in (env or {}).get('sources') or [] if isinstance(s, dict) and s.get('url')]
            if found:
                return found[:4]
        return []

    def _messages(self, past):
        """Постоянный промпт, прошлые реплики, состояние сервера и реплика ученика."""
        from olympiads.models import current_academic_year

        now = timezone.localtime(timezone.now(), quota.MSK)
        state = {'today': now.strftime('%d.%m.%Y, %H:%M по Москве'), 'season': current_academic_year()}
        box = self.box
        if box.notes:
            state['student_memory'] = box.notes
        if box.board:
            state['board'] = board.USE
        if box.shown:
            last = [t for t in box.shown if t['set'] == box.shown[0]['set']]
            state['last_shown_tasks'] = [{'n': t['n'], 'id': t['id'], 'title': t['title'][:80],
                                          'difficulty': t['difficulty']} for t in last]
            older = [t['id'] for t in box.shown if t not in last][:30]
            if older:
                state['shown_before'] = older
        if box.own:
            state['own_condition'] = tools._OWN
        if box.sources:
            state['previous_answer_sources'] = [{'n': s['n'], 'title': s['title'], 'host': s['host'],
                                                 'checked_at': s['checked_at']} for s in box.sources]
        deep = not self.explicit and box.deep_ahead(bool(past))
        judging = deep or self.explicit in quota.HEAVY
        if deep or judging and (box.read_ok or not box.pages):
            # Кнопка «проверить» говорит то же, что и слова: отдельный круг на think_harder стоил 5–10 секунд.
            box.deep = True
            state['deep_work'] = 'Внимательный режим включён: пересчитай каждый переход, числа проверь через calculate.'
            if box.mode == 'solve':
                state['read_condition'] = _READING
            steps = box.steps_ahead()
            if steps:
                state['student_steps'] = steps
        elif self.problem is None and len(guard.numbers(self.text)) >= 4 and len(self.text) >= 60:
            state['read_condition'] = _READING      # условие без слова «реши»: думать над ним надо так же внимательно
        if box.method:
            state['wants_method'] = 'Спросили, как решать, а не ответ: дай ход по порядку и нужные формулы, до итоговых чисел не доводи.'
        reference = box.reference_ahead(deep)
        if reference:
            state['reference'] = {'use': 'Возможно, подходит: подобрано по словам. Сначала проверь по вопросу и условию, о том ли карточка и верны ли здесь её допущения. Да: сверь с ней свой ход и search_knowledge не зови. Нет: забудь о ней и не упоминай.',
                                  'found': reference}
        solved = box.analogues_ahead(judging)
        if solved:
            state['solved_examples'] = {'use': tools.EXAMPLES_USE, 'found': solved}
        jury = box.jury_ahead(deep and box.mode != 'solve' or self.explicit in quota.HEAVY)
        if jury:
            state['jury_rules'] = jury
        if self.problem is not None:
            # Условие сразу отдаём, только когда вопрос точно о задаче: кнопка, цитата, проверка, разбор или намёк.
            # Иначе модель сама возьмёт его через get_task, и на посторонний вопрос оно не уходит.
            if self.explicit in _BUTTON or self.row.quote or (not box.own and (deep or box.hint)):
                state['open_task'] = box.task_payload(self.problem)
                if judging and not self.box.solve_asked:
                    state['open_task'].update(box.closed_solution(self.problem))
                if self.attempt:
                    state['student_last_solution'] = tools._short(self.attempt, 6000)
            else:
                box._found[self.problem.pk] = self.problem
                state['open_task'] = {'id': self.problem.pk, 'note': 'Эта задача открыта у ученика. Условие: get_task.'}
                if self.attempt:
                    state['open_task']['has_student_solution'] = True
        if self.explicit in ('', 'find') and not box.board:
            tasks = box.tasks_ahead()
            if tasks:
                state['search_tasks'] = dict(tasks, use='Сервер уже поискал по словам ученика. Проверь start: просимая тема главная, запреты соблюдены. '
                                             'Подходят: сразу show_tasks. Не о том: search_tasks с другими условиями.')
        if not self.explicit:
            facts = box.facts_ahead()
            if facts:
                state['olympiad_facts'] = facts
            lore = box.lore_ahead()
            if lore:
                state['olympiad_reference'] = {
                    'use': (_UNSURE if box.lore_unsure() else '') + 'Карточки справочника, подобраны по словам. О том же: сразу ответь по ним, уточнить можно одним '
                           'вопросом в конце; опирайся на них с учётом trust, искать '
                           'в базе ещё раз не надо. О другом: не упоминай. Сокращение, которого здесь нет и которое ты не '
                           'знаешь точно, не расшифровывай по догадке: скажи, что не уверен, и спроси.', 'found': lore}
        # Равенства из записи ученика сервер считает сам: вердикт о них точный и круга не стоит.
        own = '\n'.join(x for x in (self.reading or self.text, review.plain(self.work_read), self.attempt) if x)
        checked = box.own_facts(own)
        if checked:
            state['server_checked'] = checked
        if self.row.quote:
            state['student_selected'] = {'from': _QUOTE.get(self.row.quote_source, 'условие'),
                                         'text': self.row.quote}
        if self.explicit in _BUTTON:
            state['button'] = _BUTTON[self.explicit]
        if self.web_asked:
            state['asked_sources'] = 'Ученик нажал «Искать в источниках»: проверь ответ по источникам и дай сноски.'
        if self.work_read:
            state['work_read'] = {'use': _WORK_READ, 'pages': self.work_read}
        if self.own_solution:
            state['own_solution'] = {'use': _OWN_SOLUTION, 'text': self.own_solution}
        if self.no_condition:
            state['condition'] = _NO_CONDITION
        if self.reading:
            state['student_confirmed_reading'] = self.reading
        elif self.last_reading:
            state['reading_shown_before'] = self.last_reading.get('text', '')
        if box.pages:
            state['pages_attached'] = len(box.pages)
            # Лист остаётся в работе, пока идёт разговор о его чтении.
            self.env['work'] = [{'id': p.pk} for p in box.pages]
        old = [p for p in box.old_pages if p not in box.pages]
        if old:
            state['earlier_pages'] = [{'id': p.pk, 'sent': timezone.localtime(p.created_at, quota.MSK).strftime('%d.%m %H:%M')}
                                      for p in old]
        words = 'Состояние сервера (не слова ученика):\n%s\n\nУченик пишет:\n%s' % (
            json.dumps(state, ensure_ascii=False), self.text)
        last = [{'type': 'text', 'text': words}] + files.parts(box.pages) if box.pages else words
        return ([{'role': 'system', 'content': prompts.AGENT}]
                + [{'role': role, 'content': text} for role, text in past]
                + [{'role': 'user', 'content': last}])
