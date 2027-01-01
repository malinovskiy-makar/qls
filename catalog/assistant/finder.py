"""Подбор задач по просьбе ученика: тема, количество, сложность, «похожую, но с…».

Без модели и за 0 ₽. Просьбу разбираем правилами на части:

* сколько задач («пять», «3», «пару»);
* тема: слова ученика → тема таксономии v2 (`problems/sections.py`) и корни
  слов для поиска по тексту;
* обязательное («с налогом», «чтобы там ещё были налоги») и нежелательное
  («вместо налога»);
* сложность: «полегче», «посложнее», «с возрастающей сложностью»;
* «похожую» у открытой задачи — её тема и список похожих из каталога;
* класс и этап («для 9 класса», «с закла ВсОШ») — мягко, по источнику задачи.

Задачи берутся только из живой выдачи каталога (`base_queryset('catalog')`):
скрытое и непроверенное ученик не увидит. Решённое учеником уходит в конец.
Что из просьбы выполнить не удалось, ответ говорит прямо.
"""
import random
import re
from collections import Counter

from django.db.models import Case, IntegerField, Q, Value, When
from django.urls import reverse

from problems.problem_types import TEST_TYPE_VALUES
from problems.sections import V2_TOPIC_NAMES

#: Слова ученика → номер темы v2. Только явные термины, без общих слов.
TOPIC_WORDS = {
    2: r'кпв|альтернативн\w* (?:издерж|стоимост)|производственн\w* возможност',
    3: r'спрос|предложени|равновеси|рыночн\w* цен',
    4: r'эластичн',
    5: r'полезност|безразличи|бюджетн\w* огранич|потребительск\w* выбор',
    6: r'издерж|фирм|производственн\w* функц|отдач\w* от масштаб',
    7: r'соверш\w* конкурен',
    8: r'монопол(?!ист\w* конк)|дискриминац|двухчастн',
    9: r'олигопол|курно|бертран|штакельберг|теори\w* игр|\bнэш|картел',
    10: r'налог|субсид|потол\w* цен|акциз|квот|пошлин|минимальн\w* (?:цен|зарплат)|\bклин',
    11: r'внешн\w* эффект|экстернал|общественн\w* благ|загрязн',
    12: r'асимметри|страхован|риск|сигнал',
    13: r'рын\w* труда|монопсон|зарплат|заработн|профсоюз',
    14: r'джини|лоренц|неравенств',
    15: r'торговл|импорт|экспорт|\bктв\b|сравнительн\w* преимущ',
    16: r'валютн|обменн\w* курс|платёжн|платежн',
    17: r'\bввп\b|\bвнп\b|национальн\w* счет|добавленн\w* стоимост',
    18: r'инфляц|\bипц\b|дефлятор',
    19: r'безработ',
    20: r'\bad\b|\bas\b|ad-as|совокупн\w* (?:спрос|предлож)|is-lm',
    21: r'фискальн|госрасход|государственн\w* расход',
    22: r'монетарн|ставк\w* цб|денежн\w* (?:масс|мульт)|центральн\w* банк',
    23: r'экономическ\w* рост|цикл',
    24: r'процент|вклад|кредит|ипотек|аннуитет',
    25: r'облигац|акци[яйи]\b|инвестиц|дисконт|\bnpv\b',
    27: r'статистик|опрос|выборк|корреляц',
    28: r'производн|парабол|вероятност|комбинатор',
}
_TOPIC_RX = {n: re.compile(rx, re.I) for n, rx in TOPIC_WORDS.items()}

#: Слово ученика уже темы: «субсидии» это не любые налоги, «Курно» не любая олигополия. Корень, который ищем в самой задаче.
NARROW = ('субсид', 'акциз', 'квот', 'пошлин', 'курно', 'бертран', 'штакельберг', 'картел', 'монопсон', 'профсоюз', 'лоренц', 'джини',
          'дискримин', 'двухчаст', 'загрязн', 'общественн', 'страхов', 'импорт', 'экспорт', 'облигац', 'ипотек', 'аннуит', 'вклад')
_GAMES = re.compile(r'теори\w* игр', re.I)

NUMBERS = {'одну': 1, 'одна': 1, 'пару': 2, 'две': 2, 'два': 2, 'три': 3, 'четыре': 4,
           'пять': 5, 'шесть': 6, 'семь': 7, 'восемь': 8, 'девять': 9, 'десять': 10,
           'несколько': 3}
COUNT = re.compile(r'\b(\d{1,2}|' + '|'.join(NUMBERS) + r')\s+(?:\w+\s+){0,2}?'
                   r'(?:задач|номер|упражнен|штук)', re.I)
LADDER = re.compile(r'по (?:порядку|возрастанию|мере) (?:роста )?сложност|по сложности|возраста\w*|по нарастающ|от (?:прост|л[её]гк)\w* к (?:сложн|трудн)|'
                    r'постепенно|лесенк', re.I)
