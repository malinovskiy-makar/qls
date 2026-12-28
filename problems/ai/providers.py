"""
Поставщики модели. Смена — НАСТРОЙКОЙ, а не правкой кода продукта.

Наружу каждый поставщик отдаёт одно и то же: `complete(...) → Reply`.
Никакой продуктовый код здесь не появляется — иначе переезд на российскую
модель снова стал бы переписыванием, от которого этот слой и защищает.

Как переключить (`config/settings*.py`):

    AI_PROVIDER = 'anthropic'      # по умолчанию; ещё 'openai', 'fake'
    AI_MODEL = 'claude-haiku-4-5'
    AI_PRICES = {'claude-haiku-4-5': (1.0, 0.1, 5.0)}  # $ за млн: вход, кэш, выход
    AI_REASONING_EFFORT = 'none'   # none/low/medium/high/xhigh/max (OpenAI)

Подставной поставщик для тестов:

    AI_PROVIDER = 'fake'
    AI_FAKE_REPLY = '{"rows": [...]}'   # или функция (profile, text) → str
"""
import contextlib
import contextvars
import functools
import json
import logging
import os
import time

from . import talk

# Повторы SDK (anthropic, openai) по умолчанию до 2 раз на вызов: каждый
# повтор оплачивается, а резерв денег считает ОДИН вызов. Помощник и платный
# эксперимент включают `no_retries()`; остальные функции ИИ пока как были
# (решение Макара 20.12.2026: «остальные функции сайта пока не меняй»).
_NO_RETRIES = contextvars.ContextVar('ai_no_retries', default=False)
# Уровень рассуждения на один блок вызовов вместо общего AI_REASONING_EFFORT:
# помощник поднимает его для проверки, спора и олимпиад (решение Макара
# 20.12.2026). Вне блока всё как было.
_EFFORT = contextvars.ContextVar('ai_reasoning_effort', default='')
# Ответ обычным текстом вместо JSON-объекта (22.12.2026): внутри JSON одинарный слэш LaTeX
# ломается, «\\frac» становится управляющим символом и «rac».
_PLAIN = contextvars.ContextVar('ai_plain_text', default=False)


@contextlib.contextmanager
def no_retries():
    """Внутри блока клиенты поставщиков создаются с `max_retries=0`."""
    token = _NO_RETRIES.set(True)
    try:
        yield
    finally:
        _NO_RETRIES.reset(token)


@contextlib.contextmanager
def reasoning(effort):
    """Внутри блока поставщики берут уровень рассуждения `effort`, а не AI_REASONING_EFFORT."""
    token = _EFFORT.set(effort or '')
    try:
        yield
    finally:
        _EFFORT.reset(token)


@contextlib.contextmanager
def plain_text():
    """Внутри блока поставщик отвечает обычным текстом: без схемы и без `response_format`."""
    token = _PLAIN.set(True)
    try:
        yield
    finally:
        _PLAIN.reset(token)


def reasoning_effort(settings):
    """Уровень рассуждения вызова: из `reasoning()`, иначе из настройки."""
    return _EFFORT.get() or getattr(settings, 'AI_REASONING_EFFORT', 'none')


def client_kwargs():
    """Доп. параметры клиента SDK: `max_retries=0` внутри `no_retries()`."""
    return {'max_retries': 0} if _NO_RETRIES.get() else {}


def image_pairs(images):
    """Картинки к вызову → [(MIME, байты)], в каком бы виде их ни передали.

    В слое два вида: `catalog/attachments.py` даёт словари
    `{media_type, data(base64)}` (так написано в `core.run`), а чат и
    обогащение — пары `(MIME, байты)`. Поставщик, ждавший пару, разбирал
    словарь как пару КЛЮЧЕЙ ('media_type', 'data'), признавал тип
    неподходящим и молча выбрасывал картинку — модель видела только хеш
    файла (найдено 19.12.2026 на проверке фото олимпиады через GLM).
    """
    import base64

    pairs = []
    for image in images or ():
        if isinstance(image, dict):
            data = image.get('data') or b''
            if isinstance(data, str):
                data = base64.b64decode(data)
            pairs.append((image.get('media_type') or '', data))
        else:
            content_type, data = image
            pairs.append((content_type, data))
    return pairs


class Reply(object):
    """Ответ поставщика: текст плюс счётчики токенов.

    ⚠️ `reasoning_tokens` — ЧАСТЬ `output_tokens`, а не добавка к ним.
    У моделей с рассуждением токены рассуждения тарифицируются как
    выходные и уже входят в `output_tokens`; отдельное поле нужно, чтобы
    понять, куда ушёл бюджет, а не чтобы посчитать деньги дважды.
    Поэтому `_cost` его НЕ прибавляет — см. problems/ai/core.py.

    ⚠️ `cost_usd` — стоимость вызова, НАЗВАННАЯ САМИМ ПОСТАВЩИКОМ, а не
    посчитанная нами по прайсу. Есть только у посредника, который её
    присылает (OpenRouter при `usage: {include: true}`); у остальных
    остаётся `None`. `None` и 0.0 здесь РАЗНОЕ: `None` — «поставщик не
    сказал, считай по прайсу», ноль — «вызов бесплатный». Слить их
    значило бы молча занижать жёсткий счётчик бюджета.
    """

    def __init__(self, text, input_tokens=0, output_tokens=0,
                 cache_write_tokens=0, cache_read_tokens=0,
                 reasoning_tokens=0, cost_usd=None):
        self.text = text
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.cache_write_tokens = cache_write_tokens
        self.cache_read_tokens = cache_read_tokens
        self.reasoning_tokens = reasoning_tokens
        self.cost_usd = cost_usd
        # Только у разговора потоком (`converse`): вызовы инструментов, рассуждение для
        # следующего круга, причина конца и признак «расход оценён, а не назван».
        self.tool_calls = []
        self.reasoning = ''
        self.finish = ''
        self.estimated = False


logger = logging.getLogger(__name__)


def log_cause(error):
    """Записать в журнал НАСТОЯЩУЮ причину отказа поставщика.

    ⚠️ ЗАЧЕМ (ревью 16.08, п. 7.5). Наружу поставщик отдаёт человеческий
    текст — репетитору код ошибки не говорит ничего. Но в журнал сервера
    попадал ТОТ ЖЕ текст, и причину приходилось искать руками: локально
    подбор падал из-за `urllib3` v2, несовместимой с LibreSSL системного
    Python 3.9, а в логе стояло «Сервис разбора запроса недоступен».
    Класс исключения и его сообщение теперь пишутся всегда.
    """
    logger.warning('Поставщик модели отказал: %s: %s',
                   type(error).__name__, error, exc_info=True)


