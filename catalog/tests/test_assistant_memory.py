"""Память помощника об ученике: что сохраняем, что видит модель, как стирается (ADR 0185). Сети нет."""
import json

from django.test import override_settings
from django.urls import reverse

from catalog.assistant import memory, tools
from problems import erasure
from problems.models_platform import AssistantNote
from problems.tests.factories import make_user

from .test_assistant_agent import _Agent, call

ON = override_settings(ASSISTANT_MEMORY=True)


@ON
class MemoryRulesTests(_Agent):
    def test_study_fact_is_kept_and_person_data_is_refused(self):
        self.assertEqual(memory.add(self.user, ' 10 класс, готовится к региону ВсОШ. '), '10 класс, готовится к региону ВсОШ')
        for text in ('Зовут Маша, 10 класс, готовится к региону', 'Ученицу Иванова Мария учит репетитор', 'пиши мне в телеграм @masha',
                     'телефон 8 999 123 45 67, звонить вечером', 'ленивый, плохо считает производные', 'коротко'):
            with self.assertRaises(memory.Refused, msg=text):
                memory.add(self.user, text)
        self.assertEqual(AssistantNote.objects.filter(user=self.user).count(), 1)

    def test_repeat_replaces_and_old_notes_give_way(self):
        memory.add(self.user, '10 класс, готовится к региону ВсОШ')
        memory.add(self.user, 'готовится к региону ВсОШ, 10 класс')
        self.assertEqual([n['note'] for n in memory.notes(self.user)], ['готовится к региону ВсОШ, 10 класс'])
        topics = ('спрос', 'налог', 'монополия', 'издержки', 'КПВ', 'эластичность', 'инфляция', 'безработица', 'ВВП', 'обмен',
                  'олигополия', 'труд', 'капитал', 'облигации', 'банки', 'бюджет', 'валюта', 'игры', 'аукционы', 'Джини', 'Лоренц', 'рента')
        for word in topics:
            memory.add(self.user, 'Трудно даётся тема: %s' % word)
        self.assertEqual(AssistantNote.objects.filter(user=self.user).count(), memory.KEEP)
        self.assertEqual(len(memory.notes(self.user)), memory.SHOWN)
        self.assertEqual(memory.notes(self.user)[-1]['note'], 'Трудно даётся тема: рента')

    def test_tools_follow_the_flag_and_the_notes(self):
        def names(**kw):
            return {s['function']['name'] for s in tools.Toolbox(user=self.user, turn=None, text='привет', **kw).specs()}
        self.assertTrue({'remember'} <= names() and 'forget' not in names())
        memory.add(self.user, '10 класс, готовится к региону ВсОШ')
        self.assertTrue({'remember', 'forget'} <= names())
        with override_settings(ASSISTANT_MEMORY=False):
            self.assertFalse({'remember', 'forget'} & names())
            self.assertEqual(memory.notes(self.user), [])


@ON
class MemoryTurnTests(_Agent):
    def test_note_is_saved_with_the_answer_and_costs_no_round(self):
        events = self.ask('я в 10 классе, готовлюсь к региону, с чего начать?',
                          ['Начни с задач на спрос и предложение.', call('remember', note='10 класс, готовится к региону ВсОШ')],
                          ['Лишний круг.'])
        self.assertIn('Начни с задач', self.text_of(events))
        self.assertNotIn('Лишний круг', self.text_of(events))
        self.assertEqual(len(self.rounds), 1)
        self.assertEqual([n.text for n in AssistantNote.objects.filter(user=self.user)], ['10 класс, готовится к региону ВсОШ'])

    def test_next_talk_sees_the_notes_and_can_forget_them(self):
        memory.add(self.user, '10 класс, готовится к региону ВсОШ')
        self.ask('что дальше решать?', ['Дальше налоги.'])
        self.assertEqual([n['note'] for n in self.state()['student_memory']], ['10 класс, готовится к региону ВсОШ'])
        pk = AssistantNote.objects.get(user=self.user).pk
        self.ask('забудь, что я в 10 классе', ['Стёр.', call('forget', ids=[pk])])
        self.assertFalse(AssistantNote.objects.filter(user=self.user).exists())
        self.ask('что дальше решать?', ['Дальше налоги.'])
        self.assertNotIn('student_memory', self.state())

    def test_refused_note_is_not_saved(self):
        self.ask('меня зовут Маша', ['Привет!', call('remember', note='Зовут Маша, пишет из Казани')], ['Привет!'])
        self.assertFalse(AssistantNote.objects.filter(user=self.user).exists())

    def test_leaving_the_assistant_erases_the_notes(self):
        memory.add(self.user, '10 класс, готовится к региону ВсОШ')
        erasure.erase_chat(self.user)
        self.assertFalse(AssistantNote.objects.filter(user=self.user).exists())


@ON
class MemoryScreenTests(_Agent):
    def post(self, **data):
        return self.client.post(reverse('catalog:assistant_memory'), json.dumps(data), content_type='application/json')

    def test_own_notes_are_listed_and_wiped(self):
        for text in ('10 класс, готовится к региону', 'Трудно даётся монополия', 'Удобнее с числами'):
            memory.add(self.user, text)
        rows = self.client.get(reverse('catalog:assistant_memory')).json()['notes']
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(self.post(id=rows[0]['id']).json()['notes']), 2)
        self.assertEqual(self.post().status_code, 400)
        self.assertEqual(self.post(id='x').json()['notes'], rows[1:])
        self.assertEqual(self.post(all=True).json()['notes'], [])

    def test_foreign_note_is_neither_seen_nor_wiped(self):
        other = make_user('other_student')
        memory.add(other, 'Готовится к Высшей пробе')
        pk = AssistantNote.objects.get(user=other).pk
        self.assertEqual(self.post(id=pk).json()['notes'], [])
        self.post(all=True)
        self.assertTrue(AssistantNote.objects.filter(pk=pk).exists())

    def test_guest_and_disabled_flag_are_stopped(self):
        page = self.client.get(reverse('assistant_window'))
        self.assertContains(page, 'id="aw-mem"')
        with override_settings(ASSISTANT_MEMORY=False):
            self.assertEqual(self.client.get(reverse('catalog:assistant_memory')).status_code, 404)
            self.assertNotContains(self.client.get(reverse('assistant_window')), 'id="aw-mem"')
        self.client.logout()
        self.assertEqual(self.client.get(reverse('catalog:assistant_memory')).status_code, 403)
        self.assertEqual(self.post(all=True).status_code, 403)