EASIER = re.compile(r'полегче|попроще|л[её]гк\w+|прост\w+ задач|для начала|с нуля|разминк', re.I)
HARDER = re.compile(r'посложнее|потруднее|сложн\w+ (?:задач|уровн)|трудн\w+ задач|олимпиадн\w+ уровн|'
                    r'хардкор|жёстч|жестч|сложнее', re.I)
ORDER_WORDS = re.compile(r'\b(?:с\s+)?\w*(?:сложност|трудност)\w*', re.I)
SIMILAR = re.compile(r'похож|такую же|такие же|такую|аналогичн|подобн', re.I)
#: «чтобы там ещё были налоги», «но с субсидией», «только с графиком».
MUST = re.compile(r'(?:\bно\s+|\bтолько\s+|\bплюс\s+|ещё\s+|еще\s+)?'
                  r'(?:\bсо?\s+|чтобы\s+(?:там\s+)?(?:ещё\s+|еще\s+|тоже\s+|обязательно\s+)?'
                  r'(?:был\w*|бы\w*|есть|встречал\w*)\s+)([а-яёa-z-]{3,})', re.I)
INSTEAD = re.compile(r'вместо\s+([а-яёa-z-]{3,})', re.I)
#: Запрет (ревью 20.12.2026): «без налогов», «но не с налогом», «строго без квоты», «вместо квоты».
#: Запрет сильнее «с»: слово уходит в avoid и не становится ни темой, ни обязательным.
NEGATED = re.compile(r'(?:\bбез|\bне\s+со?|\bвместо|\bисключая)\s+([а-яёa-z-]{3,})', re.I)
#: «Не только с налогом» — не запрет и не обязательное: слово остаётся мягким признаком.
NOT_ONLY = re.compile(r'\bне\s+только\s+со?\s+([а-яёa-z-]{3,})', re.I)
#: «Без решения», «без ответа», «без регистрации» — про формат помощи или доступ, не про сюжет.
FORMAT_WORD = re.compile(r'решени|ответ|подсказ|разбор|регистрац|пояснени|объяснени', re.I)
GRADE = re.compile(r'(?:для\s+)?\b(7|8|9|10|11)\s*(?:-?(?:го|й)\s*)?класс', re.I)
STAGE = (('заключ', r'\bзакл\w*|финал\w*'), ('регион', r'\bрег\b|\bрега\b|регион\w*'),
         ('муницип', r'муниц\w*'), ('школьн', r'школьн\w* этап|школк\w*'))
OLYMPIAD = (('Всерос', r'всош|всерос\w*'), ('Москов', r'\bмош\b|московск\w* олимп'),
            ('Высшая проба', r'\bвп\b|высш\w+ проб\w*|вышк\w*'))

#: Слова команды и разговора: по ним не ищут.
_STOP = set('''найди найти подбери подобрать покажи дай дайте подкинь скинь открой посоветуй
хочу нужно нужна нужны надо можно мне пожалуйста плиз плз задачу задачи задач задача задачку
задачки номер номера штук похожую похожие похожая похожих такую такие такой ещё еще только
чтобы там были было была есть тоже вместо сложности сложностью возрастающей полегче посложнее
попроще потруднее простые лёгкие легкие сложные трудные класса классе класс для про что
нибудь чтонибудь чтото какие какую какой этой этот эту всош закла закл мош вышки вышка рега
муница уровня уровень олимпиады олимпиаде олимпиадные сегодня порешать потренить потренировать
есть свободный свободных часа часов минут минуты полтора неделю день дня было тему теме тем
темы связанные связанную вообще просто ответом ответами решением решениями
что-то что-нибудь кое-что какие-то какие-нибудь
разбором подсказкой решения решение ответа ответ ответы без строго совсем одну одна один две два три четыре пять
шесть семь восемь девять десять пару несколько штуки'''.split())
#: Как ученик называет то, что в условиях пишут иначе: добавочные корни для поиска.
PHRASES = (
    (r'сложени\w* (?:спрос|кривых спрос)|сложить спрос|суммарн\w* спрос|рыночн\w* спрос',
     ['суммарн', 'рыночн', 'сложен', 'групп']),
    (r'сложени\w* (?:кпв|производств)|кпв (?:двух|нескольк|четыр)', ['кпв', 'совместн', 'нескольк']),
    (r'\bклин', ['налог', 'клин']),
    (r'излиш|\bdwl\b|мертв\w* груз', ['излиш', 'потер', 'благосост']),
)


#: Просьба о НОВЫХ задачах сверх показанных.
OTHER_CUE = re.compile(r'\b(?:ещё|еще|друг\w*|нов\w*|кроме|другую|иные)\b', re.I)
#: «Ещё две посложнее»: число без слова «задачи» после «ещё».
MORE_COUNT = re.compile(r'\b(?:ещё|еще)\s+(\d{1,2}|' + '|'.join(NUMBERS) + r')\b', re.I)


