"""Кнопка на готовый график под ответом помощника (28.12.2026)."""
import base64
import json

from django.test import SimpleTestCase, override_settings

from catalog.assistant import graph

from .test_assistant_agent import _Agent, call


def opened(href):
    raw = href.split('#f=1j', 1)[1]
    return json.loads(base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)))


class LinkTests(SimpleTestCase):
    def test_link_carries_the_model_and_formulas(self):
        label, href = graph.link({'model': 'tax', 'demand': '100 − 2Q', 'supply': '10 + Q', 'tax': 15, 'q_max': 60, 'p_max': 120})
        self.assertTrue(href.startswith('/calc2/#f=1j'))
        self.assertEqual(opened(href), {'v': 1, 'model': 'tax', 'set': {'demand': '100 - 2Q', 'supply': '10 + Q', 'tax': 15},
                                        'view': {'Qmax': 60, 'Pmax': 120}})
        self.assertEqual(label, 'Налог на графике')

    def test_bad_input_is_refused(self):
        for bad in ({'model': 'islm'}, {'model': 'sd', 'demand': '100 - Q'}, {'model': 'mono', 'demand': '100 - Q'},
                    {'model': 'sd', 'demand': 'a - bQ', 'supply': 'Q'}, {'model': 'costs', 'tc': '<img src=x>'},
                    {'model': 'tax', 'demand': '9-Q', 'supply': 'Q', 'tax': -1}):
            with self.assertRaises(graph.BadGraph, msg=bad):
                graph.link(bad)


@override_settings(ASSISTANT_GRAPHS=True)
class GraphToolTests(_Agent):
    def offered(self):
        return 'draw_graph' in {t['function']['name'] for t in self.rounds[-1][1]}

    def test_button_stands_under_the_answer(self):
        out = self.done(self.ask('Объясни равновесие на примере', ['Равновесие там, где кривые пересеклись.',
                                 call('draw_graph', model='sd', demand='100 - 2Q', supply='10 + Q')]))
        self.assertEqual(opened(out['actions'][0]['href'])['set']['demand'], '100 - 2Q')
        self.assertIn('пересеклись', out['reply'])

    def test_no_graph_while_the_answer_is_closed(self):
        self.ask('Дай намёк', ['Начни с выручки.'], problem_id=self.problem.pk, explicit_action='hint')
        self.assertFalse(self.offered())
        self.ask('Что такое эластичность?', ['Это чуткость спроса к цене.'])
        self.assertTrue(self.offered())

    def test_flag_off(self):
        with override_settings(ASSISTANT_GRAPHS=False):
            self.ask('Что такое эластичность?', ['Это чуткость спроса к цене.'])
        self.assertFalse(self.offered())
