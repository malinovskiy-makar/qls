"""Разбор позиций «под вопросом» (добивка 31.10, Д8): правила по причинам.

Модуль только РЕШАЕТ; пишет команда `review_flagged_items`. Каждое правило —
функция `rule_<имя>(ctx)` → список правок:

    {'id': задача, 'problem': {поле: новое}, 'parts': {пункт: {поле: новое}},
     'delete_parts': {копия: оставленный}, 'unflag': [причины], 'flag': [причины],
     'source': текст PDF (для ключа и вариантов из PDF), 'note': почему}

Правка текста — только вырезание, выбор одной из существующих редакций или
перенос между полями; команда прогоняет её через `olympiads.text_guard`.
`unflag` — причины, которые правило снимает: или детектор причины на этой
задаче теперь молчит («тест без ключа», а ключ уже есть), или задача сверена
с исходным PDF. Причины снимаются только у ТЕХ позиций, на которых стоят.
"""
import collections

from olympiads import parts_fix as pf

# ── stale: причина больше не верна ───────────────────────────────────────

NO_KEY = ('тест без ключа', 'очередь ВсОШ: тест без ключа')
NO_OPTIONS = ('тест без вариантов', 'очередь ВсОШ: тест без вариантов')
KEY_OUTSIDE = ('ключ теста вне вариантов',)
LABELS_REPEAT = ('повторяются метки пунктов', pf.REASON_PART_CONFLICT)
SAME_TEXT = (pf.REASON_PART_SAME_TEXT,)
MARK_REASONS = (pf.REASON_MARK_NO_OPTIONS, pf.REASON_MARK_STATEMENT, pf.REASON_MARK_PLUS,
                pf.REASON_MARK_SEVERAL, pf.REASON_MARK_NUMERIC, pf.REASON_MARK_ANSWER,
                pf.REASON_INLINE_TWICE, pf.REASON_INLINE_PARTS, pf.REASON_INLINE_OUTSIDE,
                pf.REASON_INLINE_MARKUP, pf.REASON_INLINE_GUARD,
                'отмечен вариант, но варианты не пунктами',)


class Context:
    """Задачи S4 с позициями «под вопросом»: строки задач, пункты, причины позиций."""

    def __init__(self, problem_ids=None):
        from olympiads import bank_fix as bf
        from olympiads.management.commands.dedupe_problem_parts import load_parts
        from olympiads.models import OlympiadVariantItem as Item
        from problems.models import Problem
        editable = bf.editable_ids()
        self.items = collections.defaultdict(list)
        for item in Item.objects.filter(quality=Item.Quality.FLAGGED).order_by('pk'):
            if item.problem_id in editable and (problem_ids is None or item.problem_id in problem_ids):
                self.items[item.problem_id].append(item)
        ids = list(self.items)
        self.problems = {r['id']: r for r in Problem.objects.filter(pk__in=ids).values(
            'id', 'statement', 'answer', 'problem_type', 'solution')}
        self.parts = load_parts(ids)
        self.misses = {}

    def reasons(self, pid):
        return {r for item in self.items[pid] for r in item.quality_reasons or []}


def test_key(problem, parts):
    """Ключ теста как его видит проверка: множество меток или None (ключа нет)."""
    from problems import problem_types
    from problems.answer_check import label_set, normalize_label
    kind = problem_types.test_kind(problem['problem_type'])
    if kind is None:
        return None
    if kind == problem_types.NUMERIC:
        return {'numeric'} if (problem['answer'] or '').strip() else None
    labels = {normalize_label(p['label']) for p in parts}
    marked = {normalize_label(p['label']) for p in parts if normalize_label(p['answer']) == 'верно'}
    key = marked or label_set(problem['answer'], [p['label'] for p in parts])
    return key if key and key <= labels else None


def rule_stale(ctx):
    """Снять причины, которые на задаче больше не верны (детектор молчит)."""
    from problems import problem_types
    from problems.answer_check import normalize_label
    edits = []
    for pid, problem in sorted(ctx.problems.items()):
        parts = ctx.parts.get(pid, [])
        have = ctx.reasons(pid)
        off = []
        key = test_key(problem, parts)
        numeric = problem_types.test_kind(problem['problem_type']) == problem_types.NUMERIC
        options = len(parts) >= 2 and all(pf.squeeze(p['statement']) for p in parts)
        if key and (options or numeric):
            off += [r for r in NO_KEY + KEY_OUTSIDE if r in have]
        if key and (numeric or (options and problem_types.is_test(problem['problem_type']))):
            # Числовому тесту варианты не нужны: с ответом он проверяется.
            off += [r for r in NO_OPTIONS if r in have]
        labels = [normalize_label(p['label']) for p in parts]
        if len(set(labels)) == len(labels):
            off += [r for r in LABELS_REPEAT if r in have]
        if not pf.has_repeated_text(parts):
            off += [r for r in SAME_TEXT if r in have]
        visible = pf.MARK.search(problem['statement'] or '') or any(
            pf.MARK.search(p['statement'] or '') for p in parts)
        if not visible and key:
            off += [r for r in have if r in MARK_REASONS or r.startswith(MARK_REASONS[-1])]
        if off:
            edits.append({'id': pid, 'unflag': sorted(set(off)), 'note': 'причина больше не верна'})
    return edits