def _count(text, default=3):
    m = COUNT.search(text or '') or MORE_COUNT.search(text or '')
    if not m:
        return default
    raw = m.group(1).lower()
    n = int(raw) if raw.isdigit() else NUMBERS.get(raw, default)
    return max(1, min(n, 10))


_ENDINGS = re.compile(r'(?:иями|ями|ами|ого|его|ому|ему|ыми|ими|ией|ией|ой|ей|ий|ый|ая|яя|ое|ее|ую|юю|'
                      r'ов|ев|ам|ям|ах|ях|ом|ем|ию|ия|ие|ии|ость|ости|ь|а|я|о|е|ы|и|у|ю)$')


def _stem(word):
    """Грубый корень без словаря: «фирме» → «фирм», «налогами» → «налог».

    Морфологии (pymorphy3) в боевых зависимостях нет, поэтому срезаем частые
    окончания и оставляем не короче четырёх букв. Сравнение потом — «входит ли».
    """
    word = word.lower().strip('-')
    if len(word) <= 4:
        return word
    cut = _ENDINGS.sub('', word)
    cut = cut if len(cut) >= 4 else word[:4]
    return cut[:7]


def _content_words(text):
    words = re.findall(r'[а-яёa-z][а-яёa-z-]{2,}', (text or '').lower())
    return [w for w in words if w not in _STOP and not w.isdigit()]


def parse(text):
    """Разобранная просьба: что ищем и с какими условиями."""
    text = text or ''
    # Сначала запреты: их слова вырезаются из текста до темы, обязательного и слов поиска.
    avoid = [_stem(w) for w in NEGATED.findall(text)
             if w.lower() not in _STOP and not FORMAT_WORD.match(w)]
    avoid = list(dict.fromkeys(avoid))
    text = NOT_ONLY.sub(lambda m: ' ' + m.group(1) + ' ', NEGATED.sub(' ', text))
    must = [_stem(w) for w in MUST.findall(text)
            if w.lower() not in _STOP and not GRADE.search(w) and not FORMAT_WORD.match(w)]
    must = [m for m in must if m not in avoid]
    topics = [n for n, rx in _TOPIC_RX.items() if rx.search(text)]
    order = 'ladder' if LADDER.search(text) else 'easy' if EASIER.search(text) else \
        'hard' if HARDER.search(text) else ''
    grade = GRADE.search(text)
    stage = next((key for key, rx in STAGE if re.search(rx, text, re.I)), '')
    olympiad = next((key for key, rx in OLYMPIAD if re.search(rx, text, re.I)), '')
    # Слова порядка («с возрастающей сложностью») — не тема: иначе они тянут в выдачу
    # любые задачи со словом «сложность» (проверка dev 20.12.2026).
    plain = ORDER_WORDS.sub(' ', LADDER.sub(' ', text))
    terms = list(dict.fromkeys(_stem(w) for w in _content_words(plain)))
    for rx, extra in PHRASES:
        if re.search(rx, text, re.I):
            terms += [e for e in extra if e not in terms]
    terms = [t for t in terms if t not in avoid][:8]
    return {'count': _count(text), 'topics': topics, 'terms': terms, 'must': must,
            'avoid': avoid, 'order': order, 'grade': grade.group(1) if grade else '',
            'stage': stage, 'olympiad': olympiad, 'similar': bool(SIMILAR.search(text))}


def bans(said):
    """Запреты на темы из прошлых просьб, корнями: `said` идёт от новых реплик к старым. Ученик потом сам назвал это
    слово без запрета («теперь с налогами»): запрет снят."""
    out, later = [], ''
    for text in said:
        if len(text or '') > 200:
            continue                     # это условие задачи, а не просьба о подборке
        for word in NEGATED.findall(text or ''):
            stem = _stem(word)
            if topics_in(word) and stem not in later and stem not in out and not re.search(r'\d{2}|=', text):
                out.append(stem)
        later += ' ' + NEGATED.sub(' ', text or '').lower()
    return out


def topics_in(text):
    return [n for n, rx in _TOPIC_RX.items() if rx.search(text or '')]


_BAN = re.compile(r'\b(?:без|кроме|не|ни|нет|исключ\w*|вместо|уже|только не|надоел\w*|хватит|минус|убери|помимо|избег\w*|прош[её]л\w*|прошли|решал\w*|знаю|знаком\w*|пройден\w*|достал\w*|отсутств\w*)\b', re.I)
#: Запрет, который сервер понимает целиком: «без» и одно слово, дальше конец, запятая или предлог.
_PLAIN_BAN = re.compile(r'\bбез\s+[а-яё]{4,}(?=\s*(?:$|[,.!?])|\s+(?:на|для|с|со|от|за)\s)', re.I)


def unclear_ban(text):
    """В просьбе есть отрицание, которое по словам не разобрать: такую просьбу читает модель."""
    text = text or ''
    for m in _PLAIN_BAN.finditer(text):
        # «Без картинок» каталог не проверит, «без пошлин» это ещё и тарифы: такие запреты читает модель.
        if not (re.search(r'тест|график', m.group(0), re.I) or topics_in(m.group(0))) or 'пошлин' in m.group(0).lower():
            return True
    text = _PLAIN_BAN.sub(' ', text)
    return _BAN.search(text) is not None


