"""Подробная заглушка помощника для показа на площадке (R10-мост, 20.12.2026).

Включается переменной `ASSISTANT_DEMO_STUB=1` вместе с `ASSISTANT_PROVIDER=fake`.
Модель не вызывается и денег не тратит: ответ честно говорит, какой режим выбрал
сервер и что ушло бы модели. Модуль без зависимостей от приложений: его читает
settings.py при загрузке.
"""
import json

MODES = {'hint': 'подсказка', 'explain': 'объяснение', 'check': 'проверка хода',
         'dispute': 'повторная проверка', 'solve': 'полный разбор',
         'olympiad': 'разговор об олимпиаде', 'plan': 'план', 'support': 'поддержка'}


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
    text_out = ('[Заглушка, не ответ ИИ] Сервер выбрал режим «%s». Модели ушло бы: %s.'
                % (MODES.get(mode, mode), '; '.join(sent)))
    return json.dumps({'reply': text_out, 'evidence_ids': [], 'action_ids': [], 'clarify': None},
                      ensure_ascii=False)
