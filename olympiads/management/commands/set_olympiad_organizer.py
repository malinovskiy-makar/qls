"""О2: поправить организатора олимпиады (добивка 31.10: DANO — «НИУ ВШЭ и Т-Образование»).

    manage.py set_olympiad_organizer dano "НИУ ВШЭ и Т-Образование"            # сухой прогон
    manage.py set_olympiad_organizer dano "НИУ ВШЭ и Т-Образование" --apply    # запись

Меняет только `Olympiad.organizer`. Повторный прогон — 0 изменений. Ту же
команду повторяет выкатка на бою.
"""
from django.core.management.base import BaseCommand, CommandError

from olympiads.models import Olympiad


class Command(BaseCommand):
    help = 'Поменять организатора олимпиады. Без --apply — сухой прогон.'

    def add_arguments(self, parser):
        parser.add_argument('slug')
        parser.add_argument('organizer')
        parser.add_argument('--apply', action='store_true', help='Записать в базу.')

    def handle(self, *args, **options):
        olympiad = Olympiad.objects.filter(slug=options['slug']).first()
        if olympiad is None:
            raise CommandError('Нет олимпиады {}'.format(options['slug']))
        new = options['organizer'].strip()
        if not new:
            raise CommandError('Пустой организатор')
        changed = olympiad.organizer != new
        self.stdout.write('{}: «{}» → «{}»{}'.format(olympiad.slug, olympiad.organizer, new,
                                                      '' if changed else ' (уже так)'))
        if options['apply'] and changed:
            Olympiad.objects.filter(pk=olympiad.pk).update(organizer=new)
        self.stdout.write(self.style.SUCCESS('{}: изменено {}'.format(
            'ЗАПИСАНО' if options['apply'] else 'СУХОЙ ПРОГОН', int(changed))))
