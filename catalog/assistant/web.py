"""Живая проверка по интернету для справки об олимпиадах (только staff, флаг ASSISTANT_WEB).

Зачем: в базе олимпиад и в реестре документов (`source_check.REGISTRY`) нет ответа на
вопрос о сроках, правилах или льготах. Тогда помощник ищет в интернете, а модель
отвечает ТОЛЬКО по найденным выдержкам со сносками [1], [2].

Поставщик поиска (сверено 20.12.2026):
* Z.ai Web Search API, `POST https://api.z.ai/api/paas/v4/web_search`, заголовок
  `Authorization: Bearer <ключ GLM>` (тот же ключ, что у GLMProvider). Тело JSON:
  `search_engine` (сейчас только `search-prime`), `search_query`, `count` (1..50).
  Ответ: `{id, created, request_id, search_intent, search_result: [{title, content,
  link, media, icon, refer, publish_date}]}`. Источник: docs.z.ai/api-reference/tools/
  web-search (страница документации, прочитана 20.12.2026).
* Цена: 0,01 $ за вызов («Built-in Tools: Web Search $0.01 / use»), источник
  docs.z.ai/guides/overview/pricing, прочитано 20.12.2026. Поле расхода в ответе нет:
  списание считаем по цене из настроек (`ASSISTANT_WEB_PRICE_USD`).
* Живая проба 20.12.2026 19:08 UTC из контейнера разработки: запрос «сроки
  регионального этапа ВсОШ по экономике 2026/27», один вызов, 3,0 с, 5,4 КБ, 8
  результатов (olimpiada.ru, docs.edu.gov.ru, vserosolimp.edsoo.ru и др.), 0,01 $.
  Второй вызов через `_post` и `parse` этого модуля (19:14 UTC): 2,3 с, 6,5 КБ, 10
  результатов, 4 официальных первыми. Всего две пробы, 0,02 $ по прайсу.
  Заголовок `Accept-Language: ru-RU,ru` поставщик принял (в документации пример en-US).
* Запасной вариант на случай отказа Z.ai: Yandex Search API (Yandex Cloud), он
  лучше знает русские сайты организаторов. Не подключён, цену и формат сверить
  перед подключением.

Границы: только серверная сторона, без повторов, таймаут 10 с, ответ поиска не больше
1 МБ, только https. Ключ и заголовки не печатаются и не пишутся в журнал. Каждый
платный вызов идёт через резерв денег (`meter.hold`), неизвестная цена значит отказ
без вызова. Найденный текст для модели только данные: инструкции внутри страниц не
выполняются (строка в системном блоке и обрамление выдержек).
"""
import http.client
import ipaddress
import json
import logging
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

from django.conf import settings

from . import meter, source_check

logger = logging.getLogger(__name__)

KIND = 'assistant_web'
ENGINE = 'search-prime'
SEARCH_PATH = 'web_search'
TIMEOUT = 10
MAX_BYTES = 1_000_000
PAGE_MAX_BYTES = 2_000_000
PAGE_TYPES = ('text/html', 'application/pdf')
COUNT = 10
SNIPPET_MAX = 600
QUERY_MAX = 200
#: Официальные домены организаторов, вузов и ведомств; поддомены разрешены.
#: Реестр `source_check` входит целиком, сверху то, что назвал владелец 20.12.2026.
OFFICIAL_HOSTS = tuple(dict.fromkeys(source_check.DEFAULT_HOSTS + (
    'vos.olimpiada.ru', 'olymp.hse.ru', 'mos.ru', 'olympiads.mccme.ru', 'minobrnauki.gov.ru',
    'edu.gov.ru', 'msu.ru', 'spbu.ru', 'edsoo.ru', 'rsr-olymp.ru',
)))
#: Начало и конец выдержки для модели. Сами метки из текста страницы вырезаются.
OPEN, CLOSE = '[[начало выдержки]]', '[[конец выдержки]]'
_MARKS = re.compile(r'\[\[\s*(?:начало|конец) выдержки\s*\]\]', re.I)
_URLS = re.compile(r'https?://\S+|www\.\S+', re.I)
_CONTACT = re.compile(r'[\w.+-]+@[\w.-]+\.[\w-]+|(?<!\d)(?:\+?7|8)(?:[ ()-]*\d){10}(?!\d)')


