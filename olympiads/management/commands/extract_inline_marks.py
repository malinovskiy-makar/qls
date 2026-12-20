"""Д7: «(отмечено)» у вариантов, записанных строками условия, — ключ в формат банка.

    manage.py extract_inline_marks            # сухой прогон, отчёт в reports/
    manage.py extract_inline_marks --apply    # снимок базы и запись

Добивка 31.10. У части тестов варианты записаны в условии строками («- A)
…», «+D) … (отмечено)»), а не пунктами, и Д4 их не берёт. Формат теста в
банке — варианты пунктами, верные метки в `Problem.answer` и
`ProblemPart.answer` (см. `extract_marked_answers`). Команда:

- находит в условии ОДИН список вариантов (метки 1, 2, 3… подряд, любой
  алфавит), в котором стоят все отметки; два списка — «под вопросом»;
- каждый имеющийся пункт обязан быть вариантом этого списка (номер и текст);
- варианты, которых среди пунктов нет, ПЕРЕНОСЯТСЯ в пункты (операция 3:
  текст уже есть в условии), список вырезается из условия (как в Д6);
- ключ — в ПУСТЫЕ поля; непустой ответ, равный набору меток или тексту
  единственного отмеченного варианта, остаётся как есть; иначе — «под вопросом».

Отдельно — тесты, где отметки только в пунктах, а Д4 их не взяла
(`parts_marks_plan`): у отмеченного варианта пункт-копия («Нет» и «Нет
(отмечено)») или ответ задачи — текст отмеченного варианта («8/3»).
Пункт-копия удаляется со всеми ссылками на оставленный (как в Д1).

Каждая правка проходит сторожа `olympiads.text_guard`: ни одного нового
слова и числа, метки рисунков на месте. Не прошла — «под вопросом» с
причиной «сторож». Задача с ключом теряет причины Д4/Д7 про отметки.
"""
import collections

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from olympiads import bank_fix as bf
from olympiads import parts_fix as pf
from olympiads import text_guard
from olympiads.management.commands.dedupe_problem_parts import load_parts, part_links
from olympiads.management.commands.extract_marked_answers import visible_marks

# Причины про отметки, которые снимаются, когда ключ записан и отметок не видно.
OWN_REASONS = (pf.REASON_MARK_NO_OPTIONS, pf.REASON_MARK_STATEMENT, pf.REASON_MARK_PLUS,
               pf.REASON_MARK_SEVERAL, pf.REASON_MARK_NUMERIC, pf.REASON_MARK_ANSWER,
               pf.REASON_INLINE_TWICE, pf.REASON_INLINE_PARTS, pf.REASON_INLINE_OUTSIDE,
               pf.REASON_INLINE_MARKUP, pf.REASON_INLINE_GUARD)


def parts_marks_plan(problem, parts):
    """Отметки только в пунктах, а Д4 их не взяла.

    Два случая: (1) у отмеченного варианта есть пункт-копия без отметки
    («Нет» и «Нет (отмечено)») — копия уходит, ключ пишется как в Д4;
    (2) ответ задачи — текст единственного отмеченного варианта («8/3» при
    варианте «1) 8/3»): расхождения нет, ключ — в ответы пунктов, ответ
    задачи не меняется.
    """
    if not any(pf.MARK.search(p['statement'] or '') for p in parts):
        return None
    remove = pf.mark_copies(parts)
    # Отметка удаляемой копии переходит на оставленный пункт (для ключа).
    marked_kept = {kept for copy, kept in remove.items()
                   if pf.MARK.search(next(p['statement'] for p in parts if p['id'] == copy) or '')}
    left = [dict(p, statement=p['statement'] + ' (отмечено)')
            if p['id'] in marked_kept and not pf.MARK.search(p['statement'] or '') else p
            for p in parts if p['id'] not in remove]
    plan = pf.marks_plan(problem, left)
    if plan and 'reason' not in plan:
        if not remove:
            return None   # это работа Д4, она сама возьмёт
        return dict(plan, remove=remove, new_parts=[], order={}, block='')
    if not plan or plan.get('reason') != pf.REASON_MARK_ANSWER or not problem['answer'].strip():
        return None
    plan = pf.marks_plan(dict(problem, answer=''), left)
    if 'reason' in plan:
        return None
    marked = [p for p in left if pf.MARK.search(p['statement'] or '')]
    if len(marked) != 1 or (pf._bare(problem['answer']).lower()
                            != pf._bare(marked[0]['statement']).lower()):
        return None
    return dict(plan, answer=problem['answer'].strip(), answer_was_empty=False,
                new_parts=[], remove=remove, order={}, block='')


def guard(problem, parts, edit):
    """Нарушения сторожа для правки `edit` задачи `problem` с пунктами `parts`."""
    before = {'statement': problem['statement'], 'answer': problem['answer']}
    after = {'statement': edit['statement'], 'answer': edit['answer']}
    for p in parts:
        key = 'part{}'.format(p['id'])
        before[key] = '{} {}'.format(p['label'], p['statement'])
        if p['id'] not in edit['remove']:
            after[key] = '{} {}'.format(p['label'], edit['parts'].get(p['id'], p['statement']))
    for n, p in enumerate(edit['new_parts']):
        after['new{}'.format(n)] = '{} {}'.format(p['label'], p['statement'])
    return text_guard.violations(before, after)