RULES = {
    'stale': rule_stale,
}


# ── verify: сверка с исходным PDF ────────────────────────────────────────

import re  # noqa: E402

# Причина → (что сверять, какие страницы позиции). Очередь P1 («та же
# задача?» — пара с задачей банка) текстом не решается и сюда не входит.
VERIFY = {
    'нужен взгляд человека (needs_eyes)': ('task', 'source_pages'),
    'числа не сверены со страницей': ('task', 'source_pages'),
    'очередь ВсОШ: числа не сверены со страницей': ('task', 'source_pages'),
    'текст расходится с текстовым слоем страницы': ('task', 'source_pages'),
    'очередь ВсОШ: текст расходится с текстовым слоем страницы': ('task', 'source_pages'),
}
for _queue in ('утренняя очередь P2: ', 'в очереди проверки человеком: P2 '):
    for _what in ('дефект без правки', 'правка не принята'):
        VERIFY[_queue + _what + ' (statement)'] = ('task', 'source_pages')
        VERIFY[_queue + _what + ' (solution)'] = ('solution', 'solution_pages')
        VERIFY[_queue + _what + ' (criteria)'] = ('criteria', 'criteria_pages')

_LATEX = re.compile(r'\\[A-Za-z]+')
_MD = re.compile(r'\[\[FIGURE:[0-9a-fA-F]+\]\]|https?://\S+')
_HYPHEN = re.compile(r'(\w)[-‐‑]\s*\n\s*(\w)')
VERIFY_MIN_WORDS = 15      # короче — сверять нечего, совпадение случайно


def comparable(text):
    """Текст для сверки: без команд LaTeX, ссылок, меток рисунков и переносов."""
    from olympiads import text_guard
    clean = _MD.sub(' ', _LATEX.sub(' ', text or ''))
    return text_guard.words(clean), text_guard.numbers(clean)


def pdf_comparable(text):
    return comparable(_HYPHEN.sub(r'\1\2', text or ''))


_TOKEN = re.compile(r'[A-Za-zА-Яа-яЁё]+|\d+(?:[.,]\d+)*')
ANCHOR = 4                 # столько слов подряд задают начало и конец задачи на странице


def _tokens(text):
    return [t.lower().replace('ё', 'е').replace(',', '.') for t in _TOKEN.findall(text)]


def _find(seq, sub, start=0):
    for i in range(start, len(seq) - len(sub) + 1):
        if seq[i:i + len(sub)] == sub:
            return i
    return -1


def verify_task(ours, pdf):
    """(совпало полностью?, слов нет в PDF, чисел нет в PDF).

    Полностью — в обе стороны: (1) каждое слово и число нашего текста есть на
    странице; (2) на странице найдено окно от первых до последних слов
    нашего текста, и в окне нет ни слова, ни числа, которых нет у нас
    (иначе мы что-то потеряли). Окно не нашлось — не совпало.
    """
    words, nums = comparable(ours)
    pwords, pnums = pdf_comparable(pdf)
    miss_w, miss_n = words - pwords, nums - pnums
    if not pdf.strip() or len(words) < VERIFY_MIN_WORDS or miss_w or miss_n:
        return False, sorted(miss_w), sorted(miss_n)
    ours_t = _tokens(_MD.sub(' ', _LATEX.sub(' ', ours)))
    pdf_t = _tokens(_HYPHEN.sub(r'\1\2', pdf))
    start = _find(pdf_t, ours_t[:ANCHOR])
    end = _find(pdf_t, ours_t[-ANCHOR:], max(start, 0))
    if start < 0 or end < 0:
        return False, ['(начало или конец задачи на странице не найдены)'], []
    window = set(pdf_t[start:end + ANCHOR])
    extra = window - set(ours_t)
    return not extra, sorted('+' + w for w in extra), []


def task_text(problem, parts):
    return '\n'.join([problem['statement'] or ''] + ['{} {}'.format(p['label'], p['statement'])
                                                   for p in parts])


