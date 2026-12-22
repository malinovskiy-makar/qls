"""Карточка задачи с помощником (MVP 20.12.2026): только при `policy.enabled`.

Сотрудник на dev (WECO_ASSISTANT=staff) видит: авторское решение кнопкой под
условием вместо ступени лестницы, вкладки «Подсказки N/M | Спросить ИИ»,
ссылку «Открыть в окне помощника», ручку ширины панели и строку «ИИ может
ошибаться». Всем остальным карточка прежняя байт в байт.
"""
import re

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from problems.models import Hint
from problems.models_platform import ProblemProgress
from problems.tests.factories import make_problem, make_topic, make_user


def _help(html):
    start = html.index('<aside class="help-panel"')
    return html[start:html.index('</aside>', start)]


def _center(html):
    start = html.index('id="stol-center"')
    return html[start:html.index('<div class="desk-side desk-side--help"', start)]


def _stable(html):
    """Страница без того, что меняется от запроса к запросу (токены CSRF, nonce)."""
    html = re.sub(r'csrfmiddlewaretoken" value="[^"]+"', 'csrf', html)
    html = re.sub(r'(csrf[_-]?token["\']?\s*[:=]\s*["\'])[^"\']+', r'\1x', html, flags=re.I)
    return re.sub(r'nonce="[^"]+"', 'nonce', html)


@override_settings(CATALOG_CHAT_PROVIDER='fake', AI_PROVIDER='fake', WECO_ASSISTANT='staff')
class AssistantCardTests(TestCase):

    def setUp(self):
        cache.clear()
        topic = make_topic('Монополия и ценовая дискриминация', is_canonical=True)
        self.problem = make_problem('Монополист продаёт электроэнергию.', topic=topic,
                                    title='Двухступенчатый тариф монополиста',
                                    solution='Полное решение задачи длиннее тридцати знаков: $MR = MC$.')
        for i in range(3):
            Hint.objects.create(problem=self.problem, text='Подсказка номер %d.' % (i + 1), order=i)
        self.staff = make_user('card_staff', is_staff=True)
        self.student = make_user('card_student')

    def _page(self, user):
        self.client.force_login(user)
        return self.client.get(reverse('catalog:problem_detail', args=[self.problem.pk])).content.decode()

    def test_staff_sees_solution_button_under_condition(self):
        html = self._page(self.staff)
        center = _center(html)
        self.assertIn('class="solbtn" id="solbtn" data-step="sol"', center)
        self.assertIn('Открыть авторское решение', center)
        self.assertIn('<div class="sol-feed" id="sol-feed" aria-live="polite"></div>', center)
        # Ступени «Эталонное решение» и кнопки «Решение» в панели больше нет.
        panel = _help(html)
        self.assertNotIn('data-step="sol"', panel)
        self.assertNotIn('Эталонное решение', panel)
        self.assertNotIn('data-help-open="sol"', html)
        # Подтверждение прежнее, слово «авторское».
        self.assertIn('Открыть авторское решение? В статистике задача будет отмечена как «посмотрел решение».', html)

    def test_staff_sees_tabs_window_link_grip_and_note(self):
        panel = _help(self._page(self.staff))
        self.assertIn('data-tab="hints"', panel)
        self.assertIn('role="tablist"', panel)
        self.assertIn('Подсказки <span class="n" id="seg-hints-n">0/3</span>', panel)
        self.assertIn('data-tab-to="ai"', panel)
        self.assertIn('id="help-body" role="tabpanel" aria-labelledby="seg-hints"', panel)
        self.assertIn('<button type="button" class="seg-task" data-stol="help">Задача</button>', panel)
        self.assertIn('class="win-link" id="win-link" href="/assistant/?problem=%d"' % self.problem.pk, panel)
        self.assertIn('Открыть в окне помощника', panel)
        self.assertIn('role="separator" aria-orientation="vertical"', panel)
        self.assertIn('aria-valuemin="340" aria-valuemax="560" aria-valuenow="392"', panel)
        self.assertIn('ИИ может ошибаться. Проверяй важное.', panel)
        self.assertIn('Запросов сегодня: осталось <b id="sv-remaining">', panel)

    def test_new_visible_strings_have_no_dash_or_middot(self):
        html = self._page(self.staff)
        panel, center = _help(html), _center(html)
        seg = panel[panel.index('<div class="help-seg">'):panel.index('<div class="help-body"')]
        zone = center[center.index('<section class="sol-zone"'):center.index('</section>', center.index('sol-zone'))]
        for chunk in (seg, zone):
            text = re.sub(r'<[^>]+>', ' ', re.sub(r'\{%.*?%\}', '', chunk))
            self.assertNotIn('—', text)
            self.assertNotIn(' · ', text)

    def test_viewed_solution_is_drawn_under_condition_not_in_panel(self):
        ProblemProgress.objects.create(user=self.staff, problem=self.problem, status='opened',
                                       hints_opened=1, solution_viewed=True)
        html = self._page(self.staff)
        center = _center(html)
        self.assertIn('class="solbtn" id="solbtn" data-step="sol" hidden', center)
        self.assertIn('feed-sol', center[center.index('id="sol-feed"'):])
        self.assertNotIn('feed-sol', _help(html))
        self.assertIn('Подсказки <span class="n" id="seg-hints-n">1/3</span>', _help(html))

    def test_cfg_carries_window_url_only_for_assistant(self):
        self.assertIn('"assistantCard": true', self._page(self.staff))
        self.assertNotIn('assistantCard', self._page(self.student))

    def test_student_card_is_unchanged(self):
        html = self._page(self.student)
        for marker in ('class="solbtn"', 'help-seg', 'class="grip"', 'win-link', 'ИИ может ошибаться',
                       'data-tab=', 'sol-zone', '/assistant/?problem='):
            self.assertNotIn(marker, html)
        panel = _help(html)
        self.assertIn('data-step="sol"', panel)
        self.assertIn('Открыть эталонное решение?', html)

    def test_student_page_is_byte_identical_with_flag_on_and_off(self):
        on = _stable(self._page(self.student))
        with self.settings(WECO_ASSISTANT='off'):
            off = _stable(self._page(self.student))
        self.assertEqual(_help(on), _help(off))
        self.assertEqual(_center(on), _center(off))

    @override_settings(WECO_ASSISTANT='off')
    def test_staff_without_flag_sees_old_card(self):
        html = self._page(self.staff)
        for marker in ('class="solbtn"', 'help-seg', 'class="grip"', 'win-link', 'ИИ может ошибаться'):
            self.assertNotIn(marker, html)
        self.assertIn('data-step="sol"', _help(html))

    def test_problem_without_hints_keeps_tabs(self):
        # 572 задачи каталога без подсказок: раньше вкладок помощи у них не было вовсе.
        Hint.objects.filter(problem=self.problem).delete()
        panel = _help(self._page(self.staff))
        self.assertIn('role="tablist"', panel)
        self.assertIn('data-tab="ai"', panel)
        self.assertNotIn('seg-hints-n', panel)
        self.assertIn('К этой задаче подсказок пока нет', panel)
        self.assertIn('win-link', panel)
        self.assertIn('class="grip"', panel)

    def test_guest_sees_old_card(self):
        self.client.logout()
        html = self.client.get(reverse('catalog:problem_detail', args=[self.problem.pk])).content.decode()
        self.assertNotIn('class="solbtn"', html)
        self.assertNotIn('help-seg', html)
