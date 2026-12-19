r"""Скрыть задачи по списку, у каждой записать причину.

Решение владельца 19.12.2026 (разбор аудита GPT): задачи с подтверждённым
дефектом не чиним вслепую и не удаляем, а убираем из каталога с пояснением,
почему убрали.

Механизм — `status='hidden'`, «убрано руками» из корневого CLAUDE.md: это
решение редактора, а не оценка детектора (`needs_quality_review` пересчитал
бы `quality_gate`) и не «человек не смотрел» (`hidden_pending_review`).
Тексты задачи (`statement`, `answer`, `solution`) не меняются ни на байт.

ПРИЧИНА. Каждой задаче пишется строка `ReviewVerdict` (пакет = имя списка,
категория из `problems/review_categories.py`, комментарий = причина). Её
видно в админке у вердиктов, и по ней задачу найдёт будущая починка.

ЗАЩИТА ОТ ЧУЖОГО НОМЕРА. Номера задач дома и на бою могут разойтись. В
списке у каждой задачи — начало её названия (`title_starts`); не совпало —
задача пропускается и печатается, а не прячется вслепую.

Статус меняется только у `published`: у черновика, повтора и архива свой
смысл. Журнал отката пишется всегда.

    manage.py hide_problems_with_reason data/bank_hide/audit_gpt_20261219.json
    manage.py hide_problems_with_reason <файл> --apply
    manage.py hide_problems_with_reason <файл> --revert --apply
"""
import json
import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from problems.models import Problem, ReviewVerdict
from problems.review_categories import CATEGORY_KEYS

OUT_DIR = os.path.join(settings.BASE_DIR, 'reports', 'bank_hide')
REVIEWER = 'скрыто по списку'


def read_list(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    bundle = data.get('bundle') or Path(path).stem
    rows = data.get('problems') or []
    for row in rows:
        if not row.get('reason'):
            raise CommandError('У задачи {} нет причины'.format(row.get('id')))
        if row.get('category', 'other') not in CATEGORY_KEYS:
            raise CommandError('Неизвестная категория {!r} у задачи {}'.format(
                row.get('category'), row.get('id')))
    return bundle, rows


class Command(BaseCommand):
    help = 'Скрывает задачи по списку (status=hidden) и пишет причину. Без --apply только показывает.'

    def add_arguments(self, parser):
        parser.add_argument('file', help='JSON: {"bundle": …, "problems": [{id, title_starts, reason, category}]}')
        parser.add_argument('--apply', action='store_true', help='записать в базу')
        parser.add_argument('--revert', action='store_true', help='вернуть статусы по журналу')

    def handle(self, *args, **opts):
        say = self.stdout.write
        bundle, rows = read_list(opts['file'])
        os.makedirs(OUT_DIR, exist_ok=True)
        journal_path = os.path.join(OUT_DIR, bundle + '_journal.json')
        if opts['revert']:
            return self._revert(say, opts['apply'], bundle, journal_path)

        problems = Problem.objects.in_bulk([row['id'] for row in rows])
        hide, skipped = [], []
        for row in rows:
            problem = problems.get(row['id'])
            if problem is None:
                skipped.append((row['id'], 'нет в базе'))
                continue
            expected = row.get('title_starts', '')
            if not (problem.title or '').startswith(expected):
                skipped.append((row['id'], 'название не совпало: {!r}'.format(problem.title[:60])))
                continue
            hide.append((problem, row))
        for problem, row in hide:
            say('#{} [{}] {}: {}'.format(problem.pk, problem.status, problem.title[:50], row['reason']))
        for pid, why in skipped:
            say(self.style.WARNING('ПРОПУЩЕНО #{}: {}'.format(pid, why)))
        to_change = [p for p, _ in hide if p.status == Problem.Status.PUBLISHED]
        say('Скрыть (published → hidden): {}; причину записать: {}; пропущено: {}'.format(
            len(to_change), len(hide), len(skipped)))
        if not opts['apply']:
            say('ПРОБА: в базу ничего не записано. Повторите с --apply.')
            return

        with transaction.atomic():
            journal = {'stamp': timezone.now().isoformat(), 'bundle': bundle,
                       'status_changed': {str(p.pk): p.status for p in to_change}}
            for problem, row in hide:
                ReviewVerdict.objects.update_or_create(
                    bundle=bundle, problem=problem, category=row.get('category', 'other'),
                    defaults={'comment': row['reason'], 'reviewer': REVIEWER})
            Problem.objects.filter(pk__in=[p.pk for p in to_change]).update(
                status=Problem.Status.HIDDEN)
            with open(journal_path, 'w', encoding='utf-8') as fh:
                json.dump(journal, fh, ensure_ascii=False, indent=1)
        say('ПРИМЕНЕНО. Журнал отката: {}'.format(journal_path))

    def _revert(self, say, apply, bundle, journal_path):
        if not os.path.exists(journal_path):
            raise CommandError('Журнала нет: {} — откатывать нечего.'.format(journal_path))
        with open(journal_path, encoding='utf-8') as fh:
            journal = json.load(fh)
        changed = journal['status_changed']
        say('ОТКАТ по журналу от {}: вернуть статус {} задачам, снять причины пакета {!r}.'.format(
            journal['stamp'], len(changed), bundle))
        if not apply:
            say('ПРОБА: в базу ничего не записано. Повторите с --apply.')
            return
        with transaction.atomic():
            for pid, old_status in changed.items():
                Problem.objects.filter(pk=int(pid), status=Problem.Status.HIDDEN).update(status=old_status)
            ReviewVerdict.objects.filter(bundle=bundle, reviewer=REVIEWER).delete()
        say('ОТКАТ выполнен.')
