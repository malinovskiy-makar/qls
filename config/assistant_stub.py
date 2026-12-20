"""Подробная заглушка помощника для показа на площадке (R10-мост, 20.12.2026).

Работает, только когда помощнику уже выбран подменный поставщик (`ASSISTANT_PROVIDER=fake`)
и включён `ASSISTANT_DEMO_STUB=1`: сам флаг поставщика не выбирает и общий AI_FAKE_REPLY
не трогает (ревью 20.12.2026). Модель не вызывается и денег не тратит.

Текст ответа короткий и без чисел: служебная диагностика (режим, что ушло бы модели,
id карточек) идёт ОТДЕЛЬНЫМ полем `diagnostic`, сервер кладёт её в конверт только
сотруднику. Раньше она стояла в тексте, и «пар: 0» на задаче с ключом 0 срабатывал
как утечка ключа: ученик получал отказ.
"""
import json

MODES = {'hint': 'подсказка', 'explain': 'объяснение', 'check': 'проверка хода',
         'dispute': 'повторная проверка', 'solve': 'полный разбор',
         'olympiad': 'разговор об олимпиаде', 'plan': 'план', 'support': 'поддержка'}


#: Что видит человек в ленте: без чисел и служебных подробностей.
STUDENT_TEXT = '[Заглушка, не ответ ИИ] Модель сейчас не вызывается: это показ помощника.'


def reply(blocks, text):
    try:
        d = json.loads(text)
    except ValueError:
        d = {}
    pol = d.get('policy') or {}
    ctx = d.get('context') or {}
    mode = pol.get('mode', '?')
    sent = []
    if ctx.get('statement'):
        sent.append('условие задачи' + (', пунктов %d' % len(ctx['parts']) if ctx.get('parts') else ''))
    history = d.get('history') or []
    sent.append('история беседы, пар: %d' % len(history))
    if any(str(p[1]).startswith('Прежнее объяснение') for p in history if len(p) > 1):
        sent.append('фрагмент прежнего разбора')
    sent.append('реплика ученика')
    if d.get('student_attempt'):
        sent.append('ход ученика')
    ids = [e.get('id') for e in d.get('permitted_evidence') or [] if isinstance(e, dict)]
    if ids:
        sent.append('карточки: %s' % ', '.join(str(i) for i in ids))
    sent.append('эталонное решение: %s' % ('да, по прямой просьбе' if ctx.get('reference_solution')
                                           else 'нет'))
    diagnostic = ('Сервер выбрал режим «%s». Модели ушло бы: %s.'
                  % (MODES.get(mode, mode), '; '.join(sent)))
    return json.dumps({'reply': STUDENT_TEXT, 'diagnostic': diagnostic, 'evidence_ids': [],
                       'action_ids': [], 'clarify': None}, ensure_ascii=False)