def rule_verify(ctx):
    """Совпало со страницей PDF полностью — снять причины сверки."""
    from olympiads import criteria, pdf_text
    from olympiads.models import OlympiadVariantItem as Item
    edits = []
    for pid, problem in sorted(ctx.problems.items()):
        have = ctx.reasons(pid) & set(VERIFY)
        if not have:
            continue
        parts = ctx.parts.get(pid, [])
        off, misses = [], {}
        for reason in sorted(have):
            what, pages = VERIFY[reason]
            if what == 'task':
                ours = task_text(problem, parts)
            elif what == 'solution':
                ours = criteria.split_solution(problem['solution'])[0]
            else:
                # Критерии лежат в решении после заголовка (`olympiads.criteria`).
                ours = criteria.split_solution(problem['solution'])[1]
            items = Item.objects.filter(pk__in=[i.pk for i in ctx.items[pid]]).select_related('variant')
            pdf = '\n'.join(pdf_text.item_text(i, pages) for i in items)
            ok, mw, mn = verify_task(ours, pdf) if ours else (False, [], [])
            if ok:
                off.append(reason)
            else:
                misses[reason] = {'words': mw[:12], 'numbers': mn[:12], 'pdf': bool(pdf.strip())}
        if off:
            edits.append({'id': pid, 'unflag': off, 'note': 'сверено с PDF'})
        elif misses:
            ctx.misses[pid] = misses
    return edits


RULES['verify'] = rule_verify


# ── keys: ключ теста из таблицы ответов исходного PDF ────────────────────

import json  # noqa: E402
import os  # noqa: E402

REASON_KEY_DIFFERS = 'ключ из PDF не совпал с ответом задачи'
KEYS_DIR = os.path.join('claude', 'finish_olymp_20261031', 'tmp', 'keys')
_NUM = re.compile(r'\d+(?:\.\d+)?')
_SPACES = re.compile(r'\s+')


def _flat(text):
    return _SPACES.sub(' ', text or '').strip()


def _label_tokens(text):
    return {t.lower() for t in re.findall(r'[A-Za-zА-Яа-яЁё]+|\d+', text or '')}


def key_proposals(directory=None):
    """{ключ пакета: предложение} из answer_<комплект>.json (разбор PDF субагентами)."""
    directory = directory or KEYS_DIR
    found = {}
    if not os.path.isdir(directory):
        return found
    for name in sorted(os.listdir(directory)):
        if name.startswith('answer_') and name.endswith('.json'):
            with open(os.path.join(directory, name), encoding='utf-8') as fh:
                data = json.load(fh)
            for ref, value in (data.get('keys') or {}).items():
                if isinstance(value, dict) and value.get('key'):
                    found[ref] = dict(value, variant=data.get('variant'))
    return found


def cross_grid(answers_text, header):
    """Таблица крестиков: строка «№ 1 2 … 20», ниже строки «<вариант>  х   х …».

    pdftotext сжимает строку заголовка, и колонки по знакам не совпадают.
    Однозначно таблица читается, только если крестиков ровно столько, сколько
    вопросов, и все стоят на разных позициях: тогда N-й крестик слева — ответ
    на вопрос N (по одному верному на вопрос). Иначе — None. Строки без
    номера варианта (баллы «2б 4б …») пропускаются.
    Возвращает {номер вопроса: [метка варианта]}.
    """
    lines = (answers_text or '').splitlines()
    top = [i for i, line in enumerate(lines) if header and line.strip() == header.strip()]
    if len(top) != 1:
        return None
    numbers = [int(n) for n in re.findall(r'\d+', lines[top[0]])]
    if numbers != list(range(1, len(numbers) + 1)):
        return None
    marks, started = [], False
    for line in lines[top[0] + 1:top[0] + 12]:
        m = re.match(r'\s*(\d{1,2})((?:\s+[хx])+)\s*$', line)
        if m:
            started = True
            marks += [(c.start(), m.group(1)) for c in re.finditer(r'[хx]', line)]
        elif started:
            break
    positions = [x for x, _ in marks]
    if len(marks) != len(numbers) or len(set(positions)) != len(positions):
        return None
    return {n: [label] for n, (_, label) in zip(numbers, sorted(marks))}


def task_block(answers_text, head, number):
    """Текст задания в PDF ответов: от строки заголовка до заголовка следующего номера."""
    lines = (answers_text or '').splitlines()
    starts = [i for i, line in enumerate(lines) if _flat(head) and _flat(head) in _flat(line)]
    if len(starts) != 1 or not number.isdigit():
        return None
    nxt = re.compile(r'^\s*(?:(?:задача|задание|вопрос)\s*№?\s*)?{}\s*[.)]'.format(int(number) + 1),
                     re.IGNORECASE)
    block = []
    for line in lines[starts[0]:starts[0] + 60]:
        if block and nxt.match(line):
            break
        block.append(line)
    return '\n'.join(block)