def build_plan(problem_ids):
    from problems.models import Problem
    by_problem = load_parts(problem_ids)
    plan = {'edits': [], 'reasons': {}, 'guard': {}}
    rows = (Problem.objects.filter(pk__in=list(problem_ids))
            .values('id', 'statement', 'answer', 'problem_type'))
    for problem in sorted(rows, key=lambda r: r['id']):
        parts = by_problem.get(problem['id'], [])
        result = pf.inline_marks_plan(problem, parts)
        if result is None:
            result = parts_marks_plan(problem, parts)
        if result is None:
            continue
        if 'reason' in result:
            plan['reasons'][problem['id']] = [result['reason']]
            continue
        broken = guard(problem, parts, result)
        if broken:
            plan['reasons'][problem['id']] = [pf.REASON_INLINE_GUARD]
            plan['guard'][problem['id']] = broken
            continue
        plan['edits'].append(dict(result, id=problem['id'],
                                  statement_before=problem['statement']))
    return plan


class Command(BaseCommand):
    help = 'Д7: варианты строками условия с «(отмечено)» — в пункты и ключ. Без --apply — сухой прогон.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Снимок и запись в базу.')
        parser.add_argument('--no-snapshot', action='store_true',
                            help='Не делать снимок (только для тестов).')
        parser.add_argument('--report-dir', default='', help='Куда класть отчёт.')

    def handle(self, *args, **options):
        from problems.corpus_converter.ingest import content_hash_for
        from problems.models import Problem, ProblemPart
        from olympiads.models import OlympiadVariantItem as Item
        apply = options['apply']
        editable = bf.editable_ids()
        plan = build_plan(editable)
        flags = bf.flag_edits(plan['reasons'])
        fixed = [e['id'] for e in plan['edits']]
        unflags = bf.unflag_edits(fixed, OWN_REASONS)
        before = visible_marks(editable)
        moved = sum(len(e['new_parts']) for e in plan['edits'])
        snapshot = ''
        if apply and (plan['edits'] or flags or unflags):
            digest = bf.old_digest()
            answers = dict(Problem.objects.filter(pk__in=fixed).values_list('pk', 'answer'))
            if not options['no_snapshot']:
                snapshot = bf.snapshot_database('inline_marks')
                self.stdout.write('Снимок базы: {}'.format(snapshot))
            now = timezone.now()
            with transaction.atomic():
                for e in plan['edits']:
                    fields = {'answer': e['answer'], 'problem_type': e['problem_type'],
                              'updated_at': now}
                    if e['statement'] != e['statement_before']:
                        fields['statement'] = e['statement']
                        fields['content_hash'] = content_hash_for(e['statement'])
                    Problem.objects.filter(pk=e['id'], pk__in=editable).update(**fields)
                    for pk, text in e['parts'].items():
                        ProblemPart.objects.filter(pk=pk, problem_id=e['id']).update(statement=text)
                    for pk, verdict in e['part_answers'].items():
                        ProblemPart.objects.filter(pk=pk, problem_id=e['id'], answer='').update(
                            answer=verdict)
                    for pk, n in e['order'].items():
                        ProblemPart.objects.filter(pk=pk, problem_id=e['id']).update(order=n)
                    for p in e['new_parts']:
                        ProblemPart.objects.create(problem_id=e['id'], label=p['label'],
                                                   statement=p['statement'],
                                                   answer=p['answer'], order=p['n'])
                links = part_links()
                for e in plan['edits']:
                    for copy, kept in e['remove'].items():
                        for model, field in links:
                            model.objects.filter(**{field: copy}).update(**{field: kept})
                        ProblemPart.objects.filter(pk=copy, problem_id=e['id']).delete()
                Item.objects.filter(problem_id__in=fixed).update(has_answer=True, updated_at=now)
                bf.apply_flag_edits(flags + unflags, now)
                overwritten = [pk for pk, old in answers.items() if old.strip() and
                               Problem.objects.get(pk=pk).answer.strip() != old.strip()]
                if overwritten:
                    raise CommandError('ИНВАРИАНТ: перезаписан ответ задач {}; откат.'
                                       .format(overwritten[:10]))
                if bf.old_digest() != digest:
                    raise CommandError('ИНВАРИАНТ: изменилась прежняя задача банка; откат.')
            after = visible_marks(editable)
        else:
            after = before - len(plan['edits'])
        out = self.stdout.write
        out(self.style.SUCCESS('ЗАПИСАНО' if apply else 'СУХОЙ ПРОГОН (в базе ничего не изменено)'))
        out('Задач S4 с видимым «(отмечено)»: {} → {}'.format(before, after))
        out('Ключей записано: {}; ответов заполнено: {}; вариантов перенесено в пункты: {}'.format(
            len(plan['edits']), sum(1 for e in plan['edits'] if e['answer_was_empty']), moved))
        out('Копий пункта с отметкой удалено: {}'.format(
            sum(len(e['remove']) for e in plan['edits'])))
        reasons = collections.Counter(r for rs in plan['reasons'].values() for r in rs)
        out('Задач «под вопросом»: {} ({})'.format(len(plan['reasons']), dict(reasons)))
        out('Сторож отклонил: {}'.format(len(plan['guard'])))
        out('Позиций с новой пометкой: {}'.format(len(flags)))
        out('Позиций, где пометка про отметки снята: {}'.format(len(unflags)))
        path = bf.write_report('olympiads_inline_marks', {
            'applied': apply, 'snapshot': snapshot, 'visible_before': before,
            'visible_after': after, 'flagged_problems': plan['reasons'],
            'guard': plan['guard'], 'item_flags': flags, 'item_unflags': unflags,
            'edits': plan['edits'],
        }, options['report_dir'])
        out('Отчёт: {}'.format(path))
