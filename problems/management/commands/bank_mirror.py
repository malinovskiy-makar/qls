"""Банк площадки dev как на сайте (ADR 0190). Обычно зовёт `deploy/dev_bank_sync.sh`.

    manage.py bank_mirror --tables                # какие таблицы нужны из копии сайта
    manage.py bank_mirror --export DIR            # собрать пакет из текущей базы (чтение)
    manage.py bank_mirror --package DIR           # план: чем dev отличается от сайта
    manage.py bank_mirror --package DIR --apply   # записать одной транзакцией

`--apply` работает только при `SITE_ENV=dev`: на сайт эта команда не пишет никогда.
"""
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from problems import bank_mirror, bank_sync
from problems.management.commands._bank_edit import invalidate_search, summary


class Command(BaseCommand):
    help = 'Односторонняя копия банка сайта на площадку dev (без --apply только план).'

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument('--tables', action='store_true', help='Напечатать таблицы банка.')
        mode.add_argument('--export', metavar='DIR', help='Собрать пакет (каталога ещё нет).')
        mode.add_argument('--package', metavar='DIR', help='Сверить пакет с этой базой.')
        parser.add_argument('--apply', action='store_true', help='Записать. Только SITE_ENV=dev.')
        parser.add_argument('--similar', action='store_true',
                            help='После записи пересобрать «похожие», если что-то изменилось.')

    def handle(self, *args, **options):
        if options['tables']:
            self.stdout.write('\n'.join(bank_mirror.tables()))
            return
        if options['export']:
            manifest, owned = bank_mirror.export(options['export'])
            self.stdout.write('Задач в пакете: %d; с владельцем, не взяты: %d'
                              % (manifest['problems'], owned))
            return
        write = options['apply']
        if write and getattr(settings, 'SITE_ENV', 'prod') != 'dev':
            raise CommandError('bank_mirror --apply работает только на площадке (SITE_ENV=dev).')
        with tempfile.TemporaryDirectory() as folder:
            try:
                plan, numbers = bank_mirror.run(options['package'], Path(folder) / 'snapshot.json', write)
            except (OSError, ValueError) as exc:
                raise CommandError(exc)
        self.stdout.write('Режим: %s' % ('запись' if write else 'план, ничего не записано'))
        self.stdout.write('Задач на сайте: %(package)d; новых для dev: %(created)d; '
                          'есть только на dev: %(extra)d; узнаны по тексту: %(adopted)d; '
                          'векторов отличается: %(vectors)d' % numbers)
        if numbers['foreign']:
            self.stdout.write('⚠️ Номер занят другой задачей dev, не тронуты: %d (%s)' % (
                len(numbers['foreign']), ', '.join(map(str, numbers['foreign'][:20]))))
        summary(plan, self.stdout)
        if write and (numbers['created'] or numbers['vectors'] or not bank_sync.is_empty(plan)):
            invalidate_search(self.stderr)
            if options['similar']:
                call_command('cache_similar', '--rebuild', stdout=self.stdout)