def check_key(proposal, item, problem, parts, answers_text, task_pdf):
    """Почему ключ нельзя принять (строка) или None — можно.

    Цитата — дословно из PDF ответов; в ней (или в строке заголовка таблицы)
    есть номер задания; каждая буква ключа — в цитате и среди меток пунктов;
    начало условия (первые слова) есть в PDF условий.
    """
    from problems import problem_types
    quote = _flat(proposal.get('quote'))
    head = _flat(proposal.get('number_quote'))
    flat = _flat(answers_text)
    if not quote or quote not in flat or (head and head not in flat):
        return 'цитаты нет в PDF ответов'
    numbers = _NUM.findall(item.number or '')
    if not numbers or not ({numbers[-1], numbers[-1].split('.')[-1]} & set(_NUM.findall(quote + ' ' + head))):
        return 'в цитате нет номера задания'
    labels = {p['label'] for p in parts}
    key = proposal.get('key') or []
    if not key or not set(key) <= labels or len(parts) < 2:
        return 'ключ не из меток вариантов'
    texts = {p['label']: p['statement'] for p in parts}

    def kinds(label):
        short = _label_tokens(texts[label]) if len(texts[label]) <= 12 else set()
        return {label.lower()} | pf._ordinal_kinds(label) | short

    if head and re.search(r'(?:^|\s)[хx](?:\s|$)', quote):
        grid = cross_grid(answers_text, proposal.get('number_quote'))
        num = int(numbers[-1].split('.')[-1])
        if not grid or num not in grid:
            return 'таблица крестиков не разобралась'
        if {k for k in grid[num]} != {label for label in key}:
            return 'в колонке задания другой ключ'
    elif head and len(re.findall(r'\d+', head)) >= 3 and not re.search(r'[а-яё]{4,}', head[12:]):
        # Таблица в две строки: номер в строке заголовка и ключ в строке
        # ответов стоят в одной колонке (одна и та же позиция).
        top = re.findall(r'\S+', head)
        row = re.findall(r'\S+', quote)
        num = numbers[-1].split('.')[-1]
        cols = [i for i, t in enumerate(top) if t.strip('.') in (numbers[-1], num)]
        if len(top) != len(row) or len(cols) != 1:
            return 'колонки таблицы ответов не совпали'
        cell = {t.lower() for t in re.findall(r'[A-Za-zА-Яа-яЁё]|\d', row[cols[0]])}
        if len(cell) != len(key) or not all(cell & kinds(label) for label in key):
            return 'в колонке задания другой ключ'
    elif head:
        # Заголовок задания («9. Какое утверждение…», «Задача 2.») и ниже —
        # «+2) …» у верных вариантов или строка «Ответ: а.». Всё — внутри
        # задания: до заголовка следующего номера.
        block = task_block(answers_text, head, numbers[-1].split('.')[-1])
        if block is None or quote not in _flat(block):
            return 'цитата не под заголовком задания'
        plus = {m.group(1).lower() for m in re.finditer(r'\+\s*([0-9A-Za-zА-Яа-яЁё]{1,2})\)', block)}
        if plus:
            if len(plus) != len(key) or not all(plus & kinds(label) for label in key):
                return 'отмеченные «+» варианты — другой ключ'
        elif not re.search(r'(?i)ответ', quote) or not all(
                kinds(label) & _label_tokens(quote) for label in key):
            return 'нет строки «Ответ» с буквой ключа'
    else:
        tokens = _label_tokens(quote)
        for label in key:
            if not kinds(label) & tokens:
                return 'буквы ключа нет в цитате'
    if not problem_types.is_test(problem['problem_type']) and problem['problem_type']:
        return 'задача не тест'
    start = _tokens(problem['statement'] or '')[:5]
    if len(start) < 3 or _find(_tokens(task_pdf), start) < 0:
        return 'начало условия не найдено в PDF условий'
    return None