#: Между предлогом и узким словом стоит только имя модели или кривой: «на модель Курно», «на кривую Лоренца».
_LINK = r'(?:(?:модел|крив|ценов|равновеси|коэффициент|индекс|дуопол|международн)\w*\s+)?'


def loose_narrow(text):
    """Узкое слово стоит не сразу после «на», «по», «про»: «на олигополию, Курно достал». Зачем оно, решает модель."""
    text = _PLAIN_BAN.sub(' ', text or '')
    return any(len(re.findall(w, text, re.I)) != len(re.findall(r'\b(?:на|по|про)\s+' + _LINK + w, text, re.I)) for w in NARROW)


def topical(req, text):
    """Просьба с одной темой для поиска без модели: (разбор, узкие слова темы).

    Слова самой темы из поиска убираем: тему задаёт отметка, а «внешние эффекты» по корню «эффект» приводили
    «эффективнее». Этап и олимпиаду ищем по отметке, а не по слову «регион» в условии."""
    text = NEGATED.sub(' ', text)
    low = text.lower()
    narrow = [w for w in NARROW if w in low and w not in req['avoid']] + (['игр'] if _GAMES.search(text) else [])
    plain = text
    for rx in [_TOPIC_RX[n].pattern for n in req['topics']] + [rx for _, rx in STAGE + OLYMPIAD]:
        plain = re.sub(r'(?:%s)\w*' % rx, ' ', plain, flags=re.I)
    rest = parse(plain)
    left = set(rest['terms'])
    # Соседнее прилагательное темы («ценовая дискриминация», «теория игр») тоже часть её названия.
    name = ' '.join(V2_TOPIC_NAMES[n] for n in req['topics'] if n in V2_TOPIC_NAMES).lower()
    must = [m for m in req['must'] if m in rest['must']]       # «с региона» это этап, а не слово условия
    return dict(req, must=must, terms=[t for t in req['terms'] if t in left and t[:5] not in name]), narrow


def _has(problem_text, stem):
    return stem in problem_text


def _difficulty_key(order, current_level):
    def key(item):
        level = item['p'].difficulty
        # Задача без оценки сложности идёт в конец: в лесенке «от простой к сложной»
        # она без звёзд посередине сбивала порядок (показ 20.12.2026).
        if order in ('ladder', 'easy'):
            return (level is None, level or 0)
        if order == 'hard':
            return (level is None, -(level or 0))
        return (False, 0)
    return key


def pick(text, *, user=None, current=None, count=None, minutes=None, topics=None,
         shown=None):
    """Задачи под просьбу: (список задач, разбор, заметки о том, что не вышло).

    `shown` — {номер: сложность} задач, уже показанных в этой беседе (R8, C24 и C37):
    они не повторяются, а «полегче» и «посложнее» считаются от них. Нет других —
    пустой список и заметка, а не та же выдача в новом порядке."""
    req = parse(text)
    if topics:
        req['topics'] = list(topics)
    if not (OTHER_CUE.search(text or '') or req['order'] in ('easy', 'hard')):
        # «А можно сразу три штуки по порядку?» — переформулировка, не просьба о новых.
        shown = {}
    return select(req, user=user, current=current, count=count, minutes=minutes, shown=shown)