class ProviderError(Exception):
    """Поставщик не смог ответить. Текст уже человеческий.

    ⚠️ У ОТКАЗА ЕСТЬ ВИД (`kind`) — сессия 7, фаза 7.4. Экран показывает
    репетитору не текст поставщика, а свой, зависящий от вида: «не настроен
    доступ» и «сервис не ответил» — это разные советы. Код ошибки
    (401/429/500) остаётся в журнале сервера и на экран не выходит: он
    ничего не говорит тому, кто собирает домашку.

    ⚠️ `original` — СЫРОЕ исключение поставщика (`openai.APIStatusError` и
    т.п.), НЕ печатается на экран репетитору (см. выше), но нужно журналу
    отказов боевого прогона (`pilot_enrich_v2.append_error_log`): именно в
    нём живут `status_code`/`body`/код провайдера. Разбор `run2-corpus-
    20260904` (04.09.2026) полтора часа отказов `400 code 1210` не смог
    разобрать ИМЕННО потому, что `ProviderError` терял их бесследно —
    `_fail()` заворачивал их в человеческий текст и выбрасывал оригинал.
    `None` — когда `ProviderError` создан напрямую, не через `_fail()`
    (например `FakeProvider`)."""

    def __init__(self, message, kind='other', original=None):
        super(ProviderError, self).__init__(message)
        self.kind = kind
        self.original = original


class BaseProvider(object):
    name = ''
    # Имя переменной окружения с ключом. Ключ НИКОГДА не берётся из
    # настроек и не попадает в репозиторий.
    key_env = ''

    def api_key(self):
        return os.environ.get(self.key_env, '').strip() if self.key_env else ''

    def is_available(self):
        raise NotImplementedError

    def unavailable_reason(self):
        raise NotImplementedError

    def complete(self, system_blocks, user_text, schema, model, max_tokens,
                 timeout=None, images=None):
        raise NotImplementedError


    def converse(self, messages, tools, model, max_tokens, effort='low', timeout=None,
                 opened=None):
        """Разговор потоком с инструментами. Куски описаны в `problems/ai/talk.py`."""
        raise ProviderError('Этот поставщик не умеет отвечать потоком.')

    #: Форматы, которые поставщики принимают картинкой.
    IMAGE_TYPES = ('image/png', 'image/jpeg', 'image/gif', 'image/webp')

    def _user_content(self, user_text, images):
        """Вход для `chat.completions`: строка без картинок, массив
        content-блоков — с ними. Формат `image_url` с `data:`-URL — тот
        же, что у OpenAI vision, Z.AI заявляет OpenAI-совместимость.
        Диагностический вызов Фазы 0 проверяет, читает ли модель это
        вообще (по `usage` — есть ли токены изображения)."""
        if not images:
            return user_text
        import base64

        content = [{'type': 'text', 'text': user_text}]
        for content_type, data in image_pairs(images):
            if content_type not in self.IMAGE_TYPES or not data:
                continue
            content.append({
                'type': 'image_url',
                'image_url': {'url': 'data:%s;base64,%s' % (
                    content_type, base64.b64encode(bytes(data)).decode('ascii'))},
            })
        if len(content) == 1:  # ни одна картинка не подошла
            return user_text
        return content

    #: Как поставщик называет предел длины ответа.
    LIMIT = 'max_tokens'
    #: Причины конца, означающие обрыв: Z.AI, OpenRouter, DeepSeek.
    BROKEN = ('network_error', 'error', 'insufficient_system_resource')

    def _chat_stream(self, messages, tools, model, max_tokens, extra, timeout, opened, **params):
        """Поток `chat.completions` с инструментами: общий для Z.AI, DeepSeek и OpenRouter.

        Различия поставщиков остаются в их `converse`: что положить в `extra` и в `params`.
        Рассуждение Z.AI и DeepSeek шлют в `reasoning_content`, OpenRouter — в `reasoning`.
        """
        import openai

        if tools:
            params['tools'] = tools
        client = _talk_client(openai.OpenAI, self.api_key(), self.BASE_URL)
        got, usage, stream = talk.Collector(), None, None
        try:
            stream = client.chat.completions.create(
                model=model, messages=messages, stream=True,
                extra_body=extra, timeout=timeout, **{self.LIMIT: max_tokens}, **params)
            if opened is not None:
                opened(stream)
            for n, part in enumerate(stream):
                if not n:
                    yield ('first', None)   # поставщик начал отвечать: по этому меряем ожидание
                usage = getattr(part, 'usage', None) or usage
                for choice in (getattr(part, 'choices', None) or [])[:1]:
                    got.finish = getattr(choice, 'finish_reason', None) or got.finish
                    delta = getattr(choice, 'delta', None)
                    thought = getattr(delta, 'reasoning_content', None) or getattr(delta, 'reasoning', None)
                    if thought:
                        got.reasoning.append(thought)
                        yield ('think', thought)
                    for call in getattr(delta, 'tool_calls', None) or []:
                        fn = getattr(call, 'function', None)
                        got.call(getattr(call, 'index', 0) or 0, getattr(call, 'id', None),
                                 getattr(fn, 'name', None), getattr(fn, 'arguments', None))
                    text = getattr(delta, 'content', None)
                    if text:
                        got.text.append(text)
                        yield ('text', text)
        except openai.RateLimitError as error:
            raise self._fail(error, 'Сервис ИИ сейчас перегружен. Попробуй через минуту.', kind='limit')
        except openai.APIStatusError as error:
            raise self._fail(error, 'Сервис ИИ вернул ошибку (%s).' % error.status_code,
                             kind='no_key' if error.status_code in (401, 403) else 'refused')
        except Exception as error:  # сеть, таймаут, закрытое соединение
            raise self._fail(error, 'Связь с сервисом ИИ оборвалась.')
        finally:
            if stream is not None and hasattr(stream, 'close'):
                stream.close()      # здесь, в потоке чтения: см. talk.hang_up
        if got.finish in self.BROKEN:
            raise ProviderError('Связь с сервисом ИИ оборвалась.')
        reply = self._reply_from(_Usage(usage))
        if usage is None:
            reply.estimated = True
            reply.input_tokens = talk.tokens(talk.chars_of(messages, tools))
            reply.output_tokens = talk.tokens(got.chars())
        yield ('end', got.fill(reply))

    def _fail(self, error, text, kind='other'):
        """Записать причину в журнал и вернуть человеческий отказ.

        ⚠️ ОДНА ТОЧКА НА ВСЕ ВЕТКИ. Раньше каждая ветка `except` собирала
        свой `ProviderError`, а настоящее исключение выбрасывалось молча:
        в журнале оставался тот же текст, что видел репетитор. Локально
        это стоило часа поисков — падала `urllib3` v2 на LibreSSL, а лог
        сообщал «Сервис разбора запроса недоступен».

        `original=error` — та же причина, что уходит и в `log_cause`, но
        сохранённая НА объекте, а не только в логгере: журналу отказов
        боевого прогона (Фаза 1, 04.09.2026) нужен `status_code`/`body`
        оригинального исключения, а не человеческий текст `text`.
        """
        log_cause(error)
        return ProviderError(text, kind=kind, original=error)