def rule_keys(ctx):
    """Ключ теста из таблицы ответов PDF комплекта — в пустые поля."""
    from olympiads import pdf_text
    from olympiads.models import OlympiadVariantItem as Item
    from problems.answer_check import label_set, normalize_label
    proposals = key_proposals()
    edits = []
    for pid, problem in sorted(ctx.problems.items()):
        if not ctx.reasons(pid) & set(NO_KEY):
            continue
        parts = ctx.parts.get(pid, [])
        for item in ctx.items[pid]:
            proposal = proposals.get(item.ref_key)
            if not proposal:
                continue
            item = Item.objects.select_related('variant').get(pk=item.pk)
            answers = '\n'.join(pdf_text.text(f) for f in pdf_text.kind_files(
                item.variant, 'решени', 'ответ', 'ключ'))
            why = check_key(proposal, item, problem, parts, answers, pdf_text.item_text(item))
            if why:
                ctx.misses[pid] = {'keys': why, 'proposal': proposal}
                continue
            key = proposal['key']
            wanted = {normalize_label(k) for k in key}
            answer = (problem['answer'] or '').strip()
            if answer and label_set(answer, [p['label'] for p in parts]) != wanted:
                edits.append({'id': pid, 'flag': [REASON_KEY_DIFFERS], 'note': proposal['quote']})
                break
            part_edits = {}
            for p in parts:
                verdict = 'верно' if normalize_label(p['label']) in wanted else 'неверно'
                own = normalize_label(p['answer'])
                if own and own != verdict:
                    part_edits = None
                    break
                if not own:
                    part_edits[p['id']] = {'answer': verdict}
            if part_edits is None:
                edits.append({'id': pid, 'flag': [REASON_KEY_DIFFERS], 'note': proposal['quote']})
                break
            fields = {'answer': answer or ', '.join(key)}
            if not problem['problem_type']:
                texts = {pf._bare(p['statement']).lower() for p in parts}
                fields['problem_type'] = (pf.TYPE_MULTI if len(key) > 1 else
                                          pf.TYPE_BOOLEAN if texts <= {'верно', 'неверно'}
                                          else pf.TYPE_SINGLE)
            # Слова формата ключа банка («верно», «неверно») и метки — не новый текст.
            source = ' '.join([proposal['quote'], proposal.get('number_quote', ''),
                               'верно неверно'] + [p['label'] for p in parts])
            edits.append({'id': pid, 'problem': fields, 'parts': part_edits,
                          'unflag': list(NO_KEY + KEY_OUTSIDE), 'has_answer': True,
                          'source': source, 'note': proposal['quote']})
            break
    return edits


RULES['keys'] = rule_keys


# ── editions: пункт записан дважды разными редакциями — выбрать по PDF ───

import difflib  # noqa: E402

EDITION_MIN = 0.8          # сходство редакций: ниже — это разные пункты, не редакции


def pick_edition(first, second, pdf):
    """Какой из двух пунктов оставить (0 / 1) или None — PDF не различает.

    Оставляется редакция, которая стоит на странице PDF ЦЕЛИКОМ: все её
    слова и числа подряд, в том же порядке (без «(отмечено)» — это не текст
    задачи), — а другая так не стоит. Стоят обе или ни одна — None.
    """
    ta, tb = first['statement'] or '', second['statement'] or ''
    if difflib.SequenceMatcher(None, pf.squeeze(ta), pf.squeeze(tb)).ratio() < EDITION_MIN:
        return None
    page = _tokens(_HYPHEN.sub(r'\1\2', pdf))
    good = []
    for text in (ta, tb):
        seq = _tokens(pf.MARK.sub(' ', _MD.sub(' ', _LATEX.sub(' ', text))))
        good.append(len(seq) >= 3 and _find(page, seq) >= 0)
    if good[0] == good[1]:
        return None
    return 0 if good[0] else 1


def _same_rest(kept, gone):
    """Удалить `gone` без потерь: баллы, ответ, решение — те же или пустые."""
    return (gone['points'] in (None, kept['points'])
            and (gone['answer'] or '').strip() in ('', (kept['answer'] or '').strip())
            and pf.squeeze(gone['solution']) in ('', pf.squeeze(kept['solution'])))


def rule_editions(ctx):
    """Пункт с одной меткой дважды разными редакциями — оставить ту, что в PDF."""
    from olympiads import pdf_text
    from olympiads.models import OlympiadVariantItem as Item
    edits = []
    for pid in sorted(ctx.problems):
        if pf.REASON_PART_CONFLICT not in ctx.reasons(pid):
            continue
        groups = collections.defaultdict(list)
        for p in ctx.parts.get(pid, []):
            groups[p['label']].append(p)
        doubles = [g for g in groups.values() if len(g) > 1]
        if not doubles or any(len(g) != 2 for g in doubles):
            continue
        items = Item.objects.filter(pk__in=[i.pk for i in ctx.items[pid]]).select_related('variant')
        pdf = '\n'.join(pdf_text.item_text(i) for i in items)
        if not pdf.strip():
            continue
        remove, why = {}, None
        for first, second in doubles:
            pick = pick_edition(first, second, pdf)
            if pick is None:
                why = 'PDF не различает редакции пункта {}'.format(first['label'])
                break
            kept, gone = (first, second) if pick == 0 else (second, first)
            if not _same_rest(kept, gone):
                why = 'у второй редакции свои баллы, ответ или решение'
                break
            remove[gone['id']] = kept['id']
        if why:
            ctx.misses[pid] = {'editions': why}
            continue
        edits.append({'id': pid, 'delete_parts': remove,
                      'unflag': [pf.REASON_PART_CONFLICT], 'note': 'редакция по PDF'})
    return edits


