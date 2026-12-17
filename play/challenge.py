# -*- coding: utf-8 -*-
"""«Побей мой результат» и «Мои ошибки» поверх наборов Wecon Rush.

Оба формата — обычный набор `GameSet(kind='custom')`: фиксированный список
вопросов, своя доска, страница `/game/s/<код>/`. Новой механики игры нет,
поэтому всё, что игра умеет с наборами (анти-чит, доска, страница
результата), работает здесь даром.

* Вызов — ровно те вопросы и в том порядке, что достались автору. Набор
  кончается там же, где у автора кончились вопросы, так что счёт сравним.
  Один вызов на результат: повторное нажатие отдаёт тот же набор.
* Ошибки — вопросы, где человек ответил неверно за 7 дней, по режиму,
  свежие первыми. Набор личный (автор — он сам) и живёт сутки.
"""
import datetime

from django.utils import timezone

from game.models import GameResult, GameSet, make_code
from game import config as game_config

CHALLENGE_DAYS = 7
MISTAKES_DAYS = 7
MISTAKES_MAX = 15


def challenge_for(result, author=None):
    """Набор-вызов по результату: найти готовый или собрать. None — нельзя."""
    if result.game_set_id is not None:
        return None          # у набора своя ссылка, вызов из вызова не делаем
    ids = [o.get('question_id') for o in (result.question_outcomes or [])
           if o.get('question_id')]
    ids = list(dict.fromkeys(ids))
    if not ids or result.mode not in game_config.MODES:
        return None
    found = GameSet.objects.filter(kind='custom',
                                   filter_snapshot__challenge_of=result.code).first()
    if found:
        return found
    who = result.user.username if result.user_id else 'игрока'
    return GameSet.objects.create(
        code=make_code(), mode=result.mode, kind='custom',
        title='Вызов от %s: %s очков' % (who, result.score),
        author=author, question_ids=ids,
        filter_snapshot={'challenge_of': result.code, 'target': result.score},
        attempts_allowed=1,
        closes_at=timezone.now() + datetime.timedelta(days=CHALLENGE_DAYS),
    )


def recent_mistakes(user, now=None):
    """{режим: [id вопросов]} — неверные ответы за неделю, свежие первыми."""
    since = (now or timezone.now()) - datetime.timedelta(days=MISTAKES_DAYS)
    out = {}
    rows = (GameResult.objects.filter(user=user, created_at__gte=since)
            .order_by('-created_at').values_list('mode', 'question_outcomes'))
    for mode, outcomes in rows:
        if mode not in game_config.MODES:
            continue
        bucket = out.setdefault(mode, [])
        for o in outcomes or []:
            qid = o.get('question_id')
            if o.get('outcome') == 'wrong' and qid and qid not in bucket:
                bucket.append(qid)
    return {m: ids[:MISTAKES_MAX] for m, ids in out.items() if ids}


def mistakes_set(user, mode, ids):
    """Личный набор «Мои ошибки» на сутки."""
    return GameSet.objects.create(
        code=make_code(), mode=mode, kind='custom', title='Мои ошибки',
        author=user, question_ids=ids, filter_snapshot={'mistakes_of': user.id},
        attempts_allowed=3,
        closes_at=timezone.now() + datetime.timedelta(days=1),
    )