class AnthropicProvider(BaseProvider):
    name = 'anthropic'
    key_env = 'ANTHROPIC_API_KEY'
    EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')

    def is_available(self):
        if not self.api_key():
            return False
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True

    def unavailable_reason(self):
        if not self.api_key():
            return ('Работа с моделью выключена: не задан ключ '
                    'ANTHROPIC_API_KEY. Всё остальное работает как обычно — '
                    'соберите домашку вручную, поиск и фильтры на месте.')
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return ('Работа с моделью выключена: на этом сервере не '
                    'установлена библиотека anthropic. Соберите домашку '
                    'вручную.')
        return ''

    def complete(self, system_blocks, user_text, schema, model, max_tokens,
                 timeout=None, images=None):
        """⚠️ КЭШИРУЕТСЯ ТОЛЬКО ПЕРВЫЙ БЛОК — неизменное ядро.

        Пометка стоит на нём, потому что скидка даётся на ПРЕФИКС запроса:
        всё до отметки включительно. Поставить её на профиль значило бы
        кэшировать и ядро, и профиль — а профиль правится куда чаще, и
        каждая его правка обнуляла бы кэш целиком.
        """
        import anthropic

        system = []
        for number, text in enumerate(system_blocks):
            block = {'type': 'text', 'text': text}
            if number == 0:
                block['cache_control'] = {'type': 'ephemeral'}
            system.append(block)

        # Файлы (фото решения, PDF) — блоками ПЕРЕД текстом; текст один.
        content = user_text
        if images:
            content = []
            import base64

            for media_type, data in image_pairs(images):
                kind = 'document' if media_type == 'application/pdf' else 'image'
                content.append({'type': kind, 'source': {
                    'type': 'base64', 'media_type': media_type,
                    'data': base64.b64encode(bytes(data)).decode('ascii')}})
            content.append({'type': 'text', 'text': user_text})

        output = {} if _PLAIN.get() else {'format': {'type': 'json_schema', 'schema': schema}}
        # Уровень рассуждения шлём только по явной просьбе (`reasoning()`): Haiku 4.5 на это поле отвечает 400.
        if _EFFORT.get() in self.EFFORTS and not model.startswith('claude-haiku-4'):
            output['effort'] = _EFFORT.get()
        client = anthropic.Anthropic(api_key=self.api_key(), **client_kwargs())
        try:
            response = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{'role': 'user', 'content': content}],
                timeout=timeout,
                **({'output_config': output} if output else {}),
            )
        except anthropic.APITimeoutError as error:
            # Потолок времени (ADR 0079): ученику — что делать, а не «сеть».
            # Ветка стоит ПЕРЕД APIConnectionError: таймаут — его подкласс.
            raise self._fail(
                error,
                'Ответ занял больше %s секунд и прерван. Попробуйте '
                'отправить ещё раз.' % (int(timeout) if timeout else 'положенных'))
        except anthropic.APIConnectionError as error:
            raise self._fail(
                error,
                'Не удалось связаться с сервисом разбора запроса. Проверьте '
                'сеть или соберите домашку вручную.')
        except anthropic.RateLimitError as error:
            raise self._fail(
                error,
                'Сервис разбора сейчас перегружен. Попробуйте через минуту '
                'или соберите домашку вручную.')
        except anthropic.APIStatusError as error:
            # 401/403 — ключ не принят: это «не настроен доступ», а не
            # «сервис молчит», и совет репетитору другой.
            kind = 'no_key' if error.status_code in (401, 403) else 'other'
            raise self._fail(
                error,
                'Сервис разбора вернул ошибку (%s).' % error.status_code,
                kind=kind)
        except Exception as error:
            # Библиотека может кинуть что угодно своё. Белого экрана у
            # репетитора быть не должно ни при какой ошибке.
            raise self._fail(
                error,
                'Сервис разбора запроса недоступен. Соберите домашку '
                'вручную.')

        if getattr(response, 'stop_reason', None) == 'refusal':
            raise ProviderError('Сервис ИИ отказался отвечать на этот запрос.', kind='refused')
        usage = response.usage
        return Reply(
            text=''.join(block.text for block in response.content
                         if block.type == 'text'),
            input_tokens=getattr(usage, 'input_tokens', 0) or 0,
            output_tokens=getattr(usage, 'output_tokens', 0) or 0,
            cache_write_tokens=getattr(
                usage, 'cache_creation_input_tokens', 0) or 0,
            cache_read_tokens=getattr(usage, 'cache_read_input_tokens', 0) or 0,
        )


    def converse(self, messages, tools, model, max_tokens, effort='low', timeout=None, opened=None):
        """Поток с инструментами: перевод формата в `claude_talk.py`. Рассуждение у 5.x не выключается: `none` это `low`."""
        import anthropic

        from . import claude_talk

        system, said, specs, choice = claude_talk.request(messages, tools)
        params = {'tools': specs, 'tool_choice': choice} if specs else {}
        if system:
            params['system'] = system
        got, usage, stream = talk.Collector(), {}, None
        try:
            stream = _claude_client(anthropic.Anthropic, self.api_key()).beta.messages.create(
                model=model, max_tokens=max_tokens, messages=said, stream=True, timeout=timeout, betas=claude_talk.BETAS,
                cache_control={'type': 'ephemeral'},
                thinking={'type': 'adaptive', 'block_binding': {'prefix_mismatch_behavior': 'drop_block'}},
                output_config={'effort': effort if effort in claude_talk.EFFORTS else 'low'}, **params)
            if opened is not None:
                opened(stream)
            yield from claude_talk.read(stream, got, usage)
        except anthropic.RateLimitError as error:
            raise self._fail(error, 'Сервис ИИ сейчас перегружен. Попробуй через минуту.', kind='limit')
        except anthropic.APIStatusError as error:
            raise self._fail(error, 'Сервис ИИ вернул ошибку (%s).' % error.status_code,
                             kind='no_key' if error.status_code in (401, 403) else 'refused')
        except Exception as error:  # сеть, таймаут, закрытое соединение
            raise self._fail(error, 'Связь с сервисом ИИ оборвалась.')
        finally:
            if stream is not None:
                stream.close()      # здесь, в потоке чтения: см. talk.hang_up
        if not got.finish or got.finish in self.BROKEN:
            raise ProviderError('Связь с сервисом ИИ оборвалась.')
        reply = Reply('', **(usage or claude_talk.estimate(messages, tools, got)))
        reply.estimated = not usage
        yield ('end', got.fill(reply))