RULES['editions'] = rule_editions


# ── solution_copy: решение начинается копией условия ─────────────────────

REASON_COPY = 'решение — копия условия с дописанным текстом'
COPY_COVER = 0.8           # копия — не меньше этой доли условия (по знакам)
_LEAD_LABEL = re.compile(r'^\(?[0-9A-Za-zА-Яа-яЁё]{1,2}[).]\s*')


def _norm_line(line):
    text = pf.MARK.sub('', (line or '').replace('**', '')).strip().lstrip('-*•+ \t')
    return pf.squeeze(_LEAD_LABEL.sub('', text.lstrip('+ '))).lower().rstrip(';.,')


def solution_copy_plan(problem, parts):
    """Правка решения, начало которого — копия условия (и пунктов), или None.

    Копия — самый длинный начальный кусок решения, все строки которого есть в
    условии или в пунктах, и он покрывает не меньше `COPY_COVER` строк
    условия. Копия вырезается; что после неё — остаётся решением. Отметки
    «(отмечено)» в копии — ключ: пишутся в пустые ответы пунктов, если
    отмеченная строка — текст ровно одного пункта; иначе правки нет.
    """
    from problems.answer_check import label_set, normalize_label
    statement, solution = problem['statement'] or '', problem['solution'] or ''
    ours = {_norm_line(line) for line in statement.splitlines()} | {
        _norm_line(p['statement']) for p in parts}
    ours.discard('')
    lines = solution.splitlines()
    cut = 0
    for n, line in enumerate(lines):
        norm = _norm_line(line)
        if norm and norm not in ours:
            break
        cut = n + 1
    copy = lines[:cut]
    covered = {_norm_line(line) for line in copy} - {''}
    need = {_norm_line(line) for line in statement.splitlines()} - {''}
    # Доля условия по знакам: служебная строка «Число» в конце условия копии не мешает.
    if not copy or not need or (sum(len(x) for x in covered & need)
                                < COPY_COVER * sum(len(x) for x in need)):
        return None
    marked = [_norm_line(line) for line in copy if pf.MARK.search(line)]
    fields, part_edits = {'solution': '\n'.join(lines[cut:]).strip()}, {}
    if marked:
        hits = [[p for p in parts if _norm_line(p['statement']) == m] for m in marked]
        if not parts or any(len(h) != 1 for h in hits):
            return None
        correct = [h[0]['label'] for h in hits]
        wanted = {normalize_label(label) for label in correct}
        answer = (problem['answer'] or '').strip()
        texts = {_norm_line(h[0]['statement']) for h in hits}
        if answer and label_set(answer, [p['label'] for p in parts]) != wanted and not (
                len(hits) == 1 and _norm_line(answer) in texts):
            return None
        for p in parts:
            verdict = 'верно' if normalize_label(p['label']) in wanted else 'неверно'
            own = normalize_label(p['answer'])
            if own and own != verdict:
                return None
            if not own:
                part_edits[p['id']] = {'answer': verdict}
        if not answer:
            fields['answer'] = ', '.join(correct)
    return {'problem': fields, 'parts': part_edits, 'has_answer': bool(marked)}


def rule_solution_copy(ctx):
    """Вырезать из решения копию условия, оставить дописанное (отметки — в ключ)."""
    edits = []
    for pid, problem in sorted(ctx.problems.items()):
        if REASON_COPY not in ctx.reasons(pid):
            continue
        parts = ctx.parts.get(pid, [])
        plan = solution_copy_plan(problem, parts)
        if plan is None:
            ctx.misses[pid] = {'solution_copy': 'копия не найдена или отметку не сопоставить'}
            continue
        source = ' '.join(['верно неверно'] + [p['label'] for p in parts])
        edits.append(dict(plan, id=pid, unflag=[REASON_COPY], source=source,
                          note='копия условия вырезана из решения'))
    return edits


RULES['solution_copy'] = rule_solution_copy


# ── markup: таблицы без разделителя, «$» валюты, текст внутри формулы ────

