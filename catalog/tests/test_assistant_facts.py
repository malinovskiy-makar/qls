"""Проверки независимого ревью R5 (Codex, 20.12.2026): файл R5/test_facts.py дословно.

Ожидания не менялись. Все данные вымышленные, только подменный поставщик.
"""
# ruff: noqa
import uuid
from datetime import date
from django.test import override_settings
from catalog.tests.test_assistant import _Base
from catalog.assistant import context, meter, service
from olympiads.models import FactSource, Olympiad, OlympiadEvent, OlympiadStage
from problems.models import AiUsageLog
from decimal import Decimal

class R4Facts(_Base):
    def setUp(self):
        super().setUp()
        src=FactSource.objects.create(url='https://example.invalid/season',title='Сценарий',verified_at=date(2026,10,2))
        self.o = Olympiad.objects.create(slug='mosh', name_full='МОШ', name_short='МОШ',
                                            organizer='Демо', is_published=True)
        st=OlympiadStage.objects.create(olympiad=self.o, code='final', name='Финал')
        for kind,day in [('registration_close',4),('stage',23),('results',26)]:
            OlympiadEvent.objects.create(olympiad=self.o,stage=st,academic_year='2026/27',
                        date_start=date(2027,2,day),date_status='confirmed',kind=kind,source=src)

    def test_21_registration(self):
        self.assertIn('04.02.2027',self.home('Когда конец регистрации на МОШ?').json()['reply'])

    def test_22_result(self):
        self.assertIn('26.02.2027',self.home('Когда результаты МОШ?').json()['reply'])

    def test_23_bvi(self):
        self.assertNotIn('23.02.2027',self.home('Диплом МОШ даёт БВИ?').json()['reply'])

    def test_24_lore_control(self):
        self.assertIn('23.02.2027',self.home('Когда финал МОШ?').json()['reply'])

    def test_25_repeat_sources(self):
        k=str(uuid.uuid4())
        def send():
            return self.home('Когда финал МОШ?',turn_uuid=k).json()['sources']
        one,two=send(),send()
        self.assertTrue(one)
        self.assertEqual(one,two)

    def test_26_cost_all(self):
        AiUsageLog.objects.create(user=self.user,kind='catalog_check',model_name='glm-5.3',
                                  cost_usd=Decimal('0.75'))
        self.assertGreaterEqual(meter.spent_month(),Decimal('0.75'))

    def test_27_order(self):
        self.assertNotEqual(self.home('Расписание МОШ').json()['mode'],'plan')

    def test_28_score_word(self):
        self.assertTrue(service.why_rejected('Я бы дал семь баллов.', 'check', self.problem,'проверь'))