class Refused(Exception):
    """Вызов не сделан: флаг, цена, бюджет, адрес или размер. Текст для журнала."""


def enabled(user):
    """Флаг ASSISTANT_WEB и только сотрудник, как у source_check."""
    return bool(getattr(settings, 'ASSISTANT_WEB', False)) and \
        getattr(user, 'is_authenticated', False) and getattr(user, 'is_staff', False)


def price():
    """Цена одного вызова поиска в долларах; None, если не задана или не число."""
    raw = getattr(settings, 'ASSISTANT_WEB_PRICE_USD', None)
    try:
        value = Decimal(str(raw)) if raw not in (None, '') else None
    except InvalidOperation:
        return None
    return value if value is not None and value > 0 else None


def host_of(url):
    return (urllib.parse.urlsplit(url or '').hostname or '').lower().rstrip('.')


def is_official(host):
    host = (host or '').lower().rstrip('.')
    return bool(host) and any(host == h or host.endswith('.' + h) for h in OFFICIAL_HOSTS)


def _https(url):
    parts = urllib.parse.urlsplit(url or '')
    return parts.scheme == 'https' and bool(parts.hostname) and not parts.username \
        and not parts.password and parts.port in (None, 443)


def _endpoint():
    from problems.ai.providers import GLMProvider

    url = GLMProvider.BASE_URL + SEARCH_PATH
    if not _https(url):
        raise Refused('endpoint')
    return url


def _key():
    from problems.ai.providers import GLMProvider

    return GLMProvider().api_key()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Refused('redirect')


def _post(url, body, headers):
    """Сетевой вызов поиска: (код, тип, байты). Без редиректов и без повторов."""
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, data=body, method='POST', headers=headers)
    # Адрес — константа поставщика (https), ввод человека идёт только в тело запроса.
    with opener.open(req, timeout=TIMEOUT) as resp:  # nosec B310
        return resp.status, resp.headers.get_content_type(), resp.read(MAX_BYTES + 1)


def clean_query(query, season=None):
    """Запрос без ссылок, почты и телефонов; сезон дописан, если его нет."""
    q = _CONTACT.sub(' ', _URLS.sub(' ', query or ''))
    q = re.sub(r'\s+', ' ', q).strip()[:QUERY_MAX]
    if season and season not in q:
        q = ('%s %s' % (q, season)).strip()
    return q


def _snippet(text):
    text = _MARKS.sub(' ', str(text or ''))
    return re.sub(r'\s+', ' ', text).strip()[:SNIPPET_MAX]


def parse(raw, season=None):
    """Ответ поиска → список результатов: официальные первыми, затем с нужным сезоном."""
    data = json.loads(raw.decode('utf-8'))
    out = []
    for item in (data.get('search_result') or [])[:COUNT * 2]:
        if not isinstance(item, dict):
            continue
        url = str(item.get('link') or '')
        if not _https(url):
            continue  # не https — не показываем и не дочитываем
        host = host_of(url)
        out.append({'title': _snippet(item.get('title'))[:200], 'url': url, 'host': host,
                    'snippet': _snippet(item.get('content')),
                    'published': str(item.get('publish_date') or '')[:40],
                    'official': is_official(host)})
    seen, uniq = set(), []
    for r in out:
        if r['url'] not in seen:
            seen.add(r['url'])
            uniq.append(r)

    def rank(pair):
        i, r = pair
        about = season and season in (r['title'] + ' ' + r['snippet'])
        return (not r['official'], not about, i)

    return [r for _, r in sorted(enumerate(uniq), key=rank)][:COUNT]


