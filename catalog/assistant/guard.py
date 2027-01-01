"""Проверка текста помощника перед показом, по предложениям (22.12.2026).

Поток режется на куски по концам предложений и строк. Чистый кусок уходит на экран байт в байт.
Что проверяется:

* число из эталона, которого не было ни в условии, ни у ученика, — пока ученик прямо не
  попросил полный разбор (`closed`). Такой кусок не показываем, ход просит модель продолжить без него;
* балл за работу: помощник их не ставит никогда;
* иероглифы и английское слово посреди русской фразы: один раз просим модель сказать иначе, дальше
  иероглифы вырезаем, а остальное показываем, чтобы не обрывать ответ;
* неверное числовое равенство в формуле («$120/4 = 40$»): один раз просим пересчитать, если это не цитата
  ученика и не разговор об ошибке;
* рассуждение вслух («то есть 60? Нет, проверь»): один раз просим сказать начисто;
* служебные слова («серверная проверка строк», имя поля) вырезаем;
* сноска `[n]` без источника и адрес, которого сервер не давал, просто вырезаются.

Длина ответа, число вопросов и нечётный `$` причиной отказа не бывают.
"""
import re

from . import algebra, calc

#: Знаки, после которых кусок можно отдавать: конец строки или предложения.
_EDGE = re.compile(r'\n+|(?<=[.!?…])\s+')
#: Без конца предложения держим не больше стольких знаков, потом режем по пробелу.
HOLD_MAX = 300
SLIPS_MAX = 2      # столько раз просим модель пересказать место с неверным счётом
_TAIL = 40

_NUM = r'\d+(?:[.,]\d+)?(?:/\d+(?:[.,]\d+)?)?'
_ALONE = re.compile(r'(?<![\d.,/])' + _NUM + r'(?![\d/])(?![.,]\d)')
#: Одна цифра бывает где угодно («шаг 2», «2 фирмы»), поэтому важно, что рядом слово итога.
_RESULT = r'(?:=|≈|\\approx|\bответ\w*|\bполуч\w*|\bвыход\w*|\bвыйдет|\bравн\w*|\bсостав\w*|\\boxed)\W{0,12}$'
_GRADE = re.compile(
    r'(?:постав\w+(?:\s+бы)?|ставлю|(?:я\s+)?дал\w?\s+бы|\bдам|оцен(?:ю|иваю|ил\s+бы)|(?:ты\s+)?получишь|'
    r'твоя\s+оценка|заслуживает\w*)\W+(?:(?!не\b)[а-яё]+\W+){0,4}?\d+(?:\W+балл|\W+из\s+\d+|\s*/\s*\d+|\W*$|\W*[.!,])', re.I)
#: Балл за всю работу: он один. «Итого 2/3 дохода» и «2 из 3 баллов за первый пункт» сюда не относятся.
_IN_ALL = re.compile(r'(\bитого|\bв\s+сумме|\bвсего|\bза\s+(?:всю\s+)?(?:работу|решение|задачу)|\bобщий\s+балл)'
                     r'\W+(?:(?!не\b|по\b)[а-яё]+\W+){0,4}?(\d+(?:[.,]\d+)?)(\s+балл\w*)?\s*(?:из|/)\s*(\d+(?:[.,]\d+)?)'
                     r'(?!\s*\d)(\s+балл\w*\b)?', re.I)
_PART = re.compile(r'\s+(?:за|по|в)\s+(?!вс[юеё]|работ|решени|задач|итог)', re.I)
_END = re.compile(r'\W*(?:$|[.!;,]\s|\n)')
_GRADE_MEANS = re.compile(r'балл|оцен|постав|ставлю|\bдам\b', re.I)
#: Балл за работу другими словами: «итого 8 баллов из 10», «ты получишь 8 из 10», «оценка: 8/10», «тянет на 8 баллов».
_MARK = re.compile(r'(?:\b(?:итого|ты\s+(?:получ|набер|набр)\w+|за\s+(?:(?:эту|твою|вс[юё]|тво[её]|это)\s+)*(?:работу|решение)(?:\s+(?:будет|выходит|поставят|дадут))?|(?:твоя\s+)?оценка(?:\s+(?:работы|решения))?)'
                   r'\W+(?:(?:примерно|около|где-то|скорее\s+всего)\s+)?\d+(?:[.,]\d+)?\s*(?:балл\w*(?:\s*(?:из|/)\s*\d+)?|(?:из|/)\s*\d+(?:\s+балл\w*|\W*$))|'
                   r'\bтян(?:ет|ут)\s+(?:\w+\s+)?на\s+(?:\w+\s+)?\d+(?:[.,]\d+)?\s*(?:балл|из\s*\d))', re.I)
