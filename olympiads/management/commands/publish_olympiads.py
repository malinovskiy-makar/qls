"""О1: открыть скрытые олимпиады раздела (добивка 31.10, решение владельца).

    manage.py publish_olympiads mosh-fingram mosh-entrepreneurship vernadsky            # сухой прогон
    manage.py publish_olympiads mosh-fingram mosh-entrepreneurship vernadsky --apply    # запись

Ставит `Olympiad.is_published = True` и убирает из описания служебную
фразу «Карточка не опубликована: …» (у Вернадского — она стала неправдой).
Заглушку (`is_placeholder`) не открывает — у неё нет страницы.
Источник справочника (`data/olympiads/out/olympiads.jsonl`) поправлен так же:
повторный `import_olympiads_data` их не скроет. Неизвестный слаг — ошибка до записи.
Повторный прогон — «уже опубликована», 0 изменений. Ту же команду
повторяет выкатка на бою (`claude/finish_olymp_20261031/DEPLOY_OLYMP.md`).
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from olympiads.models import Olympiad

UNPUBLISHED_NOTE = re.compile(r'Карточка не опубликована:[^.]*\.\s*')


class Command(BaseCommand):
    help = 'Опубликовать олимпиады по слагам. Без --apply — сухой прогон.'

    def add_arguments(self, parser):
        parser.add_argument('slugs', nargs='+')
        parser.add_argument('--apply', action='store_true', help='Записать в базу.')

    def handle(self, *args, **options):
        found = {o.slug: o for o in Olympiad.objects.filter(slug__in=options['slugs'])}
        missing = [s for s in options['slugs'] if s not in found]
        if missing:
            raise CommandError('Нет олимпиад: {}'.format(', '.join(missing)))
        todo = []
        for slug in options['slugs']:
            olympiad = found[slug]
            if olympiad.is_placeholder:
                raise CommandError('{} — заглушка, её не открывают'.format(slug))
            note = bool(UNPUBLISHED_NOTE.search(olympiad.description or ''))
            state = 'уже опубликована' if olympiad.is_published else 'будет опубликована'
            self.stdout.write('{} ({}): {}{}'.format(slug, olympiad.name_short, state,
                                                     '; фраза «Карточка не опубликована» уйдёт' if note else ''))
            if not olympiad.is_published or note:
                todo.append(olympiad)
        if options['apply'] and todo:
            with transaction.atomic():
                for olympiad in todo:
                    Olympiad.objects.filter(pk=olympiad.pk).update(
                        is_published=True,
                        description=UNPUBLISHED_NOTE.sub('', olympiad.description or ''))
        self.stdout.write(self.style.SUCCESS(
            '{}: изменено олимпиад {}'.format('ЗАПИСАНО' if options['apply'] else 'СУХОЙ ПРОГОН',
                                         len(todo))))