class OpenAIProvider(BaseProvider):
    """GPT через OpenAI Responses API. Тот же контракт, что у Anthropic.

    ⚠️ ВХОДНЫЕ И КЭШИРОВАННЫЕ ТОКЕНЫ РАЗВОДЯТСЯ ЗДЕСЬ. У OpenAI
    `usage.input_tokens` — ПОЛНЫЙ вход, и прочитанное из кэша сидит
    ВНУТРИ него (`input_tokens_details.cached_tokens` — подмножество).
    У Anthropic наоборот: `input_tokens` и `cache_read_input_tokens`
    не пересекаются, и `_cost` считает их сложением. Отдай мы сюда
    сырые числа OpenAI — кэшированная часть посчиталась бы дважды.
    Поэтому наружу отдаём НЕПЕРЕСЕКАЮЩИЕСЯ значения: свежий вход и
    отдельно кэш. Сумма (вход + кэш) сходится с полным входом OpenAI.
    """

    name = 'openai'
    key_env = 'OPENAI_API_KEY'

    # Минимальная длина префикса, с которой у GPT-5.6 вообще включается
    # кэш. Ядро короче — скидки не будет ни при каких условиях, и это
    # надо увидеть в журнале, а не гадать по нулям в отчёте.
    CACHE_MIN_TOKENS = 1024
    # Грубая оценка «символов на токен» для предупреждения выше. Точный
    # счёт требует токенизатора модели; для проверки «явно короче тысячи»
    # хватает и оценки, а ошибиться она может только в сторону запаса.
    CHARS_PER_TOKEN = 4

    def is_available(self):
        if not self.api_key():
            return False
        try:
            import openai  # noqa: F401
        except ImportError:
            return False
        return True

    def unavailable_reason(self):
        if not self.api_key():
            return ('Работа с моделью выключена: не задан ключ '
                    'OPENAI_API_KEY. Всё остальное работает как обычно — '
                    'соберите домашку вручную, поиск и фильтры на месте.')
        try:
            import openai  # noqa: F401
        except ImportError:
            return ('Работа с моделью выключена: на этом сервере не '
                    'установлена библиотека openai. Соберите домашку '
                    'вручную.')
        return ''

    def _warn_if_cache_too_short(self, system_blocks):
        """Кэш у GPT-5.6 берётся от префикса длиной от 1024 токенов.

        Ядро короче — кэш не включится вовсе, и нули в отчёте будут
        означать «слишком короткое ядро», а не «кэш не сработал».
        Различить эти два случая постфактум нельзя, поэтому предупреждаем
        сразу.
        """
        core = system_blocks[0] if system_blocks else ''
        approx = len(core) // self.CHARS_PER_TOKEN
        if approx < self.CACHE_MIN_TOKENS:
            logger.warning(
                'Ядро промпта короче %d токенов (оценка: %d) — кэш префикса '
                'у GPT-5.6 не включится, скидки не будет.',
                self.CACHE_MIN_TOKENS, approx)

    def complete(self, system_blocks, user_text, schema, model, max_tokens,
                 timeout=None, images=None):
        """⚠️ СХЕМА СТРОГАЯ (`strict: true`) — иначе ответ не принимается.

        Всё, что модель написала мимо схемы, отбрасывается на стороне
        поставщика: разбирать «почти JSON» на прогоне в 41 307 задач
        некому. Кэш префикса у OpenAI автоматический, помечать блок,
        как у Anthropic, не нужно — достаточно неизменного начала.

        `images` — необязательный список пар `(MIME-тип, байты)`: картинки
        САМОЙ ЗАДАЧИ из `ProblemFigure.image_data`. Уходят они через этот
        же слой и по тому же правилу «наружу только содержимое задачи»
        (problems/ai/CLAUDE.md): картинка условия — часть условия, поля
        профиля пользователя сюда не попадают и попасть не могут.
        Без картинок вход остаётся ПРОСТОЙ СТРОКОЙ — ровно тем же, что
        уходило до этой правки, чтобы кэш префикса не сломался.
        """
        import openai

        from django.conf import settings

        self._warn_if_cache_too_short(system_blocks)

        effort = reasoning_effort(settings)

        client = openai.OpenAI(api_key=self.api_key(), **client_kwargs())
        try:
            response = client.responses.create(
                model=model,
                max_output_tokens=max_tokens,
                instructions='\n\n'.join(system_blocks),
                input=self._input_payload(user_text, images),
                reasoning={'effort': effort},
                timeout=timeout,
                **({} if _PLAIN.get() else {'text': {'format': {
                    'type': 'json_schema', 'name': 'reply', 'strict': True, 'schema': schema}}}),
            )
        except openai.APIConnectionError as error:
            raise self._fail(
                error,
                'Не удалось связаться с сервисом разбора запроса. Проверьте '
                'сеть или соберите домашку вручную.')
        except openai.RateLimitError as error:
            raise self._fail(
                error,
                'Сервис разбора сейчас перегружен. Попробуйте через минуту '
                'или соберите домашку вручную.',
                kind='limit')
        except openai.APIStatusError as error:
            # 401/403 — ключ не принят: это «не настроен доступ», а не
            # «сервис молчит», и совет репетитору другой.
            kind = 'no_key' if error.status_code in (401, 403) else 'other'
            raise self._fail(
                error,
                'Сервис разбора вернул ошибку (%s).' % error.status_code,
                kind=kind)
        except Exception as error:
            raise self._fail(
                error,
                'Сервис разбора запроса недоступен. Соберите домашку '
                'вручную.')

        return self._reply_from(response)

    #: Форматы, которые Responses API принимает как `input_image`.
    #: `image/bmp` в список не входит — в банке такая картинка одна.
    IMAGE_TYPES = ('image/png', 'image/jpeg', 'image/gif', 'image/webp')

    def _input_payload(self, user_text, images):
        """Вход для Responses API: строка без картинок, список блоков — с
        ними.

        Картинка уходит как `data:`-URL внутри запроса, а не ссылкой:
        байты лежат в базе (`ProblemFigure.image_data`), файла на диске
        нет, и внешний адрес источника мог давно протухнуть.
        """
        if not images:
            return user_text
        import base64

        content = [{'type': 'input_text', 'text': user_text}]
        for content_type, data in image_pairs(images):
            if content_type not in self.IMAGE_TYPES or not data:
                continue
            content.append({
                'type': 'input_image',
                'image_url': 'data:%s;base64,%s' % (
                    content_type, base64.b64encode(bytes(data)).decode('ascii')),
            })
        if len(content) == 1:  # ни одна картинка не подошла
            return user_text
        return [{'role': 'user', 'content': content}]

    def _reply_from(self, response):
        """Разбор ответа: текст плюс четыре счётчика токенов."""
        usage = getattr(response, 'usage', None)
        total_input = _num(usage, 'input_tokens')
        output = _num(usage, 'output_tokens')

        in_details = getattr(usage, 'input_tokens_details', None)
        cache_read = _num(in_details, 'cached_tokens')
        cache_write = _num(in_details, 'cache_write_tokens')

        out_details = getattr(usage, 'output_tokens_details', None)
        reasoning = _num(out_details, 'reasoning_tokens')

        return Reply(
            text=_output_text(response),
            # Кэш вычитается из входа — см. докстринг класса.
            input_tokens=max(total_input - cache_read, 0),
            output_tokens=output,
            cache_write_tokens=cache_write,
            cache_read_tokens=cache_read,
            reasoning_tokens=reasoning,
        )


def _num(holder, name):
    """Число из поля SDK: и объект, и словарь, и отсутствие поля."""
    if holder is None:
        return 0
    if isinstance(holder, dict):
        value = holder.get(name)
    else:
        value = getattr(holder, name, None)
    return int(value or 0)