def select(req, *, user=None, current=None, count=None, minutes=None, shown=None):
    """Подбор по разобранной просьбе (поля как у `parse`): (задачи, разбор, заметки).

    Новый помощник зовёт его прямо, без слов ученика: условия называет модель. Необязательные
    поля: `level` — (от, до) по сложности, `skip_topics` — номера тем, которых быть не должно,
    `broad` — разрешить подбор без темы и слов («хочу порешать без налогов»).
    """
    from catalog.filters import base_queryset

    want = count or req['count']
    notes = []
    qs = base_queryset('catalog')
    if any(a.startswith('тест') for a in req['avoid']):
        # «Без тестов» это вид задачи, а не слово в условии: «верно или неверно» слова «тест» не содержит.
        qs = qs.exclude(problem_type__in=TEST_TYPE_VALUES)
        req = dict(req, avoid=[a for a in req['avoid'] if not a.startswith('тест')])
    if current is not None:
        qs = qs.exclude(pk=current.pk)
    low, high = req.get('level') or (None, None)
    if low:
        qs = qs.filter(difficulty__gte=low)
    if high:
        qs = qs.filter(difficulty__lte=high)
    skip = [V2_TOPIC_NAMES[n] for n in req.get('skip_topics') or () if n in V2_TOPIC_NAMES]
    if skip:
        qs = qs.exclude(pk__in=qs.filter(topics__name__in=skip).values('pk'))
    shown = shown or {}
    if shown:
        qs = qs.exclude(pk__in=list(shown))
    levels = [lv for lv in shown.values() if lv is not None]
    edge = None
    if levels and req['order'] in ('easy', 'hard'):
        # Относительно показанного: строго легче самой лёгкой или сложнее самой сложной. Условие стоит
        # в запросе, до среза: единственная пятёрка под номером 402 иначе не находилась.
        edge = min(levels) if req['order'] == 'easy' else max(levels)
        wider, qs = qs, qs.filter(**{'difficulty__lt' if req['order'] == 'easy' else 'difficulty__gt': edge})
    topic_names = [V2_TOPIC_NAMES[n] for n in req['topics'] if n in V2_TOPIC_NAMES]
    current_topics = []
    similar_ids = []
    if req['similar'] and current is not None:
        current_topics = list(current.topics.values_list('name', flat=True))
        similar_ids = list(current.similar_problems.filter(pk__in=qs.values('pk'))
                           .values_list('pk', flat=True)[:30])
        # «Похожую» — по словам открытой задачи; «но с субсидией» добавится как обязательное.
        own = [_stem(w) for w in _content_words(
            (current.title or '') + ' ' + (current.statement or '')[:200]) if len(w) >= 5][:4]
        req['terms'] = list(dict.fromkeys(own + req['terms']))
    terms = list(dict.fromkeys(req['terms'] + req['must']))
    cond = Q(pk__in=similar_ids)
    for name in topic_names + current_topics:
        cond |= Q(topics__name=name)
    for stem in terms:
        for variant in {stem, stem.capitalize(), stem.upper()}:
            cond |= Q(title__icontains=variant) | Q(statement__icontains=variant)
    if not (similar_ids or topic_names or current_topics or terms):
        if not req.get('broad'):
            return [], req, notes
        # «Другое» и чистую математику без просьбы не предлагаем: «без налогов» приводило загадку о физиках и лириках.
        qs = qs.exclude(pk__in=qs.filter(topics__name__in=(V2_TOPIC_NAMES[28], V2_TOPIC_NAMES[29])).values('pk'))
        cond = Q(pk__isnull=False)
    # Точные условия — в запросе ДО среза (ревью 20.12.2026): иначе order_by(pk)[:400]
    # терял №401 с нужным признаком. Допуск и видимость по-прежнему из base_queryset.
    exact = qs.filter(cond)
    for stem in req['must']:
        exact = exact.filter(_text_q(stem))
    for stem in req['avoid']:
        # Запретное слово бывает только в последнем пункте: «рынок труда без профсоюзов» и задача 2531.
        exact = exact.exclude(_text_q(stem)).exclude(pk__in=qs.filter(_text_q(stem, 'parts__')).values('pk'))
    # Срез — по числу совпавших слов просьбы, а не по номеру (проверка dev 20.12.2026):
    # «сложение спроса» на настоящем банке давало первые 400 задач темы по номеру, и
    # задачи про суммарный спрос с большими номерами в выборку не попадали.
    hits = Value(0, output_field=IntegerField())
    for stem in terms:
        hits = hits + Case(When(_text_q(stem), then=Value(1)), default=Value(0),
                           output_field=IntegerField())
    marked = _marked(req)
    if req.get('broad') and marked is not None and exact.filter(pk__in=marked.values('problem')).exists():
        # Отметка есть хотя бы у одной: берём только такие, остальные под видом нужного этапа не идут.
        exact = exact.filter(pk__in=marked.values('problem'))
        if exact.distinct().count() < want:
            notes.append('С такой отметкой об олимпиаде, этапе или классе в каталоге больше нет.')
    ranked = (exact.distinct().annotate(hits=hits).prefetch_related('topics')
              .only('pk', 'title', 'statement', 'difficulty')
              .order_by('-hits', '?' if req.get('broad') and not terms else 'pk'))
    if req['order'] == 'ladder':
        # Лесенке нужен каждый уровень: общий срез занимали одни лёгкие. Номера и уровни берём одним запросом,
        # тексты только у отобранных: шесть запросов по уровням искали одно и то же шесть раз.
        by_level = {}
        for pk, level in ranked.values_list('pk', 'difficulty'):
            by_level.setdefault(level, []).append(pk)
        ids = [pk for level in (1, 2, 3, 4, 5, None) for pk in by_level.get(level, [])[:80]]
        found = {p.pk: p for p in base_queryset('catalog').filter(pk__in=ids).prefetch_related('topics')
                 .only('pk', 'title', 'statement', 'difficulty')}
        rows = [found[pk] for pk in ids if pk in found]
    else:
        rows = list(ranked[:400])
    if req.get('broad'):
        # Сколько таких задач каждого уровня среди отобранных: без этого модель уверяла, что «проще нет».
        req['by_level'] = {str(k): n for k, n in sorted(Counter(p.difficulty for p in rows if p.difficulty).items())}
    if not rows and edge is not None and wider.filter(cond).exists():
        notes.append('%s, чем уже показанные, по этой теме в открытом каталоге нет.'
                     % ('Задач легче' if req['order'] == 'easy' else 'Задач сложнее'))
        return [], req, notes
    if not rows:
        if req['must'] or req['avoid']:
            notes.append(relax_note(req))
        return [], req, notes
    solved = set()
    if user is not None and getattr(user, 'is_authenticated', False):
        from problems.models_platform import ProblemProgress
        solved = set(ProblemProgress.objects.filter(
            user=user, problem__in=[r.pk for r in rows],
            status__in=('solved_self', 'solved_hint')).values_list('problem_id', flat=True))
    source_hit = set()
    if marked is not None:
        source_hit = set(marked.filter(problem__in=[r.pk for r in rows]).values_list('problem_id', flat=True))
    scored = []
    for p in rows:
        body = ((p.title or '') + ' ' + (p.statement or '')).lower()
        names = {t.name for t in p.topics.all()}
        score = 3 * len(names & set(topic_names + current_topics))
        if req.get('broad') and topic_names:
            # Задача с одной темой почти всегда о ней (замер 27.12.2026: 131 из 131), с тремя уже нет.
            score += _about(p, body, req['topics']) - min(2, len(names - set(topic_names)))
        score += 2 if p.pk in similar_ids else 0
        score += sum(1 for t in req['terms'] if t in body)
        score += 2 if p.pk in source_hit else 0
        # Перепроверка после выборки: регистр и формы слова, которые запрос мог не поймать.
        has_must = (all(m in body for m in req['must'])
                    and not any(a in body for a in req['avoid']))
        level = p.difficulty
        if req['order'] == 'easy' and level is not None and level > 3:
            score -= 2
        if req['order'] == 'hard':
            base = (current.difficulty if current is not None and current.difficulty else 3)
            score += 2 if level is not None and level > base else -1
        scored.append({'p': p, 'score': score, 'must': has_must, 'solved': p.pk in solved})
    if req['must'] or req['avoid']:
        # Ближайшее под видом точного не выдаём: нет совпадений — так и говорим.
        scored = [s for s in scored if s['must']]
        if not scored:
            notes.append(relax_note(req))
            return [], req, notes
    # Равные по баллам в подборке по теме перемешиваем: иначе каждый раз выигрывали задачи с малыми номерами.
    mixed = bool(req.get('broad'))
    pool = sorted(scored, key=lambda s: (s['solved'], -s['score'], random.random() if mixed else s['p'].pk))
    if (req['grade'] or req['stage'] or req['olympiad']) and not source_hit:
        notes.append('Отметки класса или этапа у этих задач нет, подобрал по теме.')
    if req['order'] == 'ladder' and pool:
        # Лесенка раскладывает кандидатов по сложности, поэтому в неё идут только самые
        # близкие к просьбе: порог снижается, пока их меньше, чем просили. Иначе
        # слабые совпадения темы вытесняли точные (проверка dev 20.12.2026).
        floor, top = min(s['score'] for s in pool), pool[0]['score']
        cut = top
        while cut > floor and sum(1 for s in pool if s['score'] >= cut) < want:
            cut -= 1
        # Решённые по-прежнему в конце: порог считается по всем, порядок пула не меняется.
        pool = [s for s in pool if s['score'] >= cut]
    def choose(pool):
        if req['order'] == 'ladder':
            # По лучшей задаче каждого уровня, решённые только для добора.
            chosen = _spread([s for s in pool if not s['solved']], want)
            return (chosen + _spread([s for s in pool if s['solved']], want - len(chosen)))[:want]
        chosen = pool[:max(want * 3, want)]
        return (sorted(chosen, key=_difficulty_key(req['order'], None)) if req['order'] else chosen)[:want]

    chosen = choose(pool)
    for _ in range(want):
        # Одна задача лежит в банке из двух источников: вторую убираем и берём следующую.
        twin = _twin(chosen)
        if twin is None:
            break
        pool = [s for s in pool if s is not twin]
        other = choose(pool)
        if len(other) < len(chosen):
            break                        # заменить нечем: лучше похожая, чем пустое место
        chosen = other
    if req.get('broad') and topic_names and req['order'] == 'ladder' and len(chosen) >= 4:
        chosen = _with_joint(chosen, scored, set(topic_names), req['topics'])
    if minutes:
        if req['order'] == 'ladder':
            chosen = sorted(chosen, key=_difficulty_key('ladder', None))     # сначала короткие: длинная съедала всё время
        chosen = _fit(chosen, minutes)
    if req['order'] == 'ladder':
        chosen = sorted(chosen, key=_difficulty_key('ladder', None))
    if len(chosen) < want and not minutes:
        notes.append('Нашлось только %d.' % len(chosen))
    if req['order'] == 'ladder' and chosen:
        # Проверка dev 20.12.2026: у четырёх задач из пяти сложность не оценена, а ответ
        # обещал «от простой к сложной». Порядок обещаем, только если его есть по чему строить.
        unknown = sum(1 for c in chosen if c['p'].difficulty is None)
        if unknown:
            notes.append('У %d из %d сложность не оценена, они в конце.' % (unknown, len(chosen)))
        if len(chosen) - unknown < 2:
            req = dict(req, order='')
    return [c['p'] for c in chosen], req, notes


