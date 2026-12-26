"""История разговоров единого помощника и лимиты на аккаунт (20.12.2026).

Модель подменная (`fake`): её ответы квоту не тратят, поэтому потраченное
подкладывается строками журнала от `glm`. Время для лимитов фиксировано
(`quota._now`), сутки и месяц считаются по Москве.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone as dt_tz
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse

from catalog.assistant import quota, service
from catalog.tests.test_assistant import _Base
from problems.models_platform import AssistantThread, ChatTurn

# 12:00 по Москве 20.12.2026 (UTC+3).
NOON = datetime(2026, 12, 20, 9, 0, tzinfo=dt_tz.utc)
EXPLAIN = 'Объясни, кто на самом деле платит налог'


class _Api(_Base):
    def threads(self, **params):
        r = self.client.get(reverse('catalog:assistant_threads'), params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def thread_url(self, tid):
        return reverse('catalog:assistant_thread', args=[tid])

    def act(self, tid, **body):
        return self.client.post(self.thread_url(tid), json.dumps(body),
                                content_type='application/json')

    def make_thread(self, user=None, title='Разговор', created=None, updated=None, **kw):
        t = AssistantThread.objects.create(user=user or self.user, thread=uuid.uuid4(),
                                           title=title, **kw)
        fields = {}
        if created:
            fields['created_at'] = created
        if updated:
            fields['updated_at'] = updated
        if fields:
            AssistantThread.objects.filter(pk=t.pk).update(**fields)
        return t


class ThreadTests(_Api):
    def test_turn_creates_thread_with_auto_title(self):
        long_text = EXPLAIN + ' \u00b7 и почему \u2014 продавец или покупатель, если спрос неэластичен'
        r = self.home(long_text)
        self.assertEqual(r.status_code, 200, r.content)
        tid = r.json()['thread_id']
        t = AssistantThread.objects.get(user=self.user, thread=tid)
        self.assertTrue(t.title.startswith('Объясни, кто'))
        self.assertLessEqual(len(t.title), 61)
        self.assertNotIn('\u00b7', t.title)
        self.assertNotIn('\u2014', t.title)
        self.assertEqual((t.surface, t.title_auto, t.pinned), ('home', True, False))
        # Вторая реплика в тот же разговор: заголовок прежний, реплик две.
        r = self.home('А почему так?', thread_id=tid)
        self.assertEqual(r.json()['thread_id'], tid)
        listed = self.threads()['threads']
        self.assertEqual(len(listed), 1)
        self.assertEqual((listed[0]['id'], listed[0]['turns'], listed[0]['title']),
                         (tid, 2, t.title))

    def test_detail_returns_turns_in_order(self):
        tid = self.home(EXPLAIN).json()['thread_id']
        self.home('А почему так?', thread_id=tid)
        r = self.client.get(self.thread_url(tid))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual([x['text'] for x in body['turns']], [EXPLAIN, 'А почему так?'])
        first = body['turns'][0]
        for key in ('id', 'turn_uuid', 'text', 'quote', 'reply', 'envelope', 'mode',
                    'created_at', 'failed'):
            self.assertIn(key, first)
        self.assertFalse(first['failed'])
        self.assertIsNone(body['context_token'])

    def test_card_thread_carries_problem_and_context(self):
        with override_settings(AI_FAKE_REPLY=self._fake_setting()):
            out = service.turn(self.user, {'text': 'Как решать?', 'explicit_action': 'hint'},
                               'card', problem=self.problem)
        t = AssistantThread.objects.get(user=self.user, thread=out['thread_id'])
        self.assertEqual((t.problem_id, t.surface), (self.problem.pk, 'card'))
        body = self.client.get(self.thread_url(out['thread_id'])).json()
        self.assertEqual(body['problem_id'], self.problem.pk)
        self.assertIn('context_token', body)
        # Полка «В этом разговоре»: всё нужное приходит вместе с разговором и при привязке.
        bound = self.client.post(reverse('catalog:assistant_context'), json.dumps({'problem_id': self.problem.pk}),
                                 content_type='application/json').json()
        for task in (body['task'], bound['task']):
            self.assertEqual(task['id'], self.problem.pk)
            self.assertEqual(task['url'], reverse('catalog:problem_detail', args=[self.problem.pk]))
            self.assertTrue(task['intro'] and task['title'])
            self.assertNotIn('★', task['title'])
            self.assertTrue(all(x['href'].startswith('/') and x['label'] for x in task['more']))

    def test_isolation_between_accounts(self):
        mine = self.make_thread(title='Мой')
        theirs = self.make_thread(user=self.other, title='Чужой')
        ChatTurn.objects.create(user=self.other, thread=theirs.thread, surface='home',
                                user_text='секрет соседа')
        ids = [x['id'] for x in self.threads()['threads']]
        self.assertEqual(ids, [str(mine.thread)])
        self.assertEqual(self.threads(q='секрет')['threads'], [])
        self.assertEqual(self.client.get(self.thread_url(theirs.thread)).status_code, 404)
        self.assertEqual(self.act(theirs.thread, action='delete').status_code, 404)
        theirs.refresh_from_db()
        self.assertIsNone(theirs.deleted_at)

    def test_rename_pin_unpin(self):
        a = self.make_thread(title='Первый', updated=NOON)
        b = self.make_thread(title='Второй', updated=NOON + timedelta(hours=1))
        r = self.act(a.thread, action='rename', title='  Налог   и спрос  ')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['thread']['title'], 'Налог и спрос')
        a.refresh_from_db()
        self.assertFalse(a.title_auto)
        self.assertEqual(self.act(a.thread, action='rename', title='  ').status_code, 400)
        self.assertEqual(self.act(a.thread, action='fly').status_code, 400)
        self.assertEqual([x['id'] for x in self.threads()['threads']], [str(b.thread), str(a.thread)])
        self.assertTrue(self.act(a.thread, action='pin').json()['thread']['pinned'])
        self.assertEqual([x['id'] for x in self.threads()['threads']], [str(a.thread), str(b.thread)])
        self.act(a.thread, action='unpin')
        self.assertEqual([x['id'] for x in self.threads()['threads']], [str(b.thread), str(a.thread)])

    def test_delete_hides_and_does_not_resurrect(self):
        tid = self.home(EXPLAIN).json()['thread_id']
        r = self.act(tid, action='delete')
        self.assertEqual((r.status_code, r.json()['ok']), (200, True))
        self.assertEqual(self.threads()['threads'], [])
        self.assertEqual(self.client.get(self.thread_url(tid)).status_code, 404)
        # Новая реплика в удалённый разговор открывает новый.
        r = self.home('А почему так?', thread_id=tid)
        new = r.json()['thread_id']
        self.assertNotEqual(new, tid)
        self.assertEqual([x['id'] for x in self.threads()['threads']], [new])
        self.assertIsNotNone(AssistantThread.objects.get(user=self.user, thread=tid).deleted_at)

    def test_search_by_title_and_student_text(self):
        a = self.make_thread(title='Эластичность')
        b = self.make_thread(title='Без темы')
        ChatTurn.objects.create(user=self.user, thread=b.thread, surface='home',
                                user_text='Про монополию и цену', reply='Ответ про ЭЛАСТИЧНОСТЬ')
        self.assertEqual([x['id'] for x in self.threads(q='эластичн')['threads']], [str(a.thread)])
        self.assertEqual([x['id'] for x in self.threads(q='МОНОПОЛ')['threads']], [str(b.thread)])

    def test_sort_recent_and_created(self):
        old = self.make_thread(title='Старый', created=NOON - timedelta(days=2), updated=NOON)
        new = self.make_thread(title='Новый', created=NOON - timedelta(days=1),
                               updated=NOON - timedelta(hours=5))
        recent = [x['id'] for x in self.threads(sort='recent')['threads']]
        created = [x['id'] for x in self.threads(sort='created')['threads']]
        self.assertEqual(recent, [str(old.thread), str(new.thread)])
        self.assertEqual(created, [str(new.thread), str(old.thread)])

    def test_access(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('catalog:assistant_threads')).status_code, 403)
        self.assertEqual(self.client.get(reverse('catalog:assistant_quota')).status_code, 403)
        self.client.force_login(self.user)
        with override_settings(WECO_ASSISTANT='off'):
            self.assertEqual(self.client.get(reverse('catalog:assistant_threads')).status_code, 404)
        self.assertEqual(self.client.get(self.thread_url('not-a-uuid')).status_code, 404)

    def test_quota_endpoint_and_list_carry_state(self):
        body = self.client.get(reverse('catalog:assistant_quota')).json()['quota']
        self.assertEqual((body['day_left'], body['day_limit'], body['month_limit']), (10, 10, 100))
        self.assertIn('quota', self.threads())


@mock.patch('catalog.assistant.quota._now', return_value=NOON)
class QuotaTests(_Api):
    def spend(self, n, mode='hint', at=NOON - timedelta(hours=1), provider='glm', error='',
              surface='home'):
        rows = [ChatTurn.objects.create(user=self.user, surface=surface, effective_mode=mode,
                                        provider=provider, error=error, user_text='x')
                for _ in range(n)]
        ChatTurn.objects.filter(pk__in=[r.pk for r in rows]).update(created_at=at)

    def ask(self, text=EXPLAIN, **extra):
        r = self.home(text, **extra)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_day_limit_refuses_without_model(self, _now):
        self.spend(10)
        out = self.ask()
        self.assertEqual(out['error_kind'], 'limit')
        self.assertEqual(out['reply'], quota.DAY_TEXT)
        self.assertEqual(self.seen, [])
        self.assertEqual(out['quota_state']['day_left'], 0)
        self.assertEqual(out['quota_state']['remaining_today'], 0)

    def test_navigation_does_not_spend_and_is_not_blocked(self, _now):
        self.spend(10)
        out = self.ask('Когда региональный этап ВсОШ?')
        self.assertNotEqual(out.get('error_kind'), 'limit')
        self.spend(3, mode='lore')
        self.spend(2, mode='refuse')
        self.assertEqual(quota.state(self.user)['day_left'], 0)

    def test_month_limit(self, _now):
        self.spend(100, at=datetime(2026, 12, 5, 9, 0, tzinfo=dt_tz.utc))
        state = quota.state(self.user)
        # Число на экране одно: месяц кончился — сегодня тоже ноль, а не «10» (22.12.2026).
        self.assertEqual((state['day_left'], state['month_left']), (0, 0))
        out = self.ask()
        self.assertEqual((out['error_kind'], out['reply']), ('limit', quota.MONTH_TEXT))
        self.assertEqual(self.seen, [])
        # Прошлый месяц не в счёт.
        ChatTurn.objects.filter(user=self.user).update(
            created_at=datetime(2026, 11, 30, 20, 0, tzinfo=dt_tz.utc))  # 23:00 МСК 30.11
        self.assertEqual(quota.state(self.user)['month_left'], 100)

    def test_heavy_limit_only_for_heavy_modes(self, _now):
        self.spend(3, mode='check')
        with override_settings(AI_FAKE_REPLY=self._fake_setting()):
            out = service.turn(self.user, {'text': 'Проверь мой ход', 'explicit_action': 'check'},
                               'card', problem=self.problem)
        self.assertEqual((out.get('error'), out['reply']), ('limit', quota.HEAVY_TEXT))
        self.assertEqual(self.seen, [])
        out = self.ask()
        self.assertNotIn('error_kind', out)
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(out['quota_state']['heavy_left'], 0)

    def test_moscow_day_boundary(self, now):
        # 10 ответов в 23:59 по Москве 19.12 (20:59 UTC).
        self.spend(10, at=datetime(2026, 12, 19, 20, 59, tzinfo=dt_tz.utc))
        now.return_value = datetime(2026, 12, 19, 20, 59, 50, tzinfo=dt_tz.utc)
        self.assertEqual(quota.state(self.user)['day_left'], 0)
        # 00:01 по Москве 20.12 (21:01 UTC 19.12): новые сутки, хотя по UTC ещё 19-е.
        now.return_value = datetime(2026, 12, 19, 21, 1, tzinfo=dt_tz.utc)
        self.assertEqual(quota.state(self.user)['day_left'], 10)
        out = self.ask()
        self.assertNotIn('error_kind', out)
        self.assertEqual(len(self.seen), 1)

    def test_not_counted_rows(self, _now):
        self.spend(4, provider='fake')
        self.spend(3, error='other: provider down')
        self.spend(2, mode='fallback')
        self.spend(2, mode='site')
        self.spend(2, surface='')  # старый чат карточки, не единый помощник
        self.assertEqual(quota.state(self.user)['day_left'], 10)

    def test_failure_does_not_spend(self, _now):
        self.fail_next = True
        out = self.ask()
        self.assertTrue(out.get('error_kind'))
        row = ChatTurn.objects.get(user=self.user, user_text=EXPLAIN)
        self.assertTrue(row.error)
        ChatTurn.objects.filter(pk=row.pk).update(provider='glm', created_at=NOON)
        self.assertEqual(quota.state(self.user)['day_left'], 10)

    def test_pending_row_reported(self, _now):
        row = ChatTurn(user=self.user, surface='home', effective_mode='solve', provider='glm')
        state = quota.state(self.user, pending=row)
        self.assertEqual((state['day_left'], state['heavy_left']), (9, 2))

    def test_per_minute(self, _now):
        self.spend(5, at=NOON - timedelta(seconds=20))
        out = self.ask()
        self.assertEqual((out['error_kind'], out['reply']), ('limit', quota.MINUTE_TEXT))
        self.assertEqual(self.seen, [])

    def test_parallel_request_refused_and_lock_released(self, _now):
        key = 'assistant:busy:%s' % self.user.pk
        cache.add(key, 1, 150)
        try:
            out = self.ask()
        finally:
            cache.delete(key)
        self.assertEqual((out['error_kind'], out['reply']), ('limit', quota.BUSY_TEXT))
        self.assertEqual(self.seen, [])
        out = self.ask('А почему так?')
        self.assertNotIn('error_kind', out)
        self.assertIsNone(cache.get(key))
        # Сбой модели тоже снимает блокировку.
        self.fail_next = True
        self.ask('Объясни ещё раз про налог')
        self.assertIsNone(cache.get(key))

    def test_vision_limits(self, _now):
        quota.check(self.user, kind='vision')
        row = quota.note(self.user, provider='glm')
        ChatTurn.objects.filter(pk=row.pk).update(created_at=NOON - timedelta(hours=1))
        with self.assertRaises(quota.Limited) as caught:
            quota.check(self.user, kind='vision')
        self.assertEqual(caught.exception.reason, 'vision_day')
        state = quota.state(self.user)
        self.assertEqual((state['vision_day_left'], state['vision_month_left'],
                          state['heavy_left'], state['day_left']), (0, 9, 2, 10))
        # Строка фото не попадает в историю разговоров.
        self.assertEqual(self.threads()['threads'], [])


class ErasureTests(_Api):
    def test_revoke_and_retention_remove_threads(self):
        from problems.erasure import erase_chat
        from problems.retention import _querysets

        old = self.make_thread(title='Старый', updated=datetime(2025, 1, 1, tzinfo=dt_tz.utc))
        fresh = self.make_thread(title='Свежий')
        edge = datetime(2025, 6, 1, tzinfo=dt_tz.utc)
        self.assertEqual(list(_querysets(edge)['problems.AssistantThread']), [old])
        erase_chat(self.user)
        self.assertFalse(AssistantThread.objects.filter(pk__in=[old.pk, fresh.pk]).exists())