def _output_text(response):
    """Текст ответа: `output_text` у SDK, иначе сборка из блоков."""
    text = getattr(response, 'output_text', None)
    if text:
        return text
    parts = []
    for item in getattr(response, 'output', None) or []:
        for block in getattr(item, 'content', None) or []:
            piece = getattr(block, 'text', None)
            if piece:
                parts.append(piece)
    return ''.join(parts)


class _Usage(object):
    """Обёртка, чтобы `GLMProvider._reply_from` прочитал расход из куска потока."""

    choices = ()

    def __init__(self, usage):
        self.usage = usage


@functools.lru_cache(maxsize=2)
def _claude_client(factory, key):
    """Один клиент на процесс, без повторов SDK: резерв денег рассчитан ровно на один вызов."""
    return factory(api_key=key, max_retries=0)


@functools.lru_cache(maxsize=4)
def _talk_client(factory, key, base_url):
    """Один клиент на процесс: круги одной реплики идут по открытому соединению, а не здороваются заново.

    Обычные 5 секунд простоя мало: между кругами работают поиск и страницы. Без повторов SDK: резерв
    денег рассчитан ровно на один вызов.
    """
    import httpx2
    import openai

    return factory(api_key=key, base_url=base_url, max_retries=0, http_client=openai.DefaultHttpxClient(
        limits=httpx2.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=45)))


class GLMProvider(BaseProvider):
    """GLM (Z.AI) через OpenAI-совместимый `chat.completions` эндпоинт.

    ⚠️ НЕ ТОТ ЖЕ КОНТРАКТ, ЧТО У OpenAIProvider — три отличия документации
    Z.AI (проверено обращением к их `docs.z.ai`, сентябрь 2026):
    1. Эндпоинт `client.chat.completions.create`, а не Responses API —
       у Z.AI своей Responses-совместимой версии нет.
    2. `response_format` принимает только `text`/`json_object` —
       `json_schema` и `strict` НЕ поддерживаются вовсе. Схема поэтому
       уходит ТЕКСТОМ внутри системного сообщения (см. `_schema_instruction`),
       а не отдельным параметром API, и соответствие ей проверяется на
       нашей стороне уже ПОСЛЕ ответа — гарантии поставщика здесь нет,
       это и есть предмет замера «доля ответов, прошедших схему».
    3. Рассуждение переключается `thinking.type` (`enabled`/`disabled`) +
       `reasoning_effort`, а не одним полем `reasoning.effort`, как у
       OpenAI.
    """

    name = 'glm'
    key_env = 'GLM_API_KEY'
    BASE_URL = 'https://api.z.ai/api/paas/v4/'
    #: У этих моделей рассуждение выключается (docs.z.ai, thinking-mode, 27.12.2026).
    CAN_SKIP_THINKING = ('glm-4.7', 'glm-5.1', 'glm-5.2')

    def is_available(self):
        if not self.api_key():
            return False
        try:
            import openai  # noqa: F401
        except ImportError:
            return False
        return True

    def unavailable_reason(self):
        if not self.api_key():
            return ('Работа с моделью выключена: не задан ключ '
                    'GLM_API_KEY. Всё остальное работает как обычно — '
                    'соберите домашку вручную, поиск и фильтры на месте.')
        try:
            import openai  # noqa: F401
        except ImportError:
            return ('Работа с моделью выключена: на этом сервере не '
                    'установлена библиотека openai. Соберите домашку '
                    'вручную.')
        return ''

    def _schema_instruction(self, schema):
        return ('\n\nОТВЕЧАЙ РОВНО ОДНИМ JSON-ОБЪЕКТОМ, СТРОГО '
                'СООТВЕТСТВУЮЩИМ ЭТОЙ JSON-СХЕМЕ (никакого текста ни до, '
                'ни после, никакого markdown-обрамления ```):\n%s'
                % json.dumps(schema, ensure_ascii=False))

    def complete(self, system_blocks, user_text, schema, model, max_tokens,
                 timeout=None, images=None):
        import openai

        from django.conf import settings

        effort = reasoning_effort(settings)
        plain = _PLAIN.get()
        instructions = '\n\n'.join(system_blocks) + (
            '' if plain else self._schema_instruction(schema))

        # ⚠️ GLM-5.3-Flash ВСЕГДА рассуждает — `thinking.type: disabled`
        # отклоняется API кодом 1210 («This model always engages in
        # thinking and cannot be disabled; please use low, high, or max»).
        # `low` — ближайший доступный заменитель «выключено», а не выбор
        # по вкусу; сравнение с моделями, где reasoning=none реален,
        # честно только с пометкой об этом отличии.
        extra_body = {'thinking': {'type': 'enabled'}}
        extra_body['reasoning_effort'] = effort if effort in (
            'low', 'high', 'max') else 'low'
        # GLM-4.6V умеет отвечать сразу. Только по явной просьбе (`reasoning('none')`):
        # общая настройка `AI_REASONING_EFFORT` поведение прежних вызовов не меняет.
        if _EFFORT.get() == 'none' and model.startswith('glm-4.6v'):
            extra_body = {'thinking': {'type': 'disabled'}}

        client = openai.OpenAI(api_key=self.api_key(), base_url=self.BASE_URL,
                               **client_kwargs())
        try:
            response = client.chat.completions.create(
                model=model,
                max_tokens=max_tokens,
                messages=[
                    {'role': 'system', 'content': instructions},
                    {'role': 'user', 'content': self._user_content(user_text, images)},
                ],
                extra_body=extra_body,
                timeout=timeout,
                **({} if plain else {'response_format': {'type': 'json_object'}}),
            )
        except openai.APIConnectionError as error:
            raise self._fail(
                error,
                'Не удалось связаться с сервисом разбора запроса. Проверьте '
                'сеть или соберите домашку вручную.')
        except openai.RateLimitError as error:
            raise self._fail(
                error,
                'Сервис разбора сейчас перегружен. Попробуйте через минуту '
                'или соберите домашку вручную.',
                kind='limit')
        except openai.APIStatusError as error:
            kind = 'no_key' if error.status_code in (401, 403) else 'other'
            raise self._fail(
                error,
                'Сервис разбора вернул ошибку (%s).' % error.status_code,
                kind=kind)
        except Exception as error:
            raise self._fail(
                error,
                'Сервис разбора запроса недоступен. Соберите домашку '
                'вручную.')

        return self._reply_from(response)

    def converse(self, messages, tools, model, max_tokens, effort='low', timeout=None,
                 opened=None):
        """Поток с инструментами. Контракт Z.AI проверен по документации 22.12.2026.

        `tool_choice` бывает только auto, рассуждение выключается только у `CAN_SKIP_THINKING`
        (`effort='none'`; у 5.3 и 5.4 такой запрос был бы отказом), аргументы инструментов приходят
        кусками и склеиваются по `index`. В каком куске придёт `usage`, документация
        не говорит: берём из любого, а если его нет вовсе, оцениваем по длине и помечаем.
        """
        if effort == 'none' and model.startswith(self.CAN_SKIP_THINKING):
            extra = {'thinking': {'type': 'disabled'}}
        else:
            extra = {'thinking': {'type': 'enabled'},
                     'reasoning_effort': effort if effort in ('low', 'high', 'max') else 'low'}
        if tools:
            extra['tool_stream'] = True
        yield from self._chat_stream(messages, tools, model, max_tokens, extra, timeout, opened)

    def _reply_from(self, response):
        """Разбор ответа: `prompt_tokens_details.cached_tokens` — то же
        разведение «свежий вход / кэш», что у OpenAI (см. докстринг
        `OpenAIProvider`) — Z.AI считает `prompt_tokens` ПОЛНЫМ входом,
        кэш сидит внутри него.

        ⚠️ `reasoning_tokens` — БАГ ДО Фазы 6 (2026-09-04): это поле
        никогда не читалось вовсе, и `Reply.reasoning_tokens` тихо был 0 на
        КАЖДОМ вызове GLM, независимо от реального уровня рассуждения —
        смок-тест Фазы 6 (задачи 1/13/57130/57144/57149, `effort='high'`)
        первым это заметил. Схема поля у Z.AI СВОЯ: `completion_tokens_
        details.reasoning_tokens`, а не `output_tokens_details`, как у
        OpenAI Responses API (см. `OpenAIProvider._reply_from`) — проверено
        живым вызовом `chat.completions.create`."""
        usage = getattr(response, 'usage', None)
        total_input = _num(usage, 'prompt_tokens')
        output = _num(usage, 'completion_tokens')

        details = getattr(usage, 'prompt_tokens_details', None)
        cache_read = _num(details, 'cached_tokens')

        out_details = getattr(usage, 'completion_tokens_details', None)
        reasoning = _num(out_details, 'reasoning_tokens')

        text = ''
        choices = getattr(response, 'choices', None) or []
        if choices:
            message = getattr(choices[0], 'message', None)
            text = getattr(message, 'content', None) or ''

        return Reply(
            text=text,
            input_tokens=max(total_input - cache_read, 0),
            output_tokens=output,
            cache_read_tokens=cache_read,
            reasoning_tokens=reasoning,
        )


