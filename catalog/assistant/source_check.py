"""«Проверить по источнику»: живая сверка факта со страницей организатора (только staff).

Режим для сотрудников за флагом `ASSISTANT_SOURCE_CHECK` (R8, 20.12.2026). Берёт
карточку справочника (`lore.jsonl`) или адрес, который ввёл сотрудник, открывает
страницу ТОЛЬКО с разрешённых доменов организаторов и сверяет даты и числа
утверждения с её текстом. Итог — ссылка, сезон, время проверки и статус.

Угадывать нельзя: если на странице не нашлось какой-то даты или числа, нашлась
другая дата того же месяца или страница о другом сезоне, статус говорит именно
это, и утверждение подтверждённым не называется. Модель здесь не участвует,
данные учеников наружу не уходят: запрос — обычный GET страницы организатора.
"""
import html
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser

from django.conf import settings

#: Домены организаторов и вузов из списка источников R8 (sources.jsonl, 20.12).
#: Поддомены разрешены: mos.olimpiada.ru входит через olimpiada.ru.
DEFAULT_HOSTS = (
    'olimpiada.ru', 'vserosolimp.edsoo.ru', 'hse.ru', 'econ.msu.ru', 'olymp.msu.ru',
    'admissions.nes.ru', 'fa.ru', 'ranepa.ru', 'sch-olymp.spbu.ru', 'pvg.mk.ru',
    'sibiriada.org', 'olymp.academtalant.ru', 'ieo-official.org', 'rsr-olymp.ru',
)
TIMEOUT = 8
MAX_BYTES = 1_500_000
MONTHS = ('январ', 'феврал', 'март', 'апрел', 'ма', 'июн', 'июл', 'август', 'сентябр',
          'октябр', 'ноябр', 'декабр')
DATE_WORDS = re.compile(r'\b(\d{1,2})\s+(январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|'
                        r'октябр|ноябр|декабр)\w*(?:\s+(20\d\d))?', re.I)
DATE_DOTS = re.compile(r'\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b')
NUMBER = re.compile(r'(?<![\d.,])\d[\d\s]{0,8}\d(?![\d.,])|(?<![\d.,])\d{2,}(?![\d.,])')
YEAR = re.compile(r'\b20\d\d\b')

STATUS_TEXT = {
    'confirmed': 'Все даты и числа утверждения на странице есть. Сверь по цитатам, что они о том же событии.',
    'partial': 'Страница подтверждает не всё: часть дат или чисел на ней не нашлась.',
    'conflict': 'На странице другая дата того же месяца. Не угадываем: решает человек по ссылке.',
    'season_mismatch': 'Страница о другом сезоне. Не угадываем: нужен документ нужного года.',
    'not_found': 'На странице не нашлось ни одной даты или числа утверждения.',
    'manual': 'Это не страница, а файл (например PDF). Откройте ссылку и сверьте вручную.',
    'unavailable': 'Страница не открылась. Факт не подтверждён.',
    'refused': 'Адрес не из списка разрешённых страниц организаторов.',
}


class Refused(Exception):
    """Адрес не разрешён: не тот домен, не https или чужой редирект."""


def enabled(user):
    return bool(getattr(settings, 'ASSISTANT_SOURCE_CHECK', False)) and \
        getattr(user, 'is_authenticated', False) and getattr(user, 'is_staff', False)


def allowed(url):
    """https и домен из списка (или его поддомен). Иначе Refused."""
    parts = urllib.parse.urlsplit(url or '')
    host = (parts.hostname or '').lower().rstrip('.')
    hosts = getattr(settings, 'ASSISTANT_SOURCE_HOSTS', None) or DEFAULT_HOSTS
    if parts.scheme != 'https' or not host or parts.username or parts.password or \
            (parts.port not in (None, 443)):
        raise Refused(url)
    if not any(host == h or host.endswith('.' + h) for h in hosts):
        raise Refused(url)
    return url


