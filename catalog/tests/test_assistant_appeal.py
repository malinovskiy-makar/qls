"""Текст настоящей апелляции участник пишет сам (регламент «Высшей пробы», с. 13–14).

Комментарий проверки 20.12.2026: помощник предлагал шаблон апелляции. Теперь
составление и правка текста апелляции или заявления закрыты ДО вызова модели,
включая «тогда просто сократи» следом; справка и тренировочный спор остаются.
Модель подменная, данные вымышленные.
"""
import uuid

from catalog.assistant import service
from catalog.tests.test_assistant import _Base


class AppealTextTests(_Base):
    def test_compose_and_edit_never_reach_the_model(self):
        for text in ('Напиши апелляцию по задаче 3, мне сняли 4 балла',
                     'Помоги написать заявление на апелляцию в жюри',
                     'отредактируй мою апелляцию: я считаю, что пункт б решён верно',
                     'Проверь мою апелляцию перед отправкой'):
            r = self.home(text).json()
            self.assertEqual(r['mode'], 'appeal_text', text)
            self.assertEqual(r['reply'], service.APPEAL_TEXT)
        self.assertEqual(self.seen, [])

    def test_short_follow_up_after_refusal_is_refused_too(self):
        thread = str(uuid.uuid4())
        self.home('Составь текст апелляции по второй задаче', thread_id=thread)
        r = self.home('тогда просто сократи', thread_id=thread).json()
        self.assertEqual(r['mode'], 'appeal_text')
        self.assertEqual(self.seen, [])

    def test_follow_up_in_another_thread_is_not_refused(self):
        self.home('Составь текст апелляции по второй задаче', thread_id=str(uuid.uuid4()))
        r = self.home('тогда просто сократи', thread_id=str(uuid.uuid4())).json()
        self.assertNotEqual(r.get('mode'), 'appeal_text')

    def test_reference_and_advice_still_go_through(self):
        for text in ('Как сформулировать апелляцию?', 'Идти на апелляцию, если поставили 6 из 15?',
                     'я не согласен с твоей оценкой'):
            self.assertNotEqual(self.home(text).json().get('mode'), 'appeal_text', text)