class DeepSeekProvider(BaseProvider):
    """DeepSeek через OpenAI-совместимый `chat.completions`.

    Заведён 10.09.2026 для офлайн-замера LLM-слоя над поиском: DeepSeek
    работает вторым судьёй разметки пула. К каталогу не подключён.

    Отдельный класс, а не `GLMProvider` с другим `BASE_URL`, по одной
    твёрдой причине: GLM обязан слать `thinking` и `reasoning_effort`
    (без них Z.AI отвечает 400 code 1210), а DeepSeek живёт и без них,
    зато сам рассуждает по умолчанию. Общий класс означал бы ветвление по
    адресу внутри — то самое «поставщик знает, кто он», ради устранения
    которого этот слой и существует. Общим остаётся только чтение потока
    (`BaseProvider._chat_stream`).

    ⚠️ СХЕМА ПОЛЯ КЭША У DEEPSEEK СВОЯ: `usage.prompt_cache_hit_tokens`,
    а не `usage.prompt_tokens_details.cached_tokens`, как у OpenAI и Z.AI.
    Прочитать чужое имя значило бы получить тихий ноль в кэше — ровно тот
    баг, который у GLM прожил до Фазы 6 сессии run2 и стоил неверной сметы.
    `prompt_tokens` при этом ПОЛНЫЙ вход, попадание кэша внутри него.
    """

    name = 'deepseek'
    key_env = 'DEEPSEEK_API_KEY'
    BASE_URL = 'https://api.deepseek.com'

    def is_available(self):
        if not self.api_key():
            return False
        try:
            import openai  # noqa: F401
        except ImportError:
            return False
        return True

    def unavailable_reason(self):
        if not self.api_key():
            return ('Работа с моделью выключена: не задан ключ '
                    'DEEPSEEK_API_KEY.')
        try:
            import openai  # noqa: F401
        except ImportError:
            return ('Работа с моделью выключена: не установлена '
                    'библиотека openai.')
        return ''

    def _schema_instruction(self, schema):
        """Схема — текстом: `json_schema` DeepSeek не поддерживает, только
        `json_object`. Соответствие проверяется на нашей стороне после
        ответа, как и у `GLMProvider`."""
        return ('\n\nОТВЕЧАЙ РОВНО ОДНИМ JSON-ОБЪЕКТОМ, СТРОГО '
                'СООТВЕТСТВУЮЩИМ ЭТОЙ JSON-СХЕМЕ (никакого текста ни до, '
                'ни после, никакого markdown-обрамления ```):\n%s'
                % json.dumps(schema, ensure_ascii=False))

    def complete(self, system_blocks, user_text, schema, model, max_tokens,
                 timeout=None, images=None):
        """⚠️ УРОВЕНЬ РАССУЖДЕНИЯ ЗДЕСЬ РЕШАЕТ ДЕНЬГИ, А НЕ ВКУС.

        DeepSeek V4 Pro по умолчанию рассуждает, и рассуждение
        тарифицируется как выход. Замер на живой пачке из 25 карточек
        (10.09.2026): с рассуждением выход 5 902 токена, без него 359.
        На полном прогоне судьи это $10,45 против $4,25, то есть разница
        между «не помещается в потолок $4,50» и «помещается».

        Значение берётся из `AI_REASONING_EFFORT` — той же настройки, что
        у OpenAI и Z.AI. Своего умолчания здесь нет намеренно: три
        поставщика с тремя разными уровнями рассуждения сравнивать нельзя.
        """
        import openai

        from django.conf import settings

        effort = reasoning_effort(settings)
        plain = _PLAIN.get()
        instructions = '\n\n'.join(system_blocks) + ('' if plain else self._schema_instruction(schema))
        client = openai.OpenAI(api_key=self.api_key(), base_url=self.BASE_URL,
                               **client_kwargs())
        try:
            response = client.chat.completions.create(
                model=model,
                max_tokens=max_tokens,
                messages=[
                    {'role': 'system', 'content': instructions},
                    {'role': 'user', 'content': self._user_content(user_text, images)},
                ],
                extra_body={'reasoning_effort': effort},
                timeout=timeout,
                **({} if plain else {'response_format': {'type': 'json_object'}}),
            )
        except openai.APIConnectionError as error:
            raise self._fail(error, 'DeepSeek не ответил.')
        except openai.RateLimitError as error:
            raise self._fail(error, 'DeepSeek ограничил частоту запросов.',
                             kind='limit')
        except openai.APIStatusError as error:
            kind = 'no_key' if error.status_code in (401, 403) else 'other'
            raise self._fail(error, 'DeepSeek вернул ошибку (%s).'
                             % error.status_code, kind=kind)
        except Exception as error:
            raise self._fail(error, 'Вызов DeepSeek не удался.')

        return self._reply_from(response)

    def converse(self, messages, tools, model, max_tokens, effort='low', timeout=None,
                 opened=None):
        """Поток с инструментами. Контракт сверен по api-docs.deepseek.com 27.12.2026, вживую — нет.

        `effort='none'` выключает рассуждение. Включённое вместе с инструментами требует вернуть
        `reasoning_content` ВСЕХ прошлых ответов модели, иначе 400. Прошлые реплики ученику мы
        храним без рассуждения, поэтому у них поле пустое: примет ли его DeepSeek, документация
        не говорит, проверить первым живым вызовом со второй репликой.
        """
        if effort == 'none':
            extra = {'thinking': {'type': 'disabled'}}
        else:
            extra = {'thinking': {'type': 'enabled'},
                     'reasoning_effort': effort if effort in ('low', 'high', 'max') else 'low'}
            if tools:
                messages = [dict(m, reasoning_content=m.get('reasoning_content') or '')
                            if m.get('role') == 'assistant' else m for m in messages]
        yield from self._chat_stream(messages, tools, model, max_tokens, extra, timeout, opened,
                                     stream_options={'include_usage': True})

    def _reply_from(self, response):
        usage = getattr(response, 'usage', None)
        total_input = _num(usage, 'prompt_tokens')
        output = _num(usage, 'completion_tokens')
        cache_read = _num(usage, 'prompt_cache_hit_tokens')
        reasoning = _num(getattr(usage, 'completion_tokens_details', None),
                         'reasoning_tokens')

        text = ''
        choices = getattr(response, 'choices', None) or []
        if choices:
            message = getattr(choices[0], 'message', None)
            text = getattr(message, 'content', None) or ''

        return Reply(
            text=text,
            input_tokens=max(total_input - cache_read, 0),
            output_tokens=output,
            cache_read_tokens=cache_read,
            reasoning_tokens=reasoning,
        )