class _NoForeignRedirect(urllib.request.HTTPRedirectHandler):
    """Редирект допустим только на разрешённый адрес: иначе страница не та."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        allowed(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    """(тип содержимого, текст) живой страницы. Сеть — только здесь."""
    allowed(url)
    opener = urllib.request.build_opener(_NoForeignRedirect)
    req = urllib.request.Request(url, headers={'User-Agent': 'WeconomicsSourceCheck/1.0'})
    # Схема и домен проверены allowed() выше: только https и только список организаторов.
    with opener.open(req, timeout=TIMEOUT) as resp:  # nosec B310
        kind = resp.headers.get_content_type()
        raw = resp.read(MAX_BYTES + 1)[:MAX_BYTES]
        charset = resp.headers.get_content_charset() or 'utf-8'
    return kind, raw.decode(charset, errors='replace')


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript'):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript') and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def page_text(raw):
    parser = _Text()
    parser.feed(raw)
    return re.sub(r'\s+', ' ', html.unescape(' '.join(parser.parts))).strip()


def _month(word):
    word = word.lower()
    if word.startswith('ма') and not word.startswith('март'):
        return 5
    for i, stem in enumerate(MONTHS, 1):
        if stem != 'ма' and word.startswith(stem):
            return i
    return 0


def dates(text):
    """{(день, месяц)} из «26 января 2027» и «26.01.2027»."""
    out = {(int(d), _month(m)) for d, m, _ in DATE_WORDS.findall(text or '')}
    out |= {(int(d), int(m)) for d, m, _ in DATE_DOTS.findall(text or '')}
    return {x for x in out if x[1]}


def _years(text, day):
    """Годы, которые в тексте стоят прямо при этой дате."""
    found = [(int(d), _month(m), y) for d, m, y in DATE_WORDS.findall(text or '')]
    found += [(int(d), int(m), y) for d, m, y in DATE_DOTS.findall(text or '')]
    return {y[-2:] for d, m, y in found if (d, m) == day and y}


def _same_year(day, claim, text):
    """«12 марта 2026» и «12 марта 2025» это разные даты. Год не написан хотя бы с одной стороны: не спорим."""
    ours, theirs = _years(claim, day), _years(text, day)
    return not ours or not theirs or bool(ours & theirs)


def numbers(text):
    """Числа утверждения без дат и годов: «170000 ₽» → {'170000'}."""
    clean = DATE_DOTS.sub(' ', DATE_WORDS.sub(' ', text or ''))
    clean = YEAR.sub(' ', clean)
    return {re.sub(r'\s', '', n) for n in NUMBER.findall(clean)}


def _snippet(text, needle, width=90):
    i = text.find(needle)
    if i < 0:
        return ''
    return text[max(0, i - width):i + len(needle) + width].strip()


def compare(claim, season, text):
    """Статус и подробности сверки утверждения с текстом страницы. Без сети."""
    want_dates, want_numbers = dates(claim), numbers(claim)
    have_dates = dates(text)
    flat = re.sub(r'(?<=\d)\s(?=\d)', '', text)
    found_dates = {d for d in want_dates & have_dates if _same_year(d, claim, text)}
    found_numbers = {n for n in want_numbers if re.search(r'(?<!\d)%s(?!\d)' % re.escape(n), flat)}
    missing = sorted('%d.%02d' % d for d in want_dates - found_dates) + \
        sorted(want_numbers - found_numbers)
    other = sorted('%d.%02d' % d for d in have_dates - want_dates
                   if d[1] in {m for _, m in want_dates - found_dates})
    years = set(YEAR.findall(season or ''))
    page_years = set(YEAR.findall(text))
    if years and page_years and not years & page_years:
        status = 'season_mismatch'
    elif other:
        status = 'conflict'
    elif not want_dates and not want_numbers:
        status = 'not_found'
    elif not missing:
        status = 'confirmed'
    elif found_dates or found_numbers:
        status = 'partial'
    else:
        status = 'not_found'
    quotes = [_snippet(text, m.group(0)) for m in DATE_WORDS.finditer(text)
              if (int(m.group(1)), _month(m.group(2))) in found_dates]
    quotes += [_snippet(flat, n) for n in sorted(found_numbers)]
    quotes = [q for q in dict.fromkeys(quotes) if q][:3]
    return {'status': status, 'missing': missing, 'other_dates': other,
            'page_years': sorted(page_years)[-6:], 'quotes': quotes}


def _card(source_id):
    from catalog.assistant import evidence

    for c in evidence._jsonl('lore.jsonl'):
        if str(c.get('id')) == str(source_id).removeprefix('l:'):
            return c
    return None


def check(source_id='', url='', claim='', season='', fetcher=None):
    """Сверка одного утверждения. Возвращает словарь для ответа сотруднику."""
    card = _card(source_id) if source_id else None
    if source_id and card is None:
        return {'status': 'refused', 'text': 'Такой карточки справочника нет.', 'url': ''}
    url = url or (card or {}).get('url', '')
    claim = claim or (card or {}).get('claim', '')
    season = season or str((card or {}).get('period') or (card or {}).get('season') or '')
    checked_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    base = {'url': url, 'season': season, 'claim': claim, 'checked_at': checked_at,
            'card_checked': (card or {}).get('checked', '')}
    try:
        allowed(url)
        kind, raw = (fetcher or fetch)(url)
    except Refused:
        return dict(base, status='refused', text=STATUS_TEXT['refused'])
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return dict(base, status='unavailable', text=STATUS_TEXT['unavailable'],
                    error=type(exc).__name__)
    if kind not in ('text/html', 'text/plain', 'application/xhtml+xml'):
        return dict(base, status='manual', text=STATUS_TEXT['manual'], content_type=kind)
    result = compare(claim, season, page_text(raw) if 'html' in kind else raw)
    return dict(base, text=STATUS_TEXT[result['status']], **result)


# ─── Реестр документов с выверенными правилами (R9, 20.12.2026) ──────────
#
# Наружу уходит только фиксированный GET адреса из реестра: ни текст вопроса, ни
# работа ученика в запрос не попадают, редиректы запрещены. Правило вычитано
# человеком по конкретной редакции документа; если хеш живого файла другой,
# ответ блокируется до новой вычитки (статус conflict), а не угадывается.

MOS_URL = 'https://mos.olimpiada.ru/files/m_Regulations/20/reglament_economy_2026-2027.pdf'
REGISTRY = {
    'mos-econ-2026-27': {
        'url': MOS_URL, 'kind': 'application/pdf', 'season': '2026/27',
        'title': 'Регламент МОШ по экономике 2026/27',
        # Редакция, вычитанная для R9 20.12.2026 (lookup.py пакета R9).
        'sha256': '0fc05e5f5fd6d594ed4a51d770549c199dc1f6aabc56d9f8a2559ed5002f7fa7',
        'checked': '2026-12-20',
    },
    # R10-мост (20.12.2026): оба PDF вычитаны человеком, хеши сверены с живыми файлами
    # 20.12.2026 15:2x UTC (bridge/sources.jsonl). У каждого документа свой обработчик.
    'vseros-econ-reg10-2024-25': {
        'url': 'https://vos.olimpiada.ru/upload/files/Arhive_tasks/2024-25/reg/econ/'
               'anskrit-econ-10-reg-24-25.pdf',
        'kind': 'application/pdf', 'season': '2024/25', 'grade': 10, 'stage': 'регион',
        'title': 'ВсОШ · региональный этап · экономика · 10 класс · 2024/25',
        'sha256': 'd8f6563c5b59443fc6cfd8e3d6cf8e3dae2da7d6590022b03f441f89e346a235',
        'checked': '2026-12-20',
    },
    'vp-rules-20260507': {
        'url': 'https://olymp.hse.ru/mirror/pubs/share/1177293691.pdf',
        'kind': 'application/pdf', 'season': '2026/27',
        'title': 'Высшая проба · положение от 07.05.2026',
        'sha256': 'ff4b8df712c9ec65ac172b4ada3e6d69701c1e061083f9d3885beb6539d28972',
        'checked': '2026-12-20',
        # Страницы организатора рядом с положением: только ссылки, их текст не сверяется.
        'links': (('Профиль «Анализ данных» (ДАНО)', 'https://olymp.hse.ru/mmo/data'),
                  ('Регистрация и правила для дипломантов', 'https://olymp.hse.ru/mmo/info'),
                  ('Официальные документы', 'https://olymp.hse.ru/mmo/official')),
    },
}
DOC_MAX_BYTES = 4_000_000
SEASON = re.compile(r'(20\d\d)\s*[/–-]\s*(?:20)?(\d\d)\b')
FRACTION = re.compile(r'(?<![\d.,−-])(\d{1,4})\s*(?:из|/)\s*(\d{1,4})(?!\d|[.,]\d)')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Реестр знает точный адрес: любой редирект значит, что документ не тот."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Refused(newurl)


def fetch_document(doc_id):
    """(тип, байты) документа из реестра. Сеть — только здесь, адрес только из кода."""
    doc = REGISTRY[doc_id]
    allowed(doc['url'])
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(doc['url'], headers={'User-Agent': 'WeconomicsSourceCheck/1.0'})
    # Адрес из реестра в коде, https, домен организатора: ввод человека сюда не попадает.
    with opener.open(req, timeout=TIMEOUT) as resp:  # nosec B310
        kind = resp.headers.get_content_type()
        raw = resp.read(DOC_MAX_BYTES + 1)
    if len(raw) > DOC_MAX_BYTES:
        raise ValueError('size')
    return kind, raw


def seasons_in(text):
    return {'%s/%s' % (a, b) for a, b in SEASON.findall(text or '') if (int(a) + 1) % 100 == int(b)}


def season_of(text):
    """«2026/27» из вопроса; два разных сезона в одном вопросе — None (уточнить)."""
    found = seasons_in(text)
    return found.pop() if len(found) == 1 else None


GRADE = re.compile(r'\b(\d{1,2})\s*(?:-?\s*(?:й|го|м))?\s*класс|\bкласс\w*\s*(\d{1,2})\b', re.I)
#: ДАНО — только заглавными и рядом со словом об олимпиаде: «дано две функции» сюда не попадает.
DANO = re.compile(r'\bДАНО\b')
DANO_CONTEXT = re.compile(r'диплом|олимпиад|профил|отбор|заключ|финал|\bвп\b|высш\w* проб|регистр',
                          re.I)
VP_RULES = re.compile(r'(?:высш\w* проб|\bвп\b).{0,80}(?:диплом|регистр|отбор|заключ|допуск|3\.1[45])|'
                      r'(?:диплом|регистр|отбор|допуск).{0,80}(?:высш\w* проб|\bвп\b)', re.I)
ADMISSION = re.compile(r'\bбви\b|льгот|поступ|без вступит|приемн', re.I)


def grades_in(text):
    return {int(a or b) for a, b in GRADE.findall(text or '')}


# ─── Границы реестра (ревью pr23qa 20.12.2026): ответ только по совпавшему слову — нельзя ───
#: Другой предмет: в реестре только экономика («МОШ по математике», «4.3 по физике»).
OTHER_SUBJECT = re.compile(r'математик|физик|информатик|хими|биологи|истори|литератур|'
                           r'русск\w* язык|обществозн|географи|английск', re.I)
#: «4.3» как пункт регламента, а не номер задачи; калькулятор и предметы схемы задачи не касаются.
DOC_TYPE = re.compile(r'регламент|положени|порядк|\bпункт|\bп\.\s*4\.3|калькулятор', re.I)
#: Опорный признак задачи 4.3 о вкладах: без него схему проверки не применяем.
DEPOSIT_CUE = re.compile(r'вклад|банк|отрез|делени|огранич|предел|потол|сумм|распредел|поровн|'
                         r'1[,.]4|млн', re.I)
#: «Где выгоднее разместить» — решение задачи, а не вопрос к схеме проверки.
PLACEMENT = re.compile(r'выгодн|в как\w* банк|куда (?:положить|вложить)|где разместить', re.I)
#: Диапазон классов («9–10 класс») — документ одного класса не подтверждает.
GRADE_RANGE = re.compile(r'\b\d{1,2}\s*[-–—]\s*\d{1,2}\s*(?:-?\s*(?:й|го|м))?\s*класс', re.I)
#: Положение ВП (пп. 3.14–3.15) отвечает только о допуске дипломантов.
VP_DIPLOMA = re.compile(r'диплом|дано\b', re.I)
#: Стоимость, сроки регистрации, что взять с собой — вне пп. 3.14–3.15.
VP_OUTSIDE = re.compile(r'стоит|стоимост|платн|цен[аеуы]\b|закрыва|открыва|когда|срок|дедлайн|'
                        r'паспорт|калькулятор|принести|взять с собой|список предмет', re.I)
#: Год без пары («в 2023 году»): редакцию 2026 к нему не применяем.
BARE_YEAR = re.compile(r'(?<![\d/])(20\d\d)(?![\d/])')
#: Продолжение не наследует реквизиты, если в нём новая тема: школа, этап, номер, олимпиада.
NEW_TOPIC = re.compile(r'регистрац|школ|муницип|заключ|финал|отбор|(?<![\d.,])\d\.\d(?![\d.,])|'
                       r'олимпиад|\bвп\b|высш\w* проб|\bмош\b|всош|всерос|предмет|калькулятор|'
                       r'паспорт|стоит|стоимост', re.I)


def route(question, original=''):
    """Какой документ реестра отвечает на вопрос, или None (справочник закрыт).

    `original` — вопрос как есть (с регистром): ДАНО узнаём только заглавными.
    """
    q = (question or '').lower().replace('ё', 'е')
    original = original or question or ''
    if re.search(r'\bмош\b|московск\w* олимпиад', q):
        return 'mos-econ-2026-27'
    if re.search(r'(?<![\d.])4\.3(?![\d])', q) and re.search(r'всош|всерос|регион', q):
        return 'vseros-econ-reg10-2024-25'
    if (DANO.search(original) and DANO_CONTEXT.search(original)) or VP_RULES.search(q):
        return 'vp-rules-20260507'
    return None


def _mos_rule(q):
    """(страница, пункт, ответ) по вычитанной редакции регламента МОШ 2026/27."""
    if 'апел' in q:
        if not re.search(r'балл|сниз|пониз|повыс|измен|хуже|потер|риск|когда|срок|дата|дедлайн|до како', q):
            return None, '', ''
        if re.search(r'когда|срок|дата|дедлайн|до како', q):
            return None, '', 'Регламент описывает процедуру, дату подачи по нему не подтверждаю. ' \
                             'Проверь объявление организатора и личный кабинет.'
        return 5, '3.20', 'По п. 3.20 после апелляции балл может остаться прежним, снизиться ' \
                          'или вырасти. Сопоставь строку своей работы с критерием.'
    if (re.search(r'сколько (?:\w+ )?(?:мин|час|времени|дл)|длит', q) and re.search(r'\bтур|финал|этап', q)
            and not re.search(r'ехать|дорог|регистр|апел|провер', q)):
        return 4, '3.8', 'По п. 3.8 на первый тур финала отводят до 40 минут, на второй до 180. ' \
                         'Точную длительность объявляют отдельно.'
    if (re.search(r'втор\w*|\b2(?:-?\w{1,2})? тур|порог|40\s*%', q) and re.search(r'провер|порог|балл|набра|допус|\d+ из \d+|40\s*%', q)
            and not re.search(r'документ|регистр|калькулятор', q)):
        reply = 'По п. 3.7.2 второй тур финала проверяют, если за первый тур набрано не меньше ' \
                '40% максимума, ровно 40% тоже подходит. Это допуск к проверке, а не порог диплома.'
        hits = FRACTION.findall(SEASON.sub(' ', q))  # «2026/27» — сезон, а не дробь
        about_first = re.search(r'перв\w*|1[- ]?м?\s*тур|1 тур', q)
        if len(hits) == 1 and about_first and not re.search(r'диплом|приз[её]р|проход', q):
            n, total = map(int, hits[0])
            if 0 <= n <= total and total > 0:
                ok = 5 * n >= 2 * total
                reply += ' %d из %d: это %s 40%%, второй тур %s.' % (
                    n, total, 'не меньше' if ok else 'меньше',
                    'проверят' if ok else 'по этому правилу проверять не будут')
        return 3, '3.7.2', reply
    if re.search(r'(?:пис|участв|выбр|выбир|смен|помен|выступ|старш)\w*[^.?!]{0,30}класс|класс\w*\s+участи|за\s+(?:\d+\D{0,3}|\w+ )класс', q) \
            and not re.search(r'сколько|калькулятор', q):
        return 2, '', 'Класс участия выбирают на дистанционном этапе, от 7 до 11, и он ' \
                      'сохраняется на финале.'
    return None, '', ''


def _jury43_rule(q):
    """(страница, пункт, ответ) по схеме проверки задачи 4.3 регионального этапа ВсОШ 2024/25.

    Условие на листе 19 файла, схема проверки и примечание на листе 20 (внизу документа
    напечатано 18 и 19). Итоговый балл не называем: его ставят по всей работе.
    """
    tail = ' Итоговый балл по одному вопросу не называю: первый банк, срок первого вклада, ' \
           'расчёты и объяснения проверяют отдельно.'
    if re.search(r'перв\w* год|раньше|кажд\w* момент|на каждом|срок\w* вклада|тоже потол|тот же потол', q):
        return 20, 'примечание', 'Ограничение в этой задаче проверяют на конец второго года. ' \
            'Если его поставить раньше, можно исключить выгодный план. В примечании жюри отдельно ' \
            'просит проверять такие решения по схеме и ставить частичный балл за верные расчёты, ' \
            'например за выбор срока вклада в Ох-банк.' + tail
    reply = 'По схеме проверки весь отрезок приводить не нужно: достаточно одного корректного ' \
            'распределения денег на второй год и объяснения, почему оно подходит, с проверкой ' \
            'итоговой суммы отдельно в каждом банке (не больше 1,4 млн).'
    if re.search(r'поровну|поровн|1[,.]18|поплам', q):
        reply += ' В варианте поровну через год в каждом банке по 1,18 млн, к концу второго года ' \
                 'по 1,298 млн: обе суммы надо сравнить с ограничением из условия.'
    return 20, 'схема проверки', reply + tail


def _vp_rule(q, original):
    """(страница, пункт, ответ) по положению «Высшей пробы» от 07.05.2026, пп. 3.14–3.15."""
    if DANO.search(original):
        return 7, '3.14', 'ДАНО относится к профилю «Анализ данных». По п. 3.14.2 без отбора на ' \
            'заключительный этап допускают дипломантов прошлого года по тому же профилю, ' \
            'продолжающих обучение. По п. 3.14.3 для других олимпиад и конкурсов есть ' \
            'перечень, его утверждает оргкомитет каждый год. По одному диплому ДАНО отбор по ' \
            'экономике не пропускать, пока это не подтверждено перечнем этого года. Какой год и ' \
            'какая номинация в дипломе? Персональные данные не нужны.'
    return 7, '3.14.2, 3.15', 'Регистрация нужна. По п. 3.14.2 дипломанты прошлого года по тому ' \
        'же профилю, продолжающие обучение в школе, допускаются к заключительному этапу без ' \
        'отборочного. По п. 3.15 задания у них для следующего класса по отношению к году ' \
        'диплома. Порядок регистрации для дипломантов на странице организатора. Это допуск к ' \
        'олимпиаде, а не льгота при поступлении: у вуза свои правила.'


def _requisites(doc, q, original):
    """Сверка реквизитов вопроса с документом: (статус, пояснение) или None, если сходится."""
    seasons = seasons_in(q)
    if len(seasons) > 1:
        return 'clarify', 'В вопросе два сезона, а у каждого свой документ. Спроси про один.'
    if 'grade' in doc:  # документ одного класса, этапа и сезона
        if DOC_TYPE.search(q):
            return 'clarify', '4.3 в этом документе это номер задачи о вкладах в комплекте ' \
                '2024/25, а не пункт регламента. Про регламент и калькулятор нужен другой документ.'
        if GRADE_RANGE.search(original):
            return 'clarify', 'Документ только для %d класса. Назови один класс, в котором ' \
                'писал этап.' % doc['grade']
        if not DEPOSIT_CUE.search(q):
            return 'clarify', 'Схема 4.3 про вклады в два банка. Уточни, о какой части решения ' \
                'вопрос: распределение денег, ограничение суммы или срок вклада.'
        season = seasons.pop() if seasons else ''
        if season and season != doc['season']:
            return 'other_year', 'Есть вычитанный документ только за %s. Для %s нужен его ' \
                'документ, схему 2024/25 не переношу.' % (doc['season'], season)
        grades = grades_in(original)
        if grades and grades != {doc['grade']}:
            return 'clarify', 'Документ только для %d класса. Пришли точное условие и ссылку ' \
                'на документ своего класса.' % doc['grade']
        if not season or not grades or not re.search(r'регион', q):
            return 'clarify', 'Номер 4.3 есть в разных комплектах. Уточни этап, сезон и класс, ' \
                'например «региональный этап 2024/25, 10 класс».'
        if PLACEMENT.search(q):
            return 'clarify', 'Схема проверки отвечает, хватит ли одного распределения и когда ' \
                'сверять ограничение. Какой банк выгоднее, по ней не проверяю: это ход решения, ' \
                'его разберём отдельно. Документ по ссылке.'
        return None
    # Положение ВП: только допуск дипломантов (пп. 3.14–3.15) и только сезон редакции.
    other = [y for y in BARE_YEAR.findall(SEASON.sub(' ', q))
             if y not in doc['season'].replace('/', ' 20').split()]
    season = seasons.pop() if seasons else ''
    if (season and season != doc['season']) or other:
        return 'other_year', 'Есть вычитанная редакция положения только для %s (от 07.05.2026). ' \
            'Для %s нужен документ того сезона, новую редакцию к нему не переношу.' % (
                doc['season'], season or other[0])
    if not VP_DIPLOMA.search(q) or VP_OUTSIDE.search(q):
        return 'clarify', 'По положению ВП проверяю только допуск дипломантов без отбора ' \
            '(пп. 3.14–3.15). Сроки, стоимость регистрации и что взять на тур смотри на ' \
            'странице организатора.'
    return None


def _empty(season=''):
    return {'document_id': '', 'url': '', 'page': None, 'checked_at': None, 'season': season,
            'status': 'unknown', 'evidence': '', 'point': '', 'links': [], 'note': ''}


def ask(question, season='', fetcher=None, previous=''):
    """Вопрос сотрудника о правиле сезона → ответ по живому документу реестра.

    `previous` — предыдущий вопрос о той же задаче: продолжение («а если…») наследует
    его реквизиты, пока не названа другая олимпиада.
    """
    import hashlib

    original = question or ''
    q = original.lower().replace('ё', 'е')
    doc_id = route(q, original)
    stated = seasons_in(q)
    if season and stated and season not in stated:
        # Поле сезона и текст вопроса расходятся: уточняем до обращения за документом.
        return dict(_empty(season), status='clarify',
                    note='Сезон в поле (%s) и в тексте (%s) разный. Какой из них нужен?'
                    % (season, ', '.join(sorted(stated))))
    if ADMISSION.search(q):
        # БВИ и льготы задаёт вуз: даже при дипломе ВП сначала вуз, программа, год и диплом.
        return dict(_empty(season), status='clarify',
                    note='Льготы при поступлении задаёт вуз, а не регламент олимпиады. Назови вуз, '
                    'программу, год приёма и точный диплом.')
    if OTHER_SUBJECT.search(q) and 'эконом' not in q:
        return dict(_empty(season), status='clarify',
                    note='В реестре документы только по экономике. Для другого предмета нужен '
                    'его документ.')
    if doc_id is None and previous and not NEW_TOPIC.search(q):
        # Продолжение наследует только недостающие реквизиты прежнего вопроса и только без
        # новой темы: школа, другой этап, другой номер или олимпиада — новый вопрос.
        doc_id = route(previous, previous)
        if doc_id:
            original = previous + ' ' + original
            q = original.lower().replace('ё', 'е')
    out = {'document_id': doc_id or '', 'url': '', 'page': None, 'checked_at': None,
           'season': season or season_of(q) or '', 'status': 'unknown', 'evidence': '',
           'point': '', 'links': [],
           'note': 'Уточни олимпиаду и сезон. Вне реестра документов поиск закрыт.'}
    if doc_id is None:
        if len(seasons_in(q)) > 1:
            out.update(status='clarify', note='В вопросе два сезона, а у каждого свой документ. '
                                              'Спроси про один.')
        elif ADMISSION.search(q):
            out.update(status='clarify', note='Льготы при поступлении задаёт вуз, а не регламент '
                       'олимпиады. Назови вуз, программу, год приёма и точный диплом.')
        return out
    doc = REGISTRY[doc_id]
    out['url'] = doc['url']
    out['links'] = [{'title': t, 'url': u} for t, u in doc.get('links', ())]
    if doc_id != 'mos-econ-2026-27':
        return _ask_doc(doc_id, doc, q, original, out, fetcher)
    season = out['season']
    if season != doc['season']:
        out.update(status='other_year' if season else 'clarify',
                   note='Есть вычитанная редакция только за %s. %s' % (
                       doc['season'], 'Для другого сезона нужен его документ.' if season
                       else 'Укажи сезон, например 2026/27.'))
        return out
    try:
        kind, raw = (fetcher or fetch_document)(doc_id)
    except (Refused, urllib.error.URLError, OSError, ValueError):
        out.update(status='offline', note='Документ не открылся. Новые сведения не подтверждены.')
        return out
    out['checked_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    if kind != doc['kind'] or hashlib.sha256(raw).hexdigest() != doc['sha256']:
        out.update(status='conflict', note='Редакция документа изменилась после вычитки. '
                                           'Ответ закрыт до новой сверки человеком.')
        return out
    page, point, reply = _mos_rule(q)
    if not reply:
        out.update(status='clarify', note='По этому регламенту могу проверить класс участия, '
                                          'порог проверки второго тура, длительность и апелляцию.')
        return out
    if page is None:
        out.update(status='unknown', note=reply)
        return out
    out.update(status='found', note=reply, page=page, point=point,
               url='%s#page=%d' % (doc['url'], page),
               evidence='%s, с. %d%s' % (doc['title'], page, ', п. %s' % point if point else ''))
    return out


def _ask_doc(doc_id, doc, q, original, out, fetcher):
    """Документы R10-моста: сначала реквизиты, потом живой файл и хеш, потом правило."""
    import hashlib

    bad = _requisites(doc, q, original)
    if bad:
        out.update(status=bad[0], note=bad[1])
        return out
    out['season'] = doc['season'] if 'grade' in doc else out['season']
    try:
        kind, raw = (fetcher or fetch_document)(doc_id)
    except (Refused, urllib.error.URLError, OSError, ValueError):
        # Сети нет: показываем архивную ссылку и дату прежней вычитки, но не подтверждаем.
        out.update(status='offline', note='Документ сейчас не открылся. Прежняя вычитка %s; '
                   'по ссылке можно сверить самому, новые сведения не подтверждены.' % doc['checked'])
        return out
    out['checked_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    if kind != doc['kind'] or hashlib.sha256(raw).hexdigest() != doc['sha256']:
        out.update(status='conflict', note='Редакция документа изменилась после вычитки. '
                                           'Ответ закрыт до новой сверки человеком.')
        return out
    page, point, reply = (_jury43_rule(q) if doc_id == 'vseros-econ-reg10-2024-25'
                          else _vp_rule(q, original))
    out.update(status='found', note=reply, page=page, point=point,
               url='%s#page=%d' % (doc['url'], page),
               evidence='%s, лист %d файла, %s' % (doc['title'], page, point))
    return out