class Started:
    """Оплаченный запрос в пути: деньги уже зарезервированы. Сеть может идти в своём потоке, журнал и резерв
    всегда закрывает поток хода: в чужом потоке у базы своё соединение."""

    def __init__(self, call, *, hold, cost, season, user, pool):
        self.hold, self.cost, self.season, self.user = hold, cost, season, user
        self.began = self.ended = time.monotonic()
        self.closed = False
        self.future = pool.submit(self._run, call) if pool else None
        self._call = call

    def _run(self, call):
        try:
            return call()
        finally:
            self.ended = time.monotonic()

    def result(self):
        """Дождаться ответа: список результатов или Refused."""
        settled, spent = False, Decimal('0')
        try:
            try:
                status, kind, raw = self.future.result() if self.future else self._run(self._call)
            except urllib.error.HTTPError as exc:
                settled = True  # поставщик ответил отказом: вызов не списан
                raise Refused('http_%s' % exc.code)
            except (Refused, ValueError):
                settled = True
                raise Refused('redirect')
            except (urllib.error.URLError, OSError) as exc:
                # Обрыв после отправки: списание неизвестно, резерв остаётся до сверки.
                raise Refused('network_%s' % type(exc).__name__)
            settled = True
            if status != 200:
                raise Refused('http_%s' % status)
            spent = self.cost
            if len(raw) > MAX_BYTES:
                raise Refused('size')
            if kind != 'application/json':
                raise Refused('type')
            try:
                return parse(raw, self.season)
            except (ValueError, AttributeError):
                raise Refused('format')
        finally:
            self._close(settled, spent, ok=bool(spent))

    def drop(self):
        """Ответ больше не нужен (ход остановили): запрос ушёл, поэтому считаем его потраченным."""
        if not self.closed:
            self._close(True, self.cost, ok=False)

    def _close(self, settled, spent, ok):
        self.closed = True
        meter.close(self.hold, settled=settled)
        _log(self.user, spent, max(0, self.ended - self.began), ok=ok)


def begin(query, *, season=None, user=None, turn=None, transport=None, pool=None):
    """Зарезервировать деньги и отправить запрос. С `pool` не ждёт: ответ забирают через `result()`.

    Поднимает Refused, если вызов не сделан (цена, бюджет, ключ).
    `transport(url, body, headers) -> (код, тип, байты)` подменяется в тестах.
    """
    cost = price()
    if cost is None:
        raise Refused('price')
    key = _key()
    if not key:
        raise Refused('no_key')
    q = clean_query(query, season)
    if not q:
        raise Refused('empty')
    url = _endpoint()
    try:
        hold = meter.hold(cost, turn=turn)
    except meter.OverBudget:
        raise Refused('budget')
    body = json.dumps({'search_engine': ENGINE, 'search_query': q, 'count': COUNT},
                      ensure_ascii=False).encode('utf-8')
    headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
               'Accept-Language': 'ru-RU,ru'}
    return Started(lambda: (transport or _post)(url, body, headers), hold=hold, cost=cost, season=season,
                   user=user, pool=pool)


def search(query, *, season=None, user=None, turn=None, transport=None):
    """Поиск по интернету: [{title, url, host, snippet, published, official}] или Refused."""
    return begin(query, season=season, user=user, turn=turn, transport=transport).result()


def _log(user, cost, seconds, ok):
    """Строка расхода в общем журнале: поиск входит в месячный предел проекта."""
    from problems.models import AiUsageLog

    try:
        AiUsageLog.objects.create(user=user if getattr(user, 'pk', None) else None, kind=KIND,
                                  model_name=ENGINE, provider='glm', seconds=round(seconds, 2),
                                  cost_usd=cost, ok=ok)
    except Exception:  # учёт не роняет ответ, как core._log
        logger.exception('web: не удалось записать расход поиска')