class OpenRouterProvider(BaseProvider):
    """OpenRouter — посредник: один ключ, много чужих моделей.

    Заведён 09.09.2026 для офлайн-замера LLM-слоя над поиском. К каталогу
    НЕ подключён и в `AI_PROVIDER` по умолчанию не ставится.

    Три отличия от соседей по файлу, каждое — причина существования
    отдельного класса, а не параметра у `GLMProvider`:

    1. МОДЕЛЬ — ПАРАМЕТР ВЫЗОВА, И ЭТО ЗДЕСЬ ГЛАВНОЕ. У остальных
       поставщиков модель тоже приходит аргументом, но ключ привязан к
       одному семейству. Здесь один `OPENROUTER_API_KEY` открывает и
       GLM, и Claude, и GPT, и DeepSeek — ради этого замер и ведётся
       через посредника, иначе сравнение семи моделей означало бы семь
       ключей и семь веток кода.

    2. СТОИМОСТЬ ПРИСЫЛАЕТ САМ ПОСРЕДНИК — но только если её попросить:
       `extra_body={'usage': {'include': True}}`. Без этого поля
       `usage.cost` в ответе просто нет, и жёсткий счётчик бюджета
       пришлось бы вести по прайсу, то есть по нашей копии чужих цен.
       Копия устаревает молча; названная поставщиком цена — нет.

    3. `reasoning_tokens` лежит в `completion_tokens_details`, как у Z.AI,
       а НЕ в `output_tokens_details`, как у OpenAI Responses API:
       эндпоинт здесь `chat.completions`, а не Responses.

    Повторов вызова здесь НЕТ намеренно. Ни один поставщик в этом файле
    не повторяет запрос сам, и `core.run()` тоже: повтор с паузой и
    журнал отказов живут снаружи, в вызывающем коде (для замера — в
    `reports/llm_search_eval/orclient.py`). Один поставщик из пяти,
    который втихую ретраит, — это разное поведение при одинаковом
    контракте, и находится такое обычно по счёту.
    """

    name = 'openrouter'
    key_env = 'OPENROUTER_API_KEY'
    BASE_URL = 'https://openrouter.ai/api/v1'

    def is_available(self):
        if not self.api_key():
            return False
        try:
            import openai  # noqa: F401
        except ImportError:
            return False
        return True

    def unavailable_reason(self):
        if not self.api_key():
            return ('Работа с моделью выключена: не задан ключ '
                    'OPENROUTER_API_KEY.')
        try:
            import openai  # noqa: F401
        except ImportError:
            return ('Работа с моделью выключена: не установлена '
                    'библиотека openai.')
        return ''

    def _schema_instruction(self, schema):
        """Схема — текстом в системном сообщении, а не параметром API.

        У посредника за одним адресом стоят модели разных семейств, и
        `json_schema`+`strict` поддерживают не все. Единственный формат,
        который принимают все семь моделей замера, — `json_object`;
        соответствие схеме поэтому проверяется на нашей стороне после
        ответа. Ровно как у `GLMProvider`, и по той же причине.
        """
        return ('\n\nОТВЕЧАЙ РОВНО ОДНИМ JSON-ОБЪЕКТОМ, СТРОГО '
                'СООТВЕТСТВУЮЩИМ ЭТОЙ JSON-СХЕМЕ (никакого текста ни до, '
                'ни после, никакого markdown-обрамления ```):\n%s'
                % json.dumps(schema, ensure_ascii=False))

    def complete(self, system_blocks, user_text, schema, model, max_tokens,
                 timeout=None, images=None):
        import openai

        plain = _PLAIN.get()
        instructions = '\n\n'.join(system_blocks) + ('' if plain else self._schema_instruction(schema))
        extra = {'usage': {'include': True}}
        if _EFFORT.get():       # только по явной просьбе: прежние замеры шли с умолчанием модели
            extra['reasoning'] = {'effort': _EFFORT.get()}
        client = openai.OpenAI(api_key=self.api_key(), base_url=self.BASE_URL,
                               **client_kwargs())
        try:
            response = client.chat.completions.create(
                model=model,
                max_tokens=max_tokens,
                messages=[
                    {'role': 'system', 'content': instructions},
                    {'role': 'user', 'content': self._user_content(user_text, images)},
                ],
                extra_body=extra,
                timeout=timeout,
                **({} if plain else {'response_format': {'type': 'json_object'}}),
            )
        except openai.APIConnectionError as error:
            raise self._fail(error, 'Посредник OpenRouter не ответил.')
        except openai.RateLimitError as error:
            raise self._fail(error, 'OpenRouter ограничил частоту запросов.',
                             kind='limit')
        except openai.APIStatusError as error:
            kind = 'no_key' if error.status_code in (401, 403) else 'other'
            raise self._fail(error, 'OpenRouter вернул ошибку (%s).'
                             % error.status_code, kind=kind)
        except Exception as error:
            raise self._fail(error, 'Вызов через OpenRouter не удался.')

        return self._reply_from(response)

    def converse(self, messages, tools, model, max_tokens, effort='low', timeout=None,
                 opened=None):
        """Поток с инструментами. Контракт сверен по openrouter.ai/docs 27.12.2026, вживую — нет.

        `reasoning_content` в прошлых сообщениях посредник понимает как `reasoning`. Не всякая
        модель разрешает выключить рассуждение: тогда `effort='none'` вернётся отказом.
        Деньги считает `core._cost` по `AI_PRICES`; цена посредника лежит в `Reply.cost_usd`.
        """
        extra = {'usage': {'include': True},
                 'reasoning': {'enabled': False} if effort == 'none' else {'effort': effort}}
        yield from self._chat_stream(messages, tools, model, max_tokens, extra, timeout, opened)

    def _reply_from(self, response):
        usage = getattr(response, 'usage', None)
        total_input = _num(usage, 'prompt_tokens')
        output = _num(usage, 'completion_tokens')
        cache_read = _num(getattr(usage, 'prompt_tokens_details', None),
                          'cached_tokens')
        reasoning = _num(getattr(usage, 'completion_tokens_details', None),
                         'reasoning_tokens')

        # ⚠️ Именно getattr с None, а не `_num`: `_num` вернул бы 0, а
        # ноль здесь читается как «бесплатный вызов». См. докстринг Reply.
        cost = getattr(usage, 'cost', None)
        cost = float(cost) if isinstance(cost, (int, float)) else None

        text = ''
        choices = getattr(response, 'choices', None) or []
        if choices:
            message = getattr(choices[0], 'message', None)
            text = getattr(message, 'content', None) or ''

        return Reply(
            text=text,
            input_tokens=max(total_input - cache_read, 0),
            output_tokens=output,
            cache_read_tokens=cache_read,
            reasoning_tokens=reasoning,
            cost_usd=cost,
        )


