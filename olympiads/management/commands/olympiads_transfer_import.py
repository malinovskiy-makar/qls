"""Перенос олимпиад с площадки на бой по пакету `scripts/olympiads_export_package.py` (16.12.2026).

    manage.py olympiads_transfer_import <папка пакета>            # сухой прогон
    manage.py olympiads_transfer_import <папка пакета> --apply    # запись
    manage.py olympiads_transfer_import <папка пакета> --apply --rerun  # повтор

⚠️ ПО УМОЛЧАНИЮ — СУХОЙ ПРОГОН: пакет сверяется с базой, в базу не пишется ни
строки. Запись — только с `--apply`, одной транзакцией; сдвиг счётчика
каталога или любая ошибка откатывает перенос целиком. PDF копируются в
хранилище до конца транзакции: при откате они остаются лежать, но ни одна
запись на них не ссылается, а повторный запуск их узнаёт по размеру.

Что и как сопоставляется — `olympiads/transfer.py`.
"""
import json
import os

from django.core.management.base import BaseCommand, CommandError

from olympiads import transfer


class Command(BaseCommand):
    help = 'Перенос олимпиад по пакету площадки. Без --apply — сухой прогон.'

    def add_arguments(self, parser):
        parser.add_argument('package', help='Папка пакета (где manifest.json).')
        parser.add_argument('--apply', action='store_true', help='Записать в базу.')
        parser.add_argument('--rerun', action='store_true',
                            help='Повторный перенос: id новых задач уже на бою '
                                 '(и все они — скрытые черновики).')
        parser.add_argument('--report', default='',
                            help='Куда записать отчёт JSON (по умолчанию не пишется).')

    def handle(self, *args, **options):
        root = os.path.abspath(options['package'])
        if not os.path.exists(os.path.join(root, 'manifest.json')):
            raise CommandError('В папке нет manifest.json: %s' % root)
        report = transfer.Report()
        try:
            transfer.plan_and_apply(root, apply=options['apply'],
                                    rerun=options['rerun'], report=report)
        except transfer.TransferError as exc:
            raise CommandError(str(exc)) from exc

        mode = 'ЗАПИСЬ' if options['apply'] else 'СУХОЙ ПРОГОН (в базу не писалось)'
        self.stdout.write('Перенос олимпиад — %s' % mode)
        for key, value in report.counts.items():
            self.stdout.write('  %s: %s' % (key, value))
        for key, values in report.lists.items():
            self.stdout.write('  %s: %d (первые: %s)' % (key, len(values), values[:10]))
        if options['report']:
            with open(options['report'], 'w', encoding='utf-8') as fh:
                json.dump({'apply': options['apply'], 'counts': report.counts,
                           'lists': report.lists}, fh, ensure_ascii=False, indent=1)