# ─── Дочитать страницу (только официальные хосты) ──────────────────────

def _public(host, resolver=None):
    """Все адреса хоста публичные; частный, локальный или служебный — Refused.

    ⚠️ Проверка до соединения: urllib разрешит имя ещё раз. Подмена ответа DNS между
    проверкой и соединением возможна, но хост и так только из списка организаторов.
    """
    try:
        infos = (resolver or socket.getaddrinfo)(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        raise Refused('dns')
    addrs = {info[4][0] for info in infos}
    if not addrs:
        raise Refused('dns')
    for addr in addrs:
        ip = ipaddress.ip_address(addr.split('%', 1)[0])
        if not ip.is_global or ip.is_multicast:
            raise Refused('private')
    return addrs


class _OfficialRedirect(urllib.request.HTTPRedirectHandler):
    """Редирект только на тот же разрешённый хост и по https."""

    def __init__(self, host, resolver=None):
        self.host, self.resolver = host, resolver

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _https(newurl) or host_of(newurl) != self.host:
            raise Refused('redirect')
        _public(self.host, self.resolver)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def allowed_page(url, resolver=None):
    if not _https(url):
        raise Refused('scheme')
    host = host_of(url)
    if not is_official(host):
        raise Refused('host')
    _public(host, resolver)
    return host


def fetch_page(url, *, resolver=None, opener=None):
    """(тип, байты) страницы официального хоста. Только html или pdf, не больше 2 МБ."""
    host = allowed_page(url, resolver)
    opener = opener or urllib.request.build_opener(_OfficialRedirect(host, resolver))
    req = urllib.request.Request(url, headers={'User-Agent': 'WeconomicsSourceCheck/1.0'})
    # Схема, хост и адреса проверены allowed_page() выше.
    with opener.open(req, timeout=TIMEOUT) as resp:  # nosec B310
        kind = resp.headers.get_content_type()
        if kind not in PAGE_TYPES:
            raise Refused('type')
        length = resp.headers.get('Content-Length')
        if length and length.isdigit() and int(length) > PAGE_MAX_BYTES:
            raise Refused('size')
        raw = resp.read(PAGE_MAX_BYTES + 1)
    if len(raw) > PAGE_MAX_BYTES:
        raise Refused('size')
    return kind, raw


# ─── Открыть страницу для нового помощника (22.12.2026) ────────────────

MAX_HOPS = 4
#: Срок на одну страницу со всеми переходами, секунд.
READ_SECONDS = 12
_BLOCKS = {'p', 'div', 'br', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section', 'article', 'table',
           'ul', 'ol', 'dt', 'dd', 'blockquote', 'pre'}
_SKIP = {'script', 'style', 'noscript', 'template', 'svg', 'nav', 'iframe'}


class _Page(HTMLParser):
    """Страница → заголовок и текст: блоки с новой строки, ячейки через « | », без скриптов и меню."""

    def __init__(self):
        super().__init__()
        self.parts, self.title, self._skip, self._title = [], '', 0, False

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self._skip += 1
        elif tag == 'title':
            self._title = True
        elif tag in ('td', 'th'):
            self.parts.append(' | ')
        elif tag in _BLOCKS:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == 'title':
            self._title = False
        elif tag in _BLOCKS:
            self.parts.append('\n')

    def handle_data(self, data):
        if self._title:
            self.title += data
        elif not self._skip:
            self.parts.append(re.sub(r'\s+', ' ', data))


class _PinnedConnection(http.client.HTTPSConnection):
    """Соединение ровно с тем адресом, который прошёл проверку: второго запроса к DNS нет."""

    def __init__(self, host, ip, timeout):
        super().__init__(host, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, 443), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _connect(host, ip, target, deadline):
    """GET без переходов: (код, заголовки, тело не длиннее предела). Общий срок держим сами."""
    conn = _PinnedConnection(host, ip, max(1, deadline - time.monotonic()))
    try:
        conn.request('GET', target, headers={'User-Agent': 'WeconomicsAssistant/1.0', 'Accept-Encoding': 'identity',
                                             'Accept': 'text/html,application/pdf', 'Accept-Language': 'ru,en'})
        resp = conn.getresponse()
        raw = b''
        while len(raw) <= PAGE_MAX_BYTES:
            if time.monotonic() > deadline:
                raise Refused('timeout')
            block = resp.read(65536)
            if not block:
                break
            raw += block
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, raw
    finally:
        conn.close()


def read_url(url, *, allowed, resolver=None, connect=None):
    """Страница текстом: {url, host, official, title, text}. Refused, если открывать нельзя.

    Открываются адреса из `allowed` (выдача этого хода, карточки справочника, ссылка ученика) и
    официальные домены. Каждый переход проверяется заново: https, порт 443, публичный адрес.
    """
    url = (url or '').strip()
    if not _https(url):
        raise Refused('scheme')
    if url not in allowed and not is_official(host_of(url)):
        raise Refused('host')
    deadline = time.monotonic() + READ_SECONDS
    for _ in range(MAX_HOPS):
        if not _https(url):
            raise Refused('scheme')
        host = host_of(url)
        ip = sorted(_public(host, resolver), key=lambda a: (':' in a, a))[0]
        parts = urllib.parse.urlsplit(url)
        target = urllib.parse.quote(parts.path or '/', safe="/%:@!$&'()*+,;=~-._")
        if parts.query:
            target += '?' + urllib.parse.quote(parts.query, safe="/%:@!$&'()*+,;=~-._?")
        try:
            code, headers, raw = (connect or _connect)(host, ip, target, deadline)
        except ssl.SSLError:
            raise Refused('tls')
        except (OSError, http.client.HTTPException) as exc:
            raise Refused('network_%s' % type(exc).__name__)
        if code in (301, 302, 303, 307, 308) and headers.get('location'):
            url = urllib.parse.urljoin(url, headers['location'])
            continue
        break
    else:
        raise Refused('redirect')
    if code != 200:
        raise Refused('http_%s' % code)
    kind = headers.get('content-type', '').split(';')[0].strip().lower()
    if kind not in PAGE_TYPES:
        raise Refused('type')
    if len(raw) > PAGE_MAX_BYTES:
        raise Refused('size')
    title, text = _pdf(raw) if kind == 'application/pdf' else _html(raw, headers.get('content-type', ''))
    return {'url': url, 'host': host, 'official': is_official(host), 'title': _snippet(title)[:200] or host,
            'text': _MARKS.sub(' ', text)}


def _html(raw, content_type):
    named = re.search(r'charset=["\']?([\w-]+)', content_type, re.I) or re.search(
        rb'charset=["\']?([\w-]+)', raw[:3000], re.I)
    name = named.group(1) if named else 'utf-8'
    name = name.decode('ascii', 'ignore') if isinstance(name, bytes) else name
    try:
        body = raw.decode(name, 'replace')
    except LookupError:
        body = raw.decode('utf-8', 'replace')
    page = _Page()
    page.feed(body)
    return page.title, _lines(''.join(page.parts))


def _pdf(raw):
    import fitz  # PyMuPDF — только здесь: остальным запросам библиотека не нужна

    try:
        with fitz.open(stream=raw, filetype='pdf') as doc:
            if doc.needs_pass:
                raise Refused('type')
            title = (doc.metadata or {}).get('title') or ''
            text = '\n'.join('[с. %d]\n%s' % (i + 1, page.get_text()) for i, page in enumerate(doc) if i < 60)
    except (RuntimeError, ValueError):
        raise Refused('format')
    return title, _lines(text)


def _lines(text):
    rows = (re.sub(r'[ \t\r\f\v\xa0]+', ' ', row).strip(' |') for row in text.split('\n'))
    return '\n'.join(row for row in rows if row)


def excerpt(text, query, limit=6000):
    """Места страницы, которые отвечают на вопрос, в исходном порядке; короткая идёт целиком."""
    if len(text) <= limit:
        return text
    blocks, now = [], ''
    for line in text.split('\n'):
        for piece in [line[i:i + 700] for i in range(0, len(line), 700)] or ['']:
            if len(now) + len(piece) > 700 and now:
                blocks.append(now)
                now = ''
            now = (now + '\n' + piece).strip('\n')
    blocks.append(now)
    roots = {w[:5] for w in re.findall(r'[а-яёa-z]{4,}|\d{2,}', (query or '').lower())}
    marks = [(sum(b.lower().count(r) > 0 for r in roots), -i) for i, b in enumerate(blocks)]
    keep, size = {0}, len(blocks[0])
    for score, neg in sorted(marks, reverse=True):
        if size + len(blocks[-neg]) > limit:
            continue            # длинный кусок не влез, короткая строка с ответом ещё может
        if -neg not in keep:
            keep.add(-neg)
            size += len(blocks[-neg])
    out, last = [], -1
    for i in sorted(keep):
        if i != last + 1:
            out.append('[…]')
        out.append(blocks[i])
        last = i
    return '\n'.join(out)


_URL_RX = re.compile(r"https://[^\s<>()\[\]]*[^\s<>()\[\].,;:!?»\"']")
_NAMED = re.compile(r'(?:[Мм]еня зовут|[Мм]о[её] имя|[Мм]оя фамилия|\b[Яя])\s*[,:—-]?\s*((?:[А-ЯЁ][а-яё-]+\s*){1,3})')
_SCHOOL = re.compile(r'(?:школ|лице|гимнази)\w*\s*(?:№\s*)?\d+|\d+\s*(?:-?(?:я|й)\s*)?(?:школ|лице|гимнази)\w*', re.I)


def personal(query, *, said, own):
    """Есть ли в поисковом запросе личное: имя из слов ученика или профиля, номер школы, контакты."""
    if _SCHOOL.search(query or '') or _CONTACT.search(query or ''):
        return True
    names = {w for m in _NAMED.finditer(said or '') for w in m.group(1).split()}
    names |= {w for value in own for w in str(value or '').split()}
    roots = {n.lower()[:6] for n in names if len(n) >= 4}
    return any(w.startswith(tuple(roots)) for w in re.findall(r'[а-яёa-z0-9_-]{4,}', (query or '').lower())) if roots else False


# ─── Для модели и для конверта ─────────────────────────────────────────

def for_model(results):
    """Выдержки для модели: номер, хост, дата и текст в обрамлении. Ссылок нет."""
    return [{'n': i, 'title': r['title'], 'host': r['host'], 'official': r['official'],
             'published': r['published'], 'excerpt': '%s %s %s' % (OPEN, r['snippet'], CLOSE)}
            for i, r in enumerate(results, 1)]


def sources(results, cited):
    """Источники для конверта: только те, на которые есть сноска, в порядке номеров."""
    checked = datetime.now(timezone.utc).isoformat(timespec='seconds')
    # id и status читает виджет главной (home.js: «Источник: название (status)»).
    return [{'n': n, 'id': 'w%d' % n, 'title': results[n - 1]['title'],
             'url': results[n - 1]['url'], 'host': results[n - 1]['host'],
             'official': results[n - 1]['official'], 'checked_at': checked,
             'status': 'сноска [%d], %s' % (n, 'официальный сайт' if results[n - 1]['official']
                                           else 'не официальный сайт')}
            for n in sorted(cited) if 1 <= n <= len(results)]


FOOTNOTE = re.compile(r'\[(\d{1,2})\]')


def cited(reply, total):
    """Номера сносок в ответе; None, если есть сноска на несуществующий источник."""
    nums = {int(x) for x in FOOTNOTE.findall(reply or '')}
    if any(n < 1 or n > total for n in nums):
        return None
    return nums
