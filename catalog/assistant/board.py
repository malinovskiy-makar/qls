"""«Спросить ИИ» на онлайн-доске: тот же ход помощника, вопрос про обведённый кусок листа (28.12.2026, ADR 0189).

Доска присылает картинку ТОЛЬКО обведённого куска, просьбу и, если рядом лежит карточка каталога, номер задачи.
Кусок становится страницей разговора (`files.add`), дальше обычный ход `agent.open_turn`: чтение почерка, своё решение
и сверка, база знаний, похожие решения, проверка формул. Один обвод это один разговор: в нём можно спрашивать дальше.
"""
import base64
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile

from . import context, files, policy, service

#: Просьба кнопкой: (слова ученика в журнале, действие помощника).
MODES = {
    'mistake': ('Найди ошибку в моём решении: я обвёл его на доске.', 'check'),
    'explain': ('Объясни то, что я обвёл на доске.', ''),
    'notes': ('Собери из обведённого на доске короткий конспект: определения, формулы, вывод.', ''),
}
CANNED = {text for text, _ in MODES.values()}
#: Своими словами: «ask» и вопрос в `question`.
ASK = 'ask'
#: Перед условием, которое прислала доска: по этим словам его узнаёт и проверка (`condition`).
STATEMENT = '\n\nУсловие задачи с доски: '
QUESTION_MAX, STATEMENT_MAX = 1000, 3000
#: Кнопки и карточки, которых в окне доски нет.
OFF = {'confirm_reading', 'ask_choice', 'site_links', 'draw_graph', 'search_tasks', 'show_tasks', 'own_condition'}
USE = ('Ученик рисует на онлайн-доске и обвёл кусок листа: он на приложенной картинке. Ответ читают в небольшом окне рядом с рисунком: '
       'до 700 знаков (в задаче несколько пунктов: до 1200), без заголовков и таблиц, формулы в $...$. Кнопок здесь нет: место, которое читается двояко, назови словами и скажи, '
       'как прочитал. Опирайся на то, что видно; чего не видно, не додумывай. Просят объяснить теорию: сначала search_knowledge словами с '
       'картинки. Просят конспект: только то, что есть на картинке, в порядке чтения, заметную ошибку назови отдельной строкой. '
       'Не видно условия, а без него не проверить: попроси обвести вместе с условием.')


def enabled(user):
    """Новый ход доски там же, где весь помощник; у остальных остаётся прежний путь `catalog.board_ask`."""
    return policy.enabled(user) and files.enabled()


def condition(text):
    """Условие, которое доска прислала вместе с куском. Верим ему и без чисел: бывают качественные задачи."""
    return text.partition(STATEMENT)[2].strip()


def _question(data):
    """(текст реплики, действие)."""
    mode, asked = data.get('mode'), ' '.join(str(data.get('question') or '').split())
    if len(asked) > QUESTION_MAX:
        raise service.BadRequest('Слишком длинный вопрос: сократи его.')
    if mode == ASK:
        if not asked:
            raise service.BadRequest('Напиши вопрос.')
        return asked, ''
    if mode not in MODES:
        raise service.BadRequest('Не понял, что сделать с куском.')
    text, action = MODES[mode]
    return ('%s %s' % (text, asked) if asked else text), action


def _last_page(user, thread):
    """Кусок прошлого вопроса этого же обвода: второй раз картинку доска не шлёт."""
    from problems.models_platform import ChatTurn

    for row in ChatTurn.objects.filter(user=user, thread=thread, surface='board').order_by('-pk')[:20]:
        pages = list(row.attachments.values_list('pk', flat=True))
        if pages:
            return pages
    return []


def open_turn(user, data, decode):
    """Ход помощника по запросу доски. `decode`: проверка картинки из `board_ask`. Поднимает BadRequest и KeyConflict."""
    from problems.models_platform import ChatTurn

    from . import agent

    text, action = _question(data)
    key = service._uuid(data.get('turn_uuid'), required=True)
    thread = service._uuid(data.get('thread_id')) or uuid.uuid4()
    pk = str(data.get('problem_id') or '')
    problem = context.visible(int(pk)) if pk.isdigit() else None
    statement = str(data.get('statement') or '').strip()[:STATEMENT_MAX]
    if problem is None and statement:
        text += STATEMENT + statement
    turn = {'text': text, 'explicit_action': action, 'turn_uuid': str(key), 'thread_id': str(thread)}
    fresh = []
    if not ChatTurn.objects.filter(user=user, client_uuid=key).exists():      # повтор картинку второй раз не кладёт
        if data.get('image'):
            media, body, _ = decode(data['image'])
            name = 'доска.png' if media == 'image/png' else 'доска.jpg'
            try:
                fresh = files.add(user, thread, [SimpleUploadedFile(name, base64.b64decode(body), content_type=media)])
            except files.Refused as exc:
                raise service.BadRequest(str(exc)) from None
            turn['attachment_refs'] = [page.pk for page in fresh]
        else:
            turn['attachment_refs'] = _last_page(user, thread)
            if not turn['attachment_refs']:
                raise service.BadRequest('Нужна картинка обведённого куска.')
    try:
        return agent.open_turn(user, turn, 'board', problem=problem)
    except (service.BadRequest, service.Missing):
        for page in fresh:
            files.remove(page)
        raise