def _words_of(problem):
    return set(re.findall(r'[а-яёa-z]{3,}|\d+', (problem.statement or '').lower()))


def _twin(chosen):
    """Задача, условие которой почти совпадает с одной из выбранных раньше неё, или None."""
    seen = []
    for s in chosen:
        own = _words_of(s['p'])
        if any(len(own & w) >= 0.6 * len(own | w) for w in seen if len(own) > 5 and w):
            return s
        seen.append(own)
    return None


def _with_joint(chosen, scored, wanted, topics):
    """В подборке по теме последней стоит сложная задача на стыке тем: одни задачи «чисто про тему» к олимпиаде
    не готовят. Берём только ту, где о теме говорит само условие."""
    def names(s):
        return {t.name for t in s['p'].topics.all()}

    def joint(s):
        return wanted <= names(s) and 1 <= len(names(s) - wanted) <= 2
    if any(joint(s) for s in chosen):
        return chosen
    last = max(chosen, key=lambda s: s['p'].difficulty or 0)
    fit = [s for s in scored if joint(s) and s['must'] and not s['solved'] and s not in chosen
           and (s['p'].difficulty or 0) >= max(4, last['p'].difficulty or 0)
           and _about(s['p'], ((s['p'].title or '') + ' ' + (s['p'].statement or '')).lower(), topics) > 0]
    random.shuffle(fit)
    for s in sorted(fit, key=lambda s: -s['score']):
        out = [x for x in chosen if x is not last] + [s]
        if _twin(out) is None:
            return out
    return chosen


