"""Д8: разбор позиций «под вопросом» по причинам — правило за правилом.

    manage.py review_flagged_items --rule stale            # сухой прогон, отчёт в reports/
    manage.py review_flagged_items --rule stale --apply    # снимок базы и запись

Добивка 31.10. Правила — `olympiads/flag_review.py` (`RULES`). Каждое
изменение текста — вырезание, выбор существующей редакции или перенос между
полями (ключ и варианты теста — только прочитанные из исходного PDF) и
проходит сторожа `olympiads.text_guard`; не прошло — правка не пишется,
позиция остаётся «под вопросом» с причиной «сторож». Причины снимаются
только те, что правило назвало в `unflag`, и только у позиций, на которых
они стоят. Прежний банк сверяется отпечатком, как в Д1–Д7.
"""
import collections

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from olympiads import bank_fix as bf
from olympiads import flag_review as fr
from olympiads import text_guard
from olympiads.management.commands.dedupe_problem_parts import part_links

REASON_GUARD = 'сторож: правка принесла бы новый текст'
PROBLEM_FIELDS = ('statement', 'answer', 'solution', 'problem_type')
PART_FIELDS = ('statement', 'answer', 'solution')


def check(ctx, edit):
    """Нарушения сторожа для правки текста (пусто — можно писать)."""
    if not edit.get('problem') and not edit.get('parts') and not edit.get('delete_parts'):
        return []
    problem = ctx.problems[edit['id']]
    before = {f: problem[f] or '' for f in ('statement', 'answer', 'solution')}
    after = dict(before, **{f: v for f, v in edit.get('problem', {}).items() if f in before})
    for p in ctx.parts.get(edit['id'], []):
        for f in PART_FIELDS:
            key = 'p{}.{}'.format(p['id'], f)
            before[key] = p[f] or ''
            if p['id'] not in edit.get('delete_parts', {}):
                after[key] = edit.get('parts', {}).get(p['id'], {}).get(f, p[f] or '')
    return text_guard.violations(before, after, edit.get('source', ''))


def item_edits(ctx, edits):
    """Правки позиций: причины без `unflag`, с `flag`; пусто — «чисто»."""
    out = []
    for edit in edits:
        for item in ctx.items[edit['id']]:
            old = list(item.quality_reasons or [])
            new = [r for r in old if r not in edit.get('unflag', [])]
            new += [r for r in edit.get('flag', []) if r not in new]
            if new != old:
                out.append({'pk': item.pk, 'problem': edit['id'], 'reasons': (old, new)})
    return out


class Command(BaseCommand):
    help = 'Д8: разбор «под вопросом» по причинам. Без --apply — сухой прогон.'

    def add_arguments(self, parser):
        parser.add_argument('--rule', required=True, choices=sorted(fr.RULES))
        parser.add_argument('--apply', action='store_true', help='Снимок и запись в базу.')
        parser.add_argument('--no-snapshot', action='store_true',
                            help='Не делать снимок (только для тестов и цепочки).')
        parser.add_argument('--report-dir', default='', help='Куда класть отчёт.')

    def handle(self, *args, **options):
        from problems.corpus_converter.ingest import content_hash_for
        from problems.models import Problem, ProblemPart
        from olympiads.models import OlympiadVariantItem as Item
        apply = options['apply']
        rule = options['rule']
        ctx = fr.Context()
        flagged_before = Item.objects.filter(quality=Item.Quality.FLAGGED).count()
        proposed = fr.RULES[rule](ctx)
        edits, rejected = [], []
        for edit in proposed:
            broken = check(ctx, edit)
            if broken:
                rejected.append(dict(edit, guard=broken))
                edits.append({'id': edit['id'], 'flag': [REASON_GUARD], 'note': 'сторож'})
            else:
                edits.append(edit)
        items = item_edits(ctx, edits)
        changed = [e for e in edits if e.get('problem') or e.get('parts') or e.get('delete_parts')]
        snapshot = ''
        if apply and (changed or items):
            digest = bf.old_digest()
            editable = bf.editable_ids()
            if not options['no_snapshot']:
                snapshot = bf.snapshot_database('review_' + rule)
                self.stdout.write('Снимок базы: {}'.format(snapshot))
            now = timezone.now()
            links = part_links()
            with transaction.atomic():
                for e in changed:
                    fields = {f: v for f, v in e.get('problem', {}).items() if f in PROBLEM_FIELDS}
                    if fields:
                        if 'statement' in fields:
                            fields['content_hash'] = content_hash_for(fields['statement'])
                        Problem.objects.filter(pk=e['id'], pk__in=editable).update(
                            updated_at=now, **fields)
                    for pk, values in e.get('parts', {}).items():
                        ProblemPart.objects.filter(pk=pk, problem_id=e['id']).update(
                            **{f: v for f, v in values.items() if f in PART_FIELDS})
                    for copy, kept in e.get('delete_parts', {}).items():
                        for model, field in links:
                            model.objects.filter(**{field: copy}).update(**{field: kept})
                        ProblemPart.objects.filter(pk=copy, problem_id=e['id']).delete()
                    if e.get('has_answer'):
                        Item.objects.filter(problem_id=e['id']).update(has_answer=True)
                    # Решение было копией условия и опустело — честно «без решения».
                    if 'solution' in fields and not fields['solution'].strip() and not (
                            ProblemPart.objects.filter(problem_id=e['id']).exclude(solution='').exists()):
                        Item.objects.filter(problem_id=e['id']).update(has_solution=False)
                bf.apply_flag_edits(items, now)
                if bf.old_digest() != digest:
                    raise CommandError('ИНВАРИАНТ: изменилась прежняя задача банка; откат.')
        flagged_after = (Item.objects.filter(quality=Item.Quality.FLAGGED).count() if apply
                         else flagged_before - sum(1 for i in items if not i['reasons'][1]))
        out = self.stdout.write
        out(self.style.SUCCESS('ЗАПИСАНО' if apply else 'СУХОЙ ПРОГОН (в базе ничего не изменено)'))
        out('Правило: {}'.format(rule))
        out('Задач с правкой текста: {}'.format(len(changed)))
        out('Сторож отклонил: {}'.format(len(rejected)))
        off = collections.Counter(r for i in items for r in i['reasons'][0] if r not in i['reasons'][1])
        out('Причин снято (по позициям): {}'.format(dict(off) or 0))
        out('Позиций изменено: {}; стали «чисто»: {}'.format(
            len(items), sum(1 for i in items if not i['reasons'][1])))
        out('Позиций «под вопросом»: {} → {}'.format(flagged_before, flagged_after))
        path = bf.write_report('olympiads_review_' + rule, {
            'applied': apply, 'snapshot': snapshot, 'rule': rule,
            'flagged_before': flagged_before, 'flagged_after': flagged_after,
            'edits': edits, 'rejected': rejected, 'item_edits': items,
        }, options['report_dir'])
        out('Отчёт: {}'.format(path))
