# -*- coding: utf-8 -*-
u"""Вернуть в таблицу раунды, отсечённые дневным лимитом (решение 19.12.2026).

Пока действовал лимит «10 зачётных раундов на режим в сутки», 11-й и
следующие раунды сохранялись в `GameResult` целиком, но с `ranked=False` и
причиной `quota_exceeded`. Лимит выключен (`config.RANKED_DAILY_LIMIT`), и
эти раунды можно вернуть в таблицу.

⚠️ ВОЗВРАЩАЕМ ТОЛЬКО `quota_exceeded`. Проверка квоты в `views._rank_run`
стояла ПОСЛЕДНЕЙ: раунд с этой причиной прошёл все остальные условия
(вошёл, доиграл, без фильтра сложности, хватило верных, не дольше потолка).
Раунды с другими причинами незачётны по существу и остаются как есть.

Порядок, как у всех массовых правок:
  rush_restore_quota_runs                    — только показать, что изменится
  rush_restore_quota_runs --apply            — вернуть, со снимком id в файл
  rush_restore_quota_runs --revert <снимок>  — откатить ровно этот прогон

На бою — ВНУТРИ контейнера web (docs/SERVER.md).
"""
import datetime
import json
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Max

from game import config, leaderboard as lb
from game.models import GameResult

REASON = 'quota_exceeded'


class Command(BaseCommand):
    help = u'Вернуть в таблицу раунды, отсечённые дневным лимитом (quota_exceeded).'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help=u'применить (без флага — только показать)')
        parser.add_argument('--revert', metavar='SNAPSHOT',
                            help=u'откатить прогон по его снимку')
        parser.add_argument('--snapshot-dir', default='.',
                            help=u'куда писать снимок (по умолчанию — текущая папка)')

    def handle(self, *args, **opts):
        if opts['revert']:
            return self._revert(opts['revert'])
        if config.RANKED_DAILY_LIMIT:
            raise CommandError(u'Дневной лимит включён (RANKED_DAILY_LIMIT=True): '
                               u'возвращать раунды в таблицу нельзя, он снова их отсечёт.')
        qs = GameResult.objects.filter(ranked=False, unranked_reason=REASON,
                                       user__isnull=False)
        rows = list(qs.values('mode').annotate(n=Count('id'), best=Max('score'))
                    .order_by('mode'))
        total = sum(r['n'] for r in rows)
        self.stdout.write(u'Раундов с причиной «%s»: %d' % (REASON, total))
        for r in rows:
            self.stdout.write(u'  %-8s %5d раундов, лучший счёт %s' % (r['mode'], r['n'], r['best']))
        players = qs.values('user').distinct().count()
        self.stdout.write(u'Игроков: %d' % players)
        if not opts['apply']:
            self.stdout.write(u'Сухой прогон: ничего не изменено. Применить — --apply.')
            return
        if not total:
            self.stdout.write(u'Возвращать нечего.')
            return
        ids = list(qs.values_list('id', flat=True))
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        path = os.path.join(opts['snapshot_dir'], 'rush_restore_quota_%s.json' % stamp)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'reason': REASON, 'ids': ids}, f)
        with transaction.atomic():
            done = GameResult.objects.filter(id__in=ids).update(ranked=True, unranked_reason='')
        for r in rows:
            lb.invalidate(r['mode'])
        self.stdout.write(self.style.SUCCESS(
            u'Возвращено в таблицу: %d. Снимок: %s' % (done, path)))
        left = GameResult.objects.filter(ranked=False, unranked_reason=REASON,
                                         user__isnull=False).count()
        self.stdout.write(u'Осталось с причиной «%s»: %d' % (REASON, left))

    def _revert(self, path):
        with open(path, encoding='utf-8') as f:
            snap = json.load(f)
        ids = snap.get('ids') or []
        modes = set(GameResult.objects.filter(id__in=ids).values_list('mode', flat=True))
        with transaction.atomic():
            done = (GameResult.objects.filter(id__in=ids, ranked=True, unranked_reason='')
                    .update(ranked=False, unranked_reason=snap.get('reason', REASON)))
        for mode in modes:
            lb.invalidate(mode)
        self.stdout.write(self.style.SUCCESS(u'Откачено: %d из %d.' % (done, len(ids))))