def _about(problem, body, topics):
    """Говорит ли сама задача о просимой теме. Тем у задачи бывает три, и на «монополию» приходили «Братья-олигополисты»:
    отметка темы у них есть, а задача о другом. Слово темы в тексте добавляет, чужая тема в названии отнимает."""
    asked = [n for n in topics if n in _TOPIC_RX]
    if not asked:
        return 0
    if any(_TOPIC_RX[n].search(body) for n in asked):
        return 2
    name = (problem.title or '').lower()
    return -2 if any(rx.search(name) for n, rx in _TOPIC_RX.items() if n not in topics) else 0


def _marked(req):
    """Привязки, где названные олимпиада, этап и класс стоят вместе, или None, если их не называли."""
    from problems.models import SourceReference

    if not (req['grade'] or req['stage'] or req['olympiad']):
        return None
    refs = SourceReference.objects.all()
    if req['grade']:
        refs = refs.filter(grade__contains=req['grade'])
    if req['stage']:
        refs = refs.filter(Q(stage__icontains=req['stage']) | Q(stage__icontains=req['stage'].capitalize()))
    if req['olympiad']:
        refs = refs.filter(Q(source__name__icontains=req['olympiad']) |
                           Q(source__name__icontains=req['olympiad'].lower()))
    return refs


def _text_q(stem, where=''):
    """Признак в названии или условии; варианты регистра — для SQLite, где icontains
    не сворачивает кириллицу."""
    q = Q()
    for variant in {stem, stem.capitalize(), stem.upper()}:
        q |= Q(**{where + 'statement__icontains': variant})
        if not where:
            q |= Q(title__icontains=variant)
    return q


def relax_note(req):
    """Честный пустой ответ: что именно не нашлось и какое ОДНО условие можно ослабить."""
    bits = ['с «%s»' % m for m in req['must']] + ['без «%s»' % a for a in req['avoid']]
    first = bits[0]
    return ('Задач %s в открытом каталоге не нашлось, ближайшие под видом точных не показываю. '
            'Могу ослабить одно условие, например убрать «%s». Написать, если так подойдёт?'
            % (' и '.join(bits), first))


def _spread(items, want):
    """Лесенка: по одной задаче каждого уровня, потом добор."""
    seen, first, rest = set(), [], []
    for item in items:
        level = item['p'].difficulty
        (rest if level in seen else first).append(item)
        seen.add(level)
    return (first + rest)[:want]


#: Минуты на задачу по сложности: грубая оценка для плана на день.
MINUTES = {1: 8, 2: 12, 3: 18, 4: 25, 5: 35, None: 15}


def minutes_of(text):
    """«Полтора часа» → 90, «40 минут» → 40, «два часа» → 120. Нет — None."""
    text = (text or '').lower()
    if re.search(r'полтора час', text):
        return 90
    m = re.search(r'(\d{1,3})\s*(?:мин|минут)', text)
    if m:
        return int(m.group(1))
    m = re.search(r'(\d{1,2}|один|два|две|три|четыре|пять)?\s*час', text)
    if m:
        raw = m.group(1) or '1'
        n = int(raw) if raw.isdigit() else {'один': 1, 'два': 2, 'две': 2, 'три': 3,
                                            'четыре': 4, 'пять': 5}[raw]
        return 60 * n
    return None