_NUMBER = re.compile(r'\d+(?:,\d+)?')
_OUT_OF = re.compile(r'(\d+(?:,\d+)?)(?:\s+балл\w*)?\s*(?:из|/)\s*(\d+(?:,\d+)?)', re.I)
_TOP = re.compile(r'(?:максимум\w*|возможн\w+|\bдо)\W+(\d+(?:,\d+)?)', re.I)
_MATH = re.compile(r'(\$\$[^$]*\$\$|\$[^$\n]*\$)')
_GLYPH = r'[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff]'
_GLYPHS = re.compile(_GLYPH + '+')
# Английское слово среди русских: строчное, без скобок, кавычек, курсива, точки адреса и дефиса рядом.
_FOREIGN = re.compile(r"[a-zA-Z]{2,}['’]?[а-яё]+\b|\b[А-Яа-яЁё]+[a-zA-Z]{2,}|[А-Яа-яЁё]{2}[a-zA-Z](?:[А-Яа-яЁё]|\b)|(?<=[а-яё] )[a-z]{4,}(?=[ ,.;:!?](?:[а-яё]|\s|$))"
                      # «и approaches 192, не достигая»
                      r"|(?<=[а-яё] )[a-z]{7,}(?=[ ,.;:!?][\d$−–—])"
                      # «связывающий: monopoly price выше 45», «поэтому Optimization идёт»
                      r"|(?<=[а-яё][:;,] )(?!ceteris|laissez|status)[a-z]{4,}(?=[ ,.;:!?])|\b[A-Z][a-z]{3,}(?:tion|ment|ness|ally)\b(?= [а-яё])"
                      # «elected-правительств», «-government заимствования», «price war»
                      r"|\b[a-z]{5,}-(?=[а-яё]{4})|(?<![\w)\]])-[a-z]{4,}(?= [а-яё])", re.M)
_MIXED = re.compile(r'\b[а-яё]{3,}[a-z]{2,}[а-яё]*\b', re.I)
_QUOTED = re.compile(r'`[^`]*`|\([^()]*\)|«[^»]*»|"[^"]*"|(?<!\*)\*[^*\n]+\*(?!\*)|https?://\S+|\\[a-zA-Z]+')
# Модель передумывает на глазах у ученика: «то есть 60?», «Стоп, пересчитаю». Вопрос ученику сюда не попадает.
_ALOUD = re.compile(r'^\W*(?:(?:стоп|погоди|подожди|хотя\s+нет|хм+|ой)\b\s*[,.:;!…—-]|нет,\s+(?:аккуратн|проверь|провер[юи]|пересчит|посчита|счита|ошиб|снова|ещё\s+раз))|'
                    r'^(?!.*\b(?:сколько|как\w*|что|чему|где|почему|зачем|кто|верно|правда)\b).*\b(?:то\s+есть|итого|выходит)\s[^.?!\n]{0,30}\d[^.?!\n]{0,12}\?\s*$|'
                    r'^\s*\|.*=\s*\$?\s*-?\d[\d\s.,{}]*\$?\s*\?\s*(?:\||$)', re.I)      # «| Прибыль | 900? |»: число с вопросом в ячейке таблицы