REASON_TABLE_SEP = 'таблица под вопросом (нет разделителя)'
REASON_DOLLAR = 'знак доллара ломает формулу'
REASON_DOLLAR_ODD = 'непарный знак доллара в формуле'
REASON_TEXT_IN_MATH = 'текст внутри формулы'
_ROW = re.compile(r'^\s*\|.*\|\s*$')
_SEP = re.compile(r'^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$')
_CYR_WORD = re.compile(r'[А-Яа-яЁё]{3,}')
_TEXT_CMD = re.compile(r'\\(?:text|mathrm|textbf|textit|mbox|operatorname)\s*\{[^{}]*\}')


def _cells(line):
    return line.strip().strip('|').count('|') + 1


def fix_tables(text):
    """Строка-разделитель после первой строки таблицы, где её нет. (новый текст, сколько, неровных)."""
    lines, out, fixed, ragged, i = (text or '').split('\n'), [], 0, 0, 0
    while i < len(lines):
        if not _ROW.match(lines[i]):
            out.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and _ROW.match(lines[j]):
            j += 1
        block = lines[i:j]
        if len(block) >= 2 and not any(_SEP.match(line) for line in block):
            if len({_cells(line) for line in block}) == 1:
                block = [block[0], '|' + '---|' * _cells(block[0])] + block[1:]
                fixed += 1
            else:
                ragged += 1
        out += block
        i = j
    return '\n'.join(out), fixed, ragged


def tables_without_separator(text):
    return fix_tables(text)[1] + fix_tables(text)[2]


def _spans(text):
    """Строчные формулы $…$ (без $$ и без экранированных \\$): [(начало, конец)]."""
    spans, start, i = [], None, 0
    t = text or ''
    while i < len(t):
        if t[i] == '\\' and i + 1 < len(t):
            i += 2
            continue
        if t.startswith('$$', i):
            end = t.find('$$', i + 2)
            i = len(t) if end < 0 else end + 2
            continue
        if t[i] == '$':
            if start is None:
                start = i
            else:
                spans.append((start, i))
                start = None
        i += 1
    return spans, start is not None


def fix_dollars(text):
    """«$» валюты («$10 в час, а … $3») → «\\$». (новый текст, сколько экранировано)."""
    t, fixed = text or '', 0
    for _ in range(20):
        spans, _odd = _spans(t)
        bad = [(a, b) for a, b in spans
               if re.match(r'\$\d', t[a:a + 2]) and _CYR_WORD.search(_TEXT_CMD.sub('', t[a + 1:b]))]
        if not bad:
            break
        a = bad[0][0]
        t, fixed = t[:a] + '\\' + t[a:], fixed + 1
    # Оставшийся без пары «$» перед числом — тоже валюта («… а ассистент — $3 в час»).
    dangling = _dangling(t)
    if dangling is not None and re.match(r'\$\d', t[dangling:dangling + 2]):
        t, fixed = t[:dangling] + '\\' + t[dangling:], fixed + 1
    return t, fixed