def _fit(items, minutes):
    """Сколько влезает во время ученика. Не влезает ни одна — одна самая короткая."""
    out, left = [], minutes
    for item in items:
        cost = MINUTES.get(item['p'].difficulty, 15)
        if cost <= left:
            out.append(item)
            left -= cost
    if not out and items:
        out = [min(items, key=lambda i: MINUTES.get(i['p'].difficulty, 15))]
    return out


def title(problem):
    """Название для карточки, без звёзд сложности."""
    title = (problem.title or '').strip()
    if re.fullmatch(r'\(.*\)', title):
        # «(Рэм Бахарев)» в поле названия — автор, а не название: берём начало условия.
        title = ''
    if len(title) > 72:
        # Длинное название в банке бывает обрезано посреди слова («…школьников: младш»):
        # режем сами по границе слова и с многоточием, как начало условия ниже.
        title = title[:72].rsplit(' ', 1)[0].rstrip(',.:;') + '…'
    if not title:
        # Обрезок условия — по границе слова, с многоточием, а не посреди слова.
        text = ' '.join((problem.statement or '').split())
        title = text if len(text) <= 64 else text[:64].rsplit(' ', 1)[0].rstrip(',.:;') + '…'
    return title


def label(problem):
    text = title(problem)
    if problem.difficulty:
        # Перед звёздами без точки: «изломами., ★★★» читалось как опечатка.
        if text.endswith('...'):
            text = text[:-3].rstrip() + '…'
        elif text.endswith('.'):
            text = text[:-1]
        # После «?», «!» и многоточия запятая лишняя: «Страховая асимметрия? ★★★★★».
        text += (' ' if text.endswith(('?', '!', '…')) else ', ') + '★' * problem.difficulty
    return text


def action(problem):
    return {'id': 'p%d' % problem.pk, 'label': label(problem), 'problem_id': problem.pk,
            'href': reverse('catalog:problem_detail', args=[problem.pk])}


def catalog_action(text, topics=None):
    """Ссылка в каталог по словам реплики; без слов — по теме разговора, если она есть."""
    from urllib.parse import urlencode
    terms = ' '.join(_content_words(text)[:4])
    if not terms and topics and topics[0] in V2_TOPIC_NAMES:
        terms = V2_TOPIC_NAMES[topics[0]]
    href = reverse('catalog:problem_list') + ('?' + urlencode({'q': terms}) if terms else '')
    return {'id': 'catalog', 'label': 'Искать в каталоге', 'href': href}


def describe(req):
    """Коротко, что поняли из просьбы: тему и порядок."""
    bits = []
    if req['topics']:
        bits.append('тема «%s»' % V2_TOPIC_NAMES[req['topics'][0]])
    if req['must']:
        bits.append('обязательно: %s' % ', '.join(req['must']))
    if req['avoid']:
        bits.append('без: %s' % ', '.join(req['avoid']))
    if req['order'] == 'ladder':
        bits.append('от простой к сложной')
    elif req['order'] == 'easy':
        bits.append('полегче')
    elif req['order'] == 'hard':
        bits.append('посложнее')
    return '; '.join(bits)


def plan_set(text, *, user=None, minutes=None, topics=None):
    """Задачи на сегодня под время ученика. Тема из реплики (или из прошлой реплики
    этой ветки: `topics`), иначе — то, что не вышло."""
    minutes = minutes or minutes_of(text) or 60
    # В плане ищем только по названной теме: «три часа и ноль рублей» — не тема.
    if parse(text)['topics'] or topics:
        found, req, notes = pick(text, user=user, count=8, minutes=minutes, topics=topics)
        if found:
            return found, minutes, 'по теме из твоего сообщения'
    weak = []
    if user is not None and getattr(user, 'is_authenticated', False):
        from problems.models_platform import ProblemProgress
        weak = list(ProblemProgress.objects.filter(user=user, status='failed')
                    .values_list('problem__topics__name', flat=True)[:20])
    weak = [w for w in weak if w]
    if weak:
        inv = {name: n for n, name in V2_TOPIC_NAMES.items()}
        numbers = [inv[n] for n in dict.fromkeys(weak) if n in inv][:2]
        found, _, _ = pick('полегче', user=user, count=8, minutes=minutes, topics=numbers)
        if found:
            return found, minutes, 'темы, где недавно не получилось'
    # Ничего не известно: разминка по главным темам микро от простого к сложному.
    found, _, _ = pick('полегче', user=user, count=8, minutes=minutes, topics=(3, 4, 6, 8, 10))
    if not found:
        from catalog.filters import base_queryset
        rows = [{'p': p} for p in base_queryset('catalog').order_by('difficulty', 'pk')[:8]]
        found = [r['p'] for r in _fit(rows, minutes)]
    return found, minutes, 'базовые темы, от простого к сложному'