#: «Реши задачу № 98765»: номер задачи сайта посреди текста.
_TASK_NO = re.compile(r'\bзадач\w{0,3}\s+(?:под\s+)?(?:№\s*|номер\w*\s+)?(?!20\d\d\b)(\d{4,6})\b(?=\s*(?:[.,;:!?)»*]|$|(?:на|из|про|и|или)\b|[—–]))', re.I)
_FIELD = r'(?:серверн\w+\s+(?:проверк|пров)\w*|student_steps|server_checked|task_solution|closed_numbers|work_read|own_condition|think_harder|score_by_criteria|deep_work)'
_FIELDS = re.compile(_FIELD, re.I)
_INSIDE = re.compile(r'\s*\([^()\n]*' + _FIELD + r'[^()\n]*\)', re.I)
_KITCHEN = re.compile(r'[^.!?\n]*' + _FIELD + r'[^.!?\n]*[.!?]?', re.I)
_NOTE = re.compile(r' ?\[(\d{1,2})\](?!\()')
#: Рядом с такими словами неверное равенство приводят как чужую ошибку, а не утверждают.
_ABOUT_ERROR = re.compile(r'ошиб|неверн|неправ|\bне\s+(?:равн|сход|получ|выход|может)|\bа\s+не\b|\bу\s+тебя\b|\bты\b|противореч|'
                          r'должно|на самом деле|вместо|если бы|проверь|предположим|допустим', re.I)
_AGREED = re.compile(r'(?:^|[.!?]\s+|\n)\W*(?:да,\s+)?(?:(?:всё|это|у\s+тебя|ты)\s+)*(?:верно|правильно|прав\w?|согласен|всё\s+так|так\s+и\s+есть)\b', re.I)
_DENIED = re.compile(r'ошиб|неверн|неправ|\bне\b|\bно\b|\bа\b|должно|на самом деле|вместо|если бы|противореч|кроме|до\s+(?:строки|шага)|'
                     r'опечат|исправ|поправ|провер|пересчит|строк|запис|пишешь|написа|у\s+тебя\s+(?:вышло|получилось|стоит)', re.I)
_MD_LINK = re.compile(r'\[([^\]\n]*)\]\((https?://[^)\s]+)\)')
_URL = re.compile(r'https?://[^\s<>()\[\]]*[^\s<>()\[\].,;:!?»"\']')


def plain(text):
    """Числа в одном виде: `{,}`, тонкие пробелы, разряды, `\\frac`, длинный минус."""
    s = str(text or '').replace('{,}', ',').replace('−', '-').replace('\u00a0', ' ').replace('\u202f', ' ')
    s = re.sub(r'\\[dt]?frac\s*\{\s*(\d+)\s*\}\s*\{\s*(\d+)\s*\}', r' \1/\2 ', s)
    s = re.sub(r'(?<=\d)(?:\\[,; ]|\{\s\}|~)(?=\d{3}(?!\d))', '', s)
    return re.sub(r'(?<![\d.,])(\d{1,3})((?: \d{3})+)(?!\d)', lambda m: m.group(0).replace(' ', ''), s)


def _norm(number):
    def one(x):
        x = x.replace(',', '.')
        return x.rstrip('0').rstrip('.') if '.' in x else (x.lstrip('0') or '0')
    return '/'.join(one(x) for x in number.split('/'))


def numbers(text):
    """Все отдельные числа текста в одном виде: «1\\,200» → «1200», «12,50» → «12.5»."""
    return {_norm(m.group(0)) for m in _ALONE.finditer(plain(text))}


def sequence(text):
    """Те же числа по порядку, с повторами."""
    return [_norm(m.group(0)) for m in _ALONE.finditer(plain(text))]


def figures(text):
    """Числа, по которым узнаём страницу: от двух знаков, доли отдельно от просто числа («40%» и «40»)."""
    text = plain(text)
    return {n for n in numbers(text) if len(n) > 1} | {
        _norm(m.group(1)) + '%' for m in re.finditer(r'(?<![\d.,/])(\d+(?:[.,]\d+)?)\s*\\?%', text)}


def keys_of(problem):
    """Числа эталона: общий ответ и ответы пунктов."""
    if problem is None:
        return set()
    out = numbers(getattr(problem, 'answer', '') or '')
    for part in problem.parts.all():
        out |= numbers(part.answer or '')
    return out


_SHIFTS = re.compile(r'налог|субсид|пошлин|квот|\bесли\b|случа[йея]|картел|сговор|объедин|втор\w+|кажд\w+|друг\w+|нов\w+|теперь|стал\w*|дискримин\w+|\bдв(?:а|е|ух|умя|ум)\b|\bоб(?:а|е|оих|еих)\b|\b[бв]\)', re.I)


