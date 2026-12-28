"""«Спросить ИИ» на доске ведёт основной помощник (catalog/assistant/board.py). Сети и денег нет."""
import json
import uuid

from django.test import override_settings

from catalog.assistant import review
from problems.models_platform import AssistantThread, ChatAttachment, ChatTurn

from .test_assistant_agent import call
from .test_assistant_files import _Files, images_in
from .test_board_ask import URL, _png

CONDITION = 'Монополист: спрос Q = 100 - P, издержки TC = 20Q, потоварный налог 10 на производителя. Найди цену и выпуск.'
WORK = '1| $MR = 100 - 2Q$\n2| $100 - 2Q = ⟦30|80⟧$'
SOLVED = '1. MR = 100 - 2Q\nОБЯЗАТЕЛЬНО: максимум\nОТВЕТ: Q = 35, P = 65'


@override_settings(ASSISTANT_CHECK_STEPS=True, ASSISTANT_ANALOGUES=False, ASSISTANT_RETRIEVAL=True)
class BoardTests(_Files):
    def board(self, *rounds, status=200, **body):
        """Запрос доски одним JSON."""
        data = {'mode': 'mistake', 'image': _png(), 'turn_uuid': str(uuid.uuid4()), 'thread_id': str(uuid.uuid4()), **body}
        self.sent = data
        self.calls = []

        def helper(system, text):
            kind = 'read' if system[0] == review.READ else 'solve'
            self.calls.append(kind)
            return WORK if kind == 'read' else SOLVED
        with self.script(*(rounds or (['Ответ.'],))), override_settings(AI_FAKE_REPLY=helper):
            r = self.client.post(URL, json.dumps(data), content_type='application/json')
            self.assertEqual(r.status_code, status, getattr(r, 'content', ''))
            self.raw = b''.join(r.streaming_content).decode() if r.streaming else ''
        return r if r.streaming else r.json()

    def tools(self):
        return {s['function']['name'] for s in self.rounds[-1][1]}

    def test_mistake_is_checked_in_three_steps(self):
        out = self.board(['Во второй строке $MC$ без налога.'], problem_id=self.problem.pk)
        self.assertEqual((out['reply'], out['mode']), ('Во второй строке $MC$ без налога.', 'check'))
        self.assertIn('read', self.calls)
        state = self.state()
        self.assertIn('⟦30|80⟧', state['work_read']['pages'])
        self.assertIn('доск', state['board'])
        self.assertEqual(state['open_task']['id'], self.problem.pk)
        self.assertEqual(len(images_in(self.rounds[0][0])), 1)
        self.assertFalse(self.tools() & {'confirm_reading', 'ask_choice', 'site_links', 'draw_graph', 'show_tasks'})
        self.assertIn('calculate', self.tools())
        row = ChatTurn.objects.get()
        self.assertEqual((row.surface, row.problem_id), ('board', self.problem.pk))
        self.assertEqual(AssistantThread.objects.get().surface, 'card')

    def test_condition_written_on_the_board_is_solved(self):
        self.board(statement=CONDITION)
        self.assertEqual(sorted(self.calls), ['read', 'solve'])
        self.assertIn('own_solution', self.state())
        self.assertEqual(AssistantThread.objects.get().surface, 'home')

    def test_explain_is_one_quick_round(self):
        out = self.board([call('search_knowledge', query='предельная выручка')], ['Это $MR$.'], mode='explain')
        self.assertEqual((out['reply'], self.calls), ('Это $MR$.', []))
        self.assertNotIn('deep_work', self.state(0))
        self.assertNotIn('reference', self.state(0))
        self.assertNotIn('search_tasks', self.state(0))
        self.assertIn('search_knowledge', self.tools())

    def test_talk_about_the_same_piece_goes_on(self):
        self.board(mode='explain')
        thread = self.sent['thread_id']
        out = self.board(['Да, верно.'], mode='ask', question='а если налог 20, что изменится?', image=None, thread_id=thread)
        self.assertEqual((out['reply'], out['thread_id']), ('Да, верно.', thread))
        self.assertEqual(len(images_in(self.rounds[-1][0])), 1)
        self.assertEqual(ChatAttachment.objects.count(), 1)
        self.assertEqual(ChatTurn.objects.exclude(attachment=None).count(), 1, 'второй раз лист в лимит фото не идёт')

    def test_same_key_is_answered_once(self):
        first = self.board(['Первый.'])
        with self.script(['Второй.']):
            again = self.client.post(URL, json.dumps(self.sent), content_type='application/json').json()
        self.assertEqual((again['reply'], again['delivery_status']), (first['reply'], 'repeat'))
        self.assertEqual(ChatAttachment.objects.count(), 1)

    def test_stream(self):
        r = self.board(['Ответ.'], mode='explain', stream=True)
        self.assertTrue(r['Content-Type'].startswith('text/event-stream'))
        self.assertIn('event: done', self.raw)

    def test_bad_requests_leave_nothing_behind(self):
        for body in ({'mode': 'solve_for_me'}, {'image': None}, {'mode': 'ask', 'question': ' '},
                     {'image': 'data:image/svg+xml;base64,PHN2Zz4='}, {'turn_uuid': 'x'}):
            self.assertTrue(self.board(status=400, **body)['message'])
        self.assertEqual((ChatTurn.objects.count(), ChatAttachment.objects.count()), (0, 0))

    def test_old_board_and_other_people_keep_the_old_way(self):
        with override_settings(CATALOG_CHAT_PROVIDER='fake', CATALOG_CHAT_MODEL='m', CATALOG_CHAT_VISION_MODEL='',
                               AI_FAKE_REPLY=json.dumps({'reply': 'По-старому.'})):
            for flags, body in (({}, {'turn_uuid': None}), ({'WECO_ASSISTANT': 'off'}, {})):
                data = {'mode': 'explain', 'image': _png(), 'turn_uuid': str(uuid.uuid4()), **body}
                with override_settings(**flags):
                    out = self.client.post(URL, json.dumps(data), content_type='application/json').json()
                self.assertEqual(out, {'reply': 'По-старому.'})
        self.assertFalse(ChatTurn.objects.exists())