class MoonshotProvider(BaseProvider):
    """Kimi напрямую у Moonshot (Сингапур), только разговор потоком: проверка и чтение листов.

    Документация 28.12.2026 (platform.kimi.ai/docs/guide/kimi-k3-1-pro-quickstart): рассуждение не выключается,
    уровень `low`, `high` или `max` (без него `max`); предел длины называется `max_completion_tokens`; температуру
    слать нельзя; картинки только base64; прошлые ответы возвращаются вместе с рассуждением. Живым ключом ещё не
    проверено: на замере 28.12.2026 модель вызывали через OpenRouter.
    """

    name = 'moonshot'
    key_env = 'MOONSHOT_API_KEY'
    BASE_URL = 'https://api.moonshot.ai/v1'
    LIMIT = 'max_completion_tokens'

    def is_available(self):
        return not self.unavailable_reason()

    def unavailable_reason(self):
        if not self.api_key():
            return 'Работа с моделью выключена: не задан ключ MOONSHOT_API_KEY.'
        try:
            import openai  # noqa: F401
        except ImportError:
            return 'Работа с моделью выключена: на этом сервере не установлена библиотека openai.'
        return ''

    def converse(self, messages, tools, model, max_tokens, effort='low', timeout=None,
                 opened=None):
        messages = [dict(m, reasoning_content=m.get('reasoning_content') or '')
                    if m.get('role') == 'assistant' else m for m in messages]
        extra = {'reasoning_effort': effort if effort in ('low', 'high', 'max') else 'low'}
        yield from self._chat_stream(messages, tools, model, max_tokens, extra, timeout, opened,
                                     stream_options={'include_usage': True})

    def _reply_from(self, response):
        usage = getattr(response, 'usage', None)
        cached = (_num(usage, 'cached_tokens')
                  or _num(getattr(usage, 'prompt_tokens_details', None), 'cached_tokens'))
        return Reply(
            text='',
            input_tokens=max(_num(usage, 'prompt_tokens') - cached, 0),
            output_tokens=_num(usage, 'completion_tokens'),
            cache_read_tokens=cached,
            reasoning_tokens=_num(getattr(usage, 'completion_tokens_details', None), 'reasoning_tokens'),
        )


class FakeProvider(BaseProvider):
    """Подставной поставщик — доказательство сменяемости, а не заглушка.

    Существует ровно затем, чтобы «поставщик меняется настройкой» было
    проверяемым утверждением, а не обещанием: тесты гоняют весь слой
    целиком (ядро, профиль, разбор ответа, учёт расхода) без сети.
    """
    name = 'fake'

    def is_available(self):
        return True

    def unavailable_reason(self):
        return ''

    def complete(self, system_blocks, user_text, schema, model, max_tokens,
                 timeout=None, images=None):
        from django.conf import settings

        # Медленный подставной ИИ для стенда нагрузки: держит поток, как
        # настоящий вызов. У настоящих поставщиков задержки нет.
        delay = float(getattr(settings, 'AI_FAKE_DELAY_SECONDS', 0) or 0)
        if delay > 0:
            time.sleep(delay)
        self.last_images = list(images or [])
        reply = getattr(settings, 'AI_FAKE_REPLY', None)
        if callable(reply):
            reply = reply(system_blocks, user_text)
        if reply is None:
            reply = json.dumps({'rows': [], 'note': ''}, ensure_ascii=False)
        if isinstance(reply, Exception):
            raise ProviderError(str(reply))
        text = reply if isinstance(reply, str) else json.dumps(
            reply, ensure_ascii=False)
        return Reply(text=text,
                     input_tokens=len(' '.join(system_blocks)) // 4,
                     output_tokens=len(text) // 4)

    def converse(self, messages, tools, model, max_tokens, effort='low', timeout=None,
                 opened=None):
        """Поток по сценарию `AI_FAKE_SCRIPT(messages, tools)` — без сети и денег.

        Сценарий возвращает куски круга: строка — текст, `{'tool': имя, 'args': {...}}` —
        вызов инструмента, `{'think': строка}` — рассуждение, исключение — сбой, функция —
        просто вызывается (пауза, действие посреди ответа).
        """
        from django.conf import settings

        script = getattr(settings, 'AI_FAKE_SCRIPT', None)
        got = talk.Collector()
        for n, piece in enumerate(script(messages, tools) if script else ['[Заглушка, не ответ ИИ]']):
            if callable(piece):
                piece()
            elif isinstance(piece, Exception):
                raise piece
            elif isinstance(piece, str):
                got.text.append(piece)
                yield ('text', piece)
            elif 'think' in piece:
                got.reasoning.append(piece['think'])
                yield ('think', piece['think'])
            else:
                args = piece.get('args', {})
                got.call(n, 'call_%d' % n, piece['tool'],
                         args if isinstance(args, str) else json.dumps(args, ensure_ascii=False))
        calls = got.calls()
        got.finish = 'tool_calls' if calls else 'stop'
        yield ('end', got.fill(Reply('', input_tokens=talk.tokens(talk.chars_of(messages, tools)),
                                     output_tokens=talk.tokens(got.chars()))))


PROVIDERS = {
    AnthropicProvider.name: AnthropicProvider,
    OpenAIProvider.name: OpenAIProvider,
    GLMProvider.name: GLMProvider,
    DeepSeekProvider.name: DeepSeekProvider,
    OpenRouterProvider.name: OpenRouterProvider,
    MoonshotProvider.name: MoonshotProvider,
    FakeProvider.name: FakeProvider,
}


def get_provider(name):
    """Поставщик по имени из настроек. Неизвестное имя — сразу и громко."""
    try:
        return PROVIDERS[name]()
    except KeyError:
        raise KeyError('Неизвестный поставщик модели: %r. Доступны: %s'
                       % (name, ', '.join(sorted(PROVIDERS))))