def _dangling(text):
    """Позиция «$» без пары (последнего открывшего) или None."""
    start, i = None, 0
    while i < len(text):
        if text[i] == '\\' and i + 1 < len(text):
            i += 2
            continue
        if text.startswith('$$', i):
            end = text.find('$$', i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        if text[i] == '$':
            start = i if start is None else None
        i += 1
    return start


def math_has_text(text):
    spans, _odd = _spans(text)
    return any(_CYR_WORD.search(_TEXT_CMD.sub('', text[a + 1:b])) for a, b in spans)


def rule_markup(ctx):
    """Механика разметки: только там, где после правки детектор молчит."""
    want = {REASON_TABLE_SEP, REASON_DOLLAR, REASON_DOLLAR_ODD, REASON_TEXT_IN_MATH}
    edits = []
    for pid, problem in sorted(ctx.problems.items()):
        have = ctx.reasons(pid) & want
        if not have:
            continue
        parts = ctx.parts.get(pid, [])
        fields, part_edits = {}, {}
        texts = [('p', f, problem[f] or '') for f in ('statement', 'solution')] + [
            (p['id'], f, p[f] or '') for p in parts for f in ('statement', 'solution')]
        after = []
        for owner, field, text in texts:
            new, _n, _r = fix_tables(text)
            new, _d = fix_dollars(new)
            after.append(new)
            if new != text:
                if owner == 'p':
                    fields[field] = new
                else:
                    part_edits.setdefault(owner, {})[field] = new
        off = []
        if REASON_TABLE_SEP in have and not any(tables_without_separator(t) for t in after):
            off.append(REASON_TABLE_SEP)
        if not any(_spans(t)[1] for t in after) and not any(math_has_text(t) for t in after):
            off += [r for r in (REASON_DOLLAR, REASON_DOLLAR_ODD, REASON_TEXT_IN_MATH) if r in have]
        if off:
            edits.append({'id': pid, 'problem': fields, 'parts': part_edits, 'unflag': off,
                          'note': 'разметка'})
        else:
            ctx.misses[pid] = {'markup': 'после правки детектор не молчит'}
    return edits


RULES['markup'] = rule_markup


# ── parts_pdf: пункты в условии — другая редакция пунктов; судья — PDF ───

def loose_block(statement, parts):
    """Блок «метка + текст» всех пунктов по порядку, тексты могут отличаться.

    Возвращает (начало, конец, [текст пункта в условии]) или None. Текст
    пункта в условии — от его метки до метки следующего пункта (у последнего —
    до пустой строки или конца). Сходство с текстом пункта — не ниже
    `EDITION_MIN`; блок кончается концом строки.
    """
    statement = statement or ''
    patterns = [pf._label_pattern(p['label']) for p in parts]
    if not parts or None in patterns:
        return None
    for first in re.finditer(r'(?m)^' + patterns[0], statement):
        pos, texts, ok = first.start(), [], True
        for k, part in enumerate(parts):
            label = re.compile(r'\s*' + patterns[k]).match(statement, pos)
            if not label:
                ok = False
                break
            if k + 1 < len(parts):
                nxt = re.compile(r'(?m)^' + patterns[k + 1]).search(statement, label.end())
                if not nxt:
                    ok = False
                    break
                end = nxt.start()
            else:
                blank = re.compile(r'\n[ \t]*\n').search(statement, label.end())
                end = blank.start() if blank else len(statement.rstrip())
            seg = statement[label.end():end]
            mine = pf.squeeze(pf._no_end_punct(pf.BALLS.sub('', seg)))
            theirs = pf.squeeze(pf._no_end_punct(pf.BALLS.sub('', part['statement'])))
            if not mine or difflib.SequenceMatcher(None, mine, theirs).ratio() < EDITION_MIN:
                ok = False
                break
            texts.append(pf.BALLS.sub('', seg).strip())
            pos = end
        if ok and pf._MEANINGFUL.search(statement[:first.start()]):
            return first.start(), pos, texts
    return None


def inserted(base, other):
    """Самая длинная вставка (в знаках без пробелов) в `other` относительно `base`."""
    a, b = pf.squeeze(base), pf.squeeze(other)
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    return max([j2 - j1 for tag, i1, i2, j1, j2 in ops if tag == 'insert']
               + [(j2 - j1) - (i2 - i1) for tag, i1, i2, j1, j2 in ops if tag == 'replace']
               + [0])


def rule_parts_pdf(ctx):
    """Блок пунктов в условии — вторая редакция пунктов: оставить ту, что в PDF, блок вырезать."""
    from olympiads import pdf_text
    from olympiads.models import OlympiadVariantItem as Item
    edits = []
    for pid, problem in sorted(ctx.problems.items()):
        if pf.REASON_SPLIT_MISMATCH not in ctx.reasons(pid):
            continue
        parts = ctx.parts.get(pid, [])
        found = loose_block(problem['statement'], parts)
        if not found:
            continue
        start, end, texts = found
        items = Item.objects.filter(pk__in=[i.pk for i in ctx.items[pid]]).select_related('variant')
        pdf = '\n'.join(pdf_text.item_text(i) for i in items)
        if not pdf.strip():
            continue
        part_edits, why = {}, None
        for part, text in zip(parts, texts):
            if pf.squeeze(pf._no_end_punct(text)) == pf.squeeze(pf._no_end_punct(
                    pf.BALLS.sub('', part['statement']))):
                continue
            pick = pick_edition({'statement': pf.BALLS.sub('', part['statement'])},
                                {'statement': text}, pdf)
            if pick is None:
                why = 'PDF не различает редакции пункта {}'.format(part['label'])
                break
            if pick == 1:
                part_edits[part['id']] = {'statement': text}
            elif inserted(pf.BALLS.sub('', part['statement']), text) > 3:
                # В условии у пункта лишний кусок (заголовок «По вертикали:»,
                # чужой вариант): вырезать его — потерять. Не трогаем.
                why = 'в условии у пункта {} лишний текст'.format(part['label'])
                break
        if why:
            ctx.misses[pid] = {'parts_pdf': why}
            continue
        new = pf.glue(problem['statement'], (start, end))
        edits.append({'id': pid, 'problem': {'statement': new}, 'parts': part_edits,
                      'unflag': [pf.REASON_SPLIT_MISMATCH], 'note': 'редакция пунктов по PDF'})
    return edits


RULES['parts_pdf'] = rule_parts_pdf