#: Второй шаг списка или следующий пункт задачи с начала строки: в намёке это уже план всего решения.
_NEXT_STEP = re.compile(r'(?:^|\n)[ \t>#*-]*(?:2[.)]|(?:часть|пункт|шаг|для части|для пункта|(?:для )?втор\w+ (?:част|задач|вопрос|пункт)\w*)\b[ *]*(?:2|b|б)?\b|(?:затем|потом|далее|после этого|наконец)\b)', re.I)
#: Намёк длиннее этого уже не намёк; первые предложения показываем всегда.
HINT_MAX, HINT_MIN = 450, 60

_DISCRIMINATION = re.compile(r'дискримин', re.I)


#: «Ответ 30», «Ответ: тридцать»: так число называют итогом, откуда бы модель его ни взяла.
_ANSWER_IS = re.compile(r'\bответ(?:ом)?\b\W{0,6}(?:(?:будет|равен|равна|получится|выйдет|это|верный|правильный|такой)\W+){0,2}'
                        r'(?:(?P<num>%s)|(?P<word>(?:ноль|один|два|три|четыре|пять|шесть|семь|восемь|девять|десять|\w+надцать|двадцать|тридцать|сорок|'
                        r'\w+десят|девяносто|сто|двести|триста|четыреста|\w+сот|тысяча)\b))' % _NUM, re.I)


class Gate:
    """Ворота одного ответа. `feed` и `flush` отдают куски, которые можно показать."""

    def __init__(self, keys=(), known='', sources=lambda: 0, links=(), closed=True, figures=None):
        self.keys, self.closed = set(keys), closed
        self.known = numbers(known)
        # Язык проверяем один раз за ответ и не проверяем, если ученик сам пишет иероглифами.
        self.language = not _GLYPHS.search(known)
        self.own_glyphs = not self.language
        self.sources, self.links = sources, links
        self.figures = figures if figures is not None else {}    # номер источника → числа его страницы
        self.bad, self.dropped, self.cited = '', '', set()
        self.sums, self.detail = True, ''        # арифметику проверяем до второй повторной попытки, формулы до первой
        self.aloud = 2                           # рассуждение вслух останавливаем дважды
        self.tasks = None                        # номера задач, которые сервер показал модели; None: не проверяем
        self.rights = set()                      # верные числа на месте неверного счёта
        self.slips, self.unproved = 0, []        # сколько раз останавливали счёт; что осталось неверным после этого
        # Равенства, которые написал ученик: повторить их, даже неверные, помощник вправе.
        self.quoted = {self._sum(pair) for parts in calc._chains(known.replace('$', ' ')) for pair in zip(parts, parts[1:])}
        self.rows = []                           # равенства условия: с ними сверяем формулы ответа
        self.shown = ''
        self.sealed, self.said = False, ''       # просили без ответа; слова самого ученика: его число назвать можно
        self.brief = False                       # намёк: показываем один шаг и останавливаем ответ
        self.grades = set()                      # (балл, максимум): что сервер сверил с критериями жюри, всего и по критериям
        self.total = None                        # из них пара за всю работу
        self._buf = ''

    def _students(self, number):
        """Это число назвал сам ученик. Совпало с закрытым: только если назвал итогом, ставка 30% из условия не в счёт."""
        text = plain(self.said)
        return any(_norm(m.group(0)) == number and (number not in self.keys or re.search(_RESULT + r'|\b(?:вышл|наш|насчит|посчит)\w*\W{0,12}$', text[:m.start()], re.I))
                   for m in _ALONE.finditer(text))

    def allow(self, text):
        """Текст, который ученик написал или увидел: его числа раскрытием не считаются."""
        self.known |= numbers(text)

    def learn(self, text):
        """Условие задачи: спрос, издержки. Два случая или налог в тексте: формулы законно меняются, не сверяем."""
        self.rows = [] if _SHIFTS.search(text) else algebra.written(text)[:12]

    @staticmethod
    def before_shift(text):
        """Равенства до первого слова о налоге, втором случае или другой фирме: там формулы ещё об одном и том же."""
        m = _SHIFTS.search(text)
        text = text[:m.start()] if m else text
        return algebra.written(text if not m else text[:max(text.rfind(x) for x in '.;\n') + 1])[:12]

    def feed(self, text):
        self._buf += text
        out = []
        while not self.bad:
            cut = self._cut()
            if not cut:
                break
            piece, self._buf = self._buf[:cut], self._buf[cut:]
            self._pass(piece, out)
        return out

    def flush(self):
        out = []
        if self._buf and not self.bad:
            piece, self._buf = self._buf, ''
            self._pass(piece, out)
        return out

    def retry(self):
        """Снова открыть ворота после повторной попытки: показанное остаётся."""
        if self.bad == 'language':
            self.language = False
        if self.bad == 'aloud':
            self.aloud -= 1
        if self.bad == 'math':
            self.slips += 1
        self.bad, self._buf = '', ''

    def mend(self, text):
        """Остановленная фраза, сказанная по-русски: идёт на её место, если это она же: те же числа и слова. None: замена не годится."""
        was, now = (set(re.findall('[а-яё]{4,}', x.lower())) for x in (self.dropped, text))
        if (not text or self._foreign(text) or sequence(text) != sequence(self.dropped)
                or len(was & now) * 2 < len(was) or len(text) > 2 * len(self.dropped) + 40):
            return None
        out, tail = [], self.dropped[len(self.dropped.rstrip()):]
        self.bad = ''
        self._pass(text.strip() + tail, out)
        return out + self.feed('')

    def _cut(self):
        last = 0
        for m in _EDGE.finditer(self._buf):
            # Пробелы в самом конце ещё могут продолжиться: ждём следующий знак.
            if m.end() < len(self._buf):
                last = m.end()
                break
        if last:
            return last
        if len(self._buf) > HOLD_MAX:
            return self._buf.rfind(' ', 0, HOLD_MAX) + 1 or HOLD_MAX
        return 0

    def _enough(self, piece):
        size = len(self.shown.strip())
        head = ('\n' if not self.shown or self.shown.endswith('\n') else ' ') + piece
        return size >= HINT_MIN and (bool(_NEXT_STEP.search(head)) or size + len(piece) > HINT_MAX)

    def _pass(self, piece, out):
        reason = 'enough' if self.brief and self._enough(piece) else self._reason(piece)
        if reason:
            self.bad, self.dropped = reason, piece
            return
        piece = self._tidy(piece)
        self.shown += piece
        if piece:
            out.append(piece)

    def _graded(self, piece):
        """Балл в предложении тот самый, что сервер сверил с критериями (score_by_criteria)."""
        if not self.grades:
            return False
        said = piece[_GRADE.search(piece).start():].replace('.', ',')      # точка дробной части, у конца фразы она не мешает
        for pair in _OUT_OF.findall(said):
            if pair not in self.grades:
                return False                     # «10 из 10», когда сверено 7 из 10
        rest = _OUT_OF.sub(' ', said)
        tops = {n for n in _TOP.findall(rest)}
        return (tops <= {top for _, top in self.grades}
                and set(_NUMBER.findall(_TOP.sub(' ', rest))) <= {score for score, _ in self.grades})

    def _other_total(self, piece):
        """Балл за всю работу назван не тем, что сверил сервер. Доля дохода и покупатели «2 из 3» это не балл."""
        for m in _IN_ALL.finditer(piece):
            head, score, word, top, word2 = m.groups()
            pair, rest = (score.replace('.', ','), top.replace('.', ',')), piece[m.end():]
            if pair == self.total or _PART.match(rest):
                continue
            if word or word2 or not re.match('итого|в|всего', head, re.I) or _END.match(rest) and (pair[1] == self.total[1] or pair in self.grades):
                return True
        return False

    def _confirmed(self, piece):
        """«Верно, 90/3 = 31» и «Да, всё верно. Цена 90/3 = 31»: ошибку ученика подтвердили, а не показали."""
        if _DENIED.search(piece):
            return False
        before = re.split(r'(?<=[.!?])\s+|\n+', self.shown.strip())[-1]
        return bool(_AGREED.search(piece) or _AGREED.search(before) and not _DENIED.search(before))

    def _reason(self, piece):
        if _GRADE.search(piece) and _GRADE_MEANS.search(piece) and not self._graded(piece):
            return 'score'
        if not self.grades and _MARK.search(plain(piece).replace('$', '').replace('*', '')):
            return 'score'                       # критериев не сверяли: балла за работу нет ни в каких словах
        if self.total and self._other_total(piece):
            return 'score'                       # «Итого 10 из 10», когда сверено 7 из 10; балл за часть назван итогом
        if self.language and self._foreign(piece):
            return 'language'
        if self.tasks is not None and {m[1] for m in _TASK_NO.finditer(piece)} - self.tasks() - self.known:
            return 'task'
        if self.aloud and self.shown and _ALOUD.search(piece.strip()):
            return 'aloud'
        agreed = '=' in piece and self._confirmed(piece)
        if self.sums and '=' in piece and (agreed or not _ABOUT_ERROR.search(piece)):
            wrong = [x for x in calc.slips(plain(piece)) + calc.plain_slips(piece) if agreed or self._sum(x) not in self.quoted]
            if wrong:
                self.detail = '; '.join('%s это %s, а не %s' % (left, real, said) for left, said, real in wrong[:3])
                self.rights |= numbers(' ; '.join(str(real) for _, _, real in wrong))
                if self.slips < SLIPS_MAX:
                    return 'math'
                if self.sealed:
                    return 'slip'                # поправку с верным числом показать нельзя, неверный счёт тоже
                self.unproved.append((piece.strip(), self.detail))     # третий раз не переспрашиваем: ученик увидит поправку сервера
        # Ценовая дискриминация: MR совпадает со спросом или своя у каждой группы, эталон простой монополии не годится.
        if self.sums and not self.slips and self.rows and '=' in piece and not _ABOUT_ERROR.search(piece) and not _DISCRIMINATION.search(self.shown + piece):
            wrong = algebra.misfit(piece, self.rows)
            if wrong:
                self.detail = 'формула «%s» спорит с определением: %s' % wrong
                return 'math'
        if not self.closed:
            return ''
        text = plain(piece)
        if self.sealed:
            m = _ANSWER_IS.search(text)
            if m and not (self._students(_norm(m['num'])) if m['num'] else m['word'].lower() in self.said.lower()):
                return 'key'
        secret = self.keys - self.known
        if not secret:
            return ''
        before = plain(self.shown[-_TAIL:])
        for m in _ALONE.finditer(text):
            number = _norm(m.group(0))
            if number not in secret:
                continue
            if len(number) > 1 or re.search(_RESULT, before + text[:m.start()], re.I):
                return 'key'
        return ''

    @staticmethod
    def _sum(slip):
        return re.sub(r'\s|[()]', '', calc._norm('%s=%s' % tuple(slip[:2])))

    @staticmethod
    def _foreign(piece):
        if _GLYPHS.search(piece):
            return True
        text = re.sub(' {2,}', ' ', ''.join(_MATH.split(piece)[::2]))
        if _MIXED.search(text):          # «регионalная» и в кавычках не слово
            return True
        return bool(_FOREIGN.search(_QUOTED.sub(' ', text)))

    def _tidy(self, piece):
        if not self.own_glyphs:
            piece = _GLYPHS.sub('', piece)
        if _FIELDS.search(piece):
            piece = _KITCHEN.sub('', _INSIDE.sub('', piece))
        said = figures(_NOTE.sub('', piece)) if self.figures else set()
        parts = _MATH.split(piece)
        for i in range(0, len(parts), 2):
            parts[i] = _NOTE.sub(lambda m: self._note(m, said), self._links(parts[i]))
        return ''.join(parts)

    def _note(self, m, said):
        n = int(m.group(1))
        if 1 <= n <= self.sources():
            right = self._source_of(n, said)
            self.cited.add(right)
            return m.group(0).replace(str(n), str(right))
        return ''

    def _source_of(self, n, said):
        """Модель путает номера: чисел фразы на странице `n` нет, а на другой открытой есть все. Ставим её."""
        if not said or n not in self.figures or said <= self.figures[n]:
            return n
        if len(said) == 1 and len(next(iter(said))) < 3:
            return n                             # «74»: на другой странице это могут быть минуты, а не балл
        return next((k for k, there in self.figures.items() if said <= there), n)

    def _links(self, text):
        if 'http' not in text:
            return text
        text = _MD_LINK.sub(lambda m: m.group(0) if m.group(2) in self.links else m.group(1), text)
        return _URL.sub(lambda m: m.group(0) if m.group(0) in self.links else '', text)
