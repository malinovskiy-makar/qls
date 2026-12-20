"""Этап 4 редизайна: страница задачи — каркас, облачка, условие, решение и
ответ, похожие, карточка чата вёрсткой (мокап `problem_page_mockup.html`)."""
from django.test import TestCase
from django.urls import reverse

from problems.models import ProblemPart, Tag
from problems.models_platform import SavedProblem
from problems.tests.factories import (
    link_source, make_problem, make_source, make_topic, make_user,
)

CUT_TITLE = 'Известно, что монополист получает максимальную выр'
CUT_STATEMENT = ('Известно, что монополист получает максимальную выручку в точке '
                 '$P=20$, $Q=40$. Найдите функцию спроса.')


def _url(problem):
    return reverse('catalog:problem_detail', args=[problem.pk])


class ProblemPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.mon = make_topic('Монополия и ценовая дискриминация')
        cls.tag = Tag.objects.create(name='обратная индукция', slug='backward')
        cls.src = make_source('МатЭк')
        cls.p_named = make_problem('На школьной ярмарке спрос $Q_d = 120 - P$.',
                                   title='Вмешательство — 5', topic=cls.mon,
                                   difficulty=4, solution='1800')
        ProblemPart.objects.create(problem=cls.p_named, label='а', statement='Какие ставки?', order=1)
        ProblemPart.objects.create(problem=cls.p_named, label='б', statement='Сборы?', order=2)
        cls.p_named.tags.add(cls.tag)
        link_source(cls.p_named, cls.src)
        cls.p_cut = make_problem(CUT_STATEMENT, title=CUT_TITLE, topic=cls.mon,
                                 solution='Полное решение задачи длиннее тридцати знаков.',
                                 answer='42')
        cls.p_bare = make_problem('Задача без всего.')
        cls.p_test = make_problem('Выберите верное утверждение.', title='Тест про монополию',
                                  topic=cls.mon, problem_type='тест: один ответ', answer='б')
        for label, text in (('а', 'Первое'), ('б', 'Второе'), ('в', 'Третье')):
            ProblemPart.objects.create(problem=cls.p_test, label=label, statement=text,
                                       answer='', order=ord(label))
        cls.p_review = make_problem('С непроверенным решением.', title='Спорное решение',
                                    solution='Длинное решение, которое ещё не проверено человеком.',
                                    solution_needs_review=True, answer='7')

    def test_every_shape_renders(self):
        for problem in (self.p_named, self.p_cut, self.p_bare, self.p_test, self.p_review):
            self.assertEqual(self.client.get(_url(problem)).status_code, 200, problem.pk)

    def test_named_title_is_shown_and_cut_title_is_hidden(self):
        html = self.client.get(_url(self.p_named)).content.decode()
        self.assertIn('<h1 class="pd-title">Вмешательство — 5</h1>', html)
        self.assertIn('<title>Вмешательство — 5 — олимпиадная задача по экономике | Weconomics.ai</title>', html)
        html = self.client.get(_url(self.p_cut)).content.decode()
        self.assertNotIn('class="pd-title"', html)
        self.assertIn('<h1 class="sr-only">Задача: Монополия и ценовая дискриминация</h1>', html)
        self.assertIn('<title>Задача: Монополия и ценовая дискриминация — олимпиадная задача по экономике | Weconomics.ai</title>', html)
        html = self.client.get(_url(self.p_bare)).content.decode()
        self.assertIn('<h1 class="sr-only">Задача</h1>', html)

    def test_number_appears_nowhere_but_the_address(self):
        html = self.client.get(_url(self.p_named)).content.decode()
        body = html.split('<main')[1]
        self.assertNotIn('№', body)
        self.assertNotIn('Задача #', html)

    def test_page_uses_its_own_wide_column(self):
        # «Стол» (18.09.2026): задача — вид «stol» единого экрана во всю ширину окна.
        self.assertIn('<main class="stol stol--stol">', self.client.get(_url(self.p_named)).content.decode())
        # Вход каталога — вид «entry» единого экрана «Стол» во всю ширину окна (18.09.2026).
        self.assertIn('<main class="stol stol--entry">', self.client.get('/catalog/').content.decode())

    def test_clouds_link_to_the_catalog_with_that_filter(self):
        html = self.client.get(_url(self.p_named)).content.decode()
        self.assertIn('class="pp pp--topic" href="/catalog/?topic=%d" style="--gc: var(--map-g-micro)">'
                      'Монополия и ценовая дискриминация</a>' % self.mon.pk, html)
        self.assertIn('class="pp pp--tag" href="/catalog/?tag=%d" style="--gc: var(--map-g-micro)">'
                      'обратная индукция</a>' % self.tag.pk, html)
        # «Стол» (README §3): звёзды рядом с темами, вид и характер — строкой ниже словами.
        self.assertIn('<a class="pp-stars" href="/catalog/?difficulty=4" aria-label="сложность 4">★★★★☆</a>', html)
        self.assertIn('<a class="pp-w" href="/catalog/?type=open">развёрнутая задача</a>', html)
        # Чип источника без адреса — текст, не ссылка (17.09.2026: ссылка ведёт на первоисточник).
        self.assertIn('<span class="pp pp--src">МатЭк</span>', html)
        test_html = self.client.get(_url(self.p_test)).content.decode()
        self.assertIn('href="/catalog/?type=test&amp;test_type=single">'
                      'тест · один верный</a>', test_html)

    def test_empty_properties_render_nothing(self):
        html = self.client.get(_url(self.p_cut)).content.decode()
        # Проверяем РАЗМЕТКУ (класс на элементе), а не текст страницы: правила
        # `.pp--tag` лежат в CSS и есть всегда.
        for absent in ('class="pp pp--tag"', 'class="pp-stars"', 'class="pp pp--src"', 'class="pp-tags-btn"',
                       'id="pp-tags-list"'):
            self.assertNotIn(absent, html)
        self.assertIn('class="pp pp--topic"', html)

    def test_answer_and_solution_are_separate(self):
        # С 24.09 решение — запросом вошедшего (ADR 0129), не в разметке.
        self.client.force_login(make_user('sol_separate'))

        def sol(problem):
            return self.client.post(reverse('catalog:api_solution', args=[problem.pk]), '{}',
                                    content_type='application/json').json()['html']

        html = sol(self.p_named)
        self.assertIn('Ответ: <b class="math-content">1800</b>', html)
        self.assertNotIn('class="sol-body"', html)
        self.assertIn('<h3>Ответ</h3>', html)
        html = sol(self.p_cut)
        self.assertIn('<h3>Решение</h3>', html)
        self.assertIn('Полное решение задачи длиннее тридцати знаков.', html)
        self.assertIn('Ответ: <b class="math-content">42</b>', html)
        html = sol(self.p_review)
        self.assertNotIn('ещё не проверено человеком', html)
        self.assertIn('Ответ: <b class="math-content">7</b>', html)
        self.assertNotIn('id="sol-btn"', self.client.get(_url(self.p_bare)).content.decode())

    def test_short_solution_with_answer_label_is_not_doubled(self):
        """Аудит 19.12 (задача 29970): решение «Ответ: Первый игрок» стало ответом
        и показывалось как «Ответ: Ответ: Первый игрок»."""
        self.client.force_login(make_user('sol_label'))
        problem = make_problem('Игра с камнями: кто выигрывает?', title='Камни',
                               solution='Ответ: Первый игрок')
        html = self.client.post(reverse('catalog:api_solution', args=[problem.pk]), '{}',
                                content_type='application/json').json()['html']
        self.assertIn('Ответ: <b class="math-content">Первый игрок</b>', html)
        self.assertNotIn('Ответ: Ответ', html)

    def test_solution_needs_soft_confirmation_before_reveal(self):
        self.client.force_login(make_user('sol_confirm'))
        html = self.client.get(_url(self.p_named)).content.decode()
        # С S3 (18.09.2026) подтверждение — карточка ленты помощи из шаблона.
        self.assertIn('<template id="help-confirm-tpl">', html)
        # Текст подтверждения — README §4 (прежний про «отправку попытки» убран).
        self.assertIn('Открыть эталонное решение? В статистике задача будет отмечена как «посмотрел решение».', html)
        self.assertIn('data-confirm="yes"', html)
        self.assertIn('data-confirm="no"', html)

    def test_parts_live_inside_the_statement(self):
        html = self.client.get(_url(self.p_named)).content.decode()
        self.assertIn('<ol class="parts">', html)
        self.assertIn('<b>а)</b>', html)
        # Попытка одна на всю задачу — режим «Проверь решение» помощи, а не поле у пункта.
        self.assertEqual(html.count('class="help-foot'), 1)
        self.assertNotIn('id="sv-text"', html)

    def test_test_options_are_playable_tiles(self):
        """Этап 7: варианты теста — кнопки игры, а не статичные плитки."""
        html = self.client.get(_url(self.p_test)).content.decode()
        # Считаются только варианты: с PR 19 в шапке есть ещё кнопка снегопада.
        self.assertEqual(html.count('data-l="а" aria-pressed="false"')
                         + html.count('data-l="б" aria-pressed="false"')
                         + html.count('data-l="в" aria-pressed="false"'), 3)
        self.assertIn('<span class="opt-l">а</span>', html)
        centre = html.split('id="stol-help"')[0]
        self.assertEqual(centre.count('Показать ответ'), 1)
        self.assertNotIn('id="sol-btn"', html)
        self.assertNotIn('Ответ: <b class="math-content">б</b>', html)

    def test_similar_cards_and_link(self):
        others = [make_problem('Похожая %d.' % i, topic=self.mon, difficulty=3) for i in range(4)]
        hidden = make_problem('Скрытая похожая.', flagged=True)
        self.p_named.similar_problems.set(others + [hidden])
        # «Похожие» — вкладка ленты «Стола» (README §3), блока под условием нет.
        html = self.client.get(_url(self.p_named)).content.decode()
        rail = html[html.index('id="stol-rail-list"'):html.index('</aside>', html.index('id="stol-rail-list"'))]
        self.assertEqual(rail.count('<a class="rail-row'), 4)
        self.assertNotIn('Скрытая похожая', rail)
        self.assertIn('<span class="rail-topic-l">Монополия и ценовая дискриминация</span>', rail)
        self.assertIn('★★★<span class="rail-star-off">☆</span><span class="rail-star-off">☆</span>', rail)
        self.assertNotIn('class="sim"', html)
        bare = self.client.get(_url(self.p_bare)).content.decode()
        self.assertIn('Похожих задач в банке нет.', bare)

    def test_save_button_only_for_logged_in_and_reflects_state(self):
        self.assertNotIn('id="save-btn"', self.client.get(_url(self.p_named)).content.decode())
        user = make_user('reader')
        self.client.force_login(user)
        html = self.client.get(_url(self.p_named)).content.decode()
        self.assertIn('id="save-btn"', html)
        self.assertIn('aria-pressed="false"\n          aria-label="Сохранить"', html)
        SavedProblem.objects.create(owner=user, catalog_problem=self.p_named)
        html = self.client.get(_url(self.p_named)).content.decode()
        self.assertIn('class="tb-btn is-on"', html)
        self.assertIn('aria-pressed="true"\n          aria-label="Сохранено"', html)

    def test_teacher_gets_homework_button(self):
        self.client.force_login(make_user('tutor', role='teacher'))
        html = self.client.get(_url(self.p_named)).content.decode()
        # С S5 (18.09.2026) «+ В домашку» заменена корзиной репетитора (README §7).
        self.assertIn('id="basket-toggle" data-basket="%d"' % self.p_named.pk, html)
        self.assertIn('catalog/js/stol_basket.js', html)
        self.assertNotIn('toggleHwDropdown', html)
        self.client.force_login(make_user('pupil'))
        html = self.client.get(_url(self.p_named)).content.decode()
        self.assertNotIn('basket-toggle', html)
        self.assertNotIn('stol_basket.js', html)

    def test_ai_card_needs_an_available_model(self):
        # Без ключа ИИ карточки нет вовсе (правило нуля); с моделью — есть.
        # С 15.09.2026 у чата свой поставщик (CATALOG_CHAT_PROVIDER), не AI_PROVIDER.
        # С 24.09.2026 подсказка про выделение — вошедшему, строки про профиль нет.
        self.client.force_login(make_user('ai_card_reader'))
        with self.settings(CATALOG_CHAT_PROVIDER='anthropic'):
            self.assertNotIn('Выделите фрагмент условия', self.client.get(_url(self.p_named)).content.decode())
        with self.settings(CATALOG_CHAT_PROVIDER='fake'):
            html = self.client.get(_url(self.p_named)).content.decode()
        # С 24.09.2026 вместо постоянной подсказки — совет один раз карточкой.
        self.assertNotIn('Выделите фрагмент условия, чтобы обсудить его с ИИ', html)
        self.assertIn('История чата в этой задаче сохраняется. Выделите фрагмент условия или ответа ИИ, чтобы обсудить именно его.', html)
        self.assertNotIn('Данные профиля ему не передаются', html)
        self.assertNotIn('class="ai-note"', html)
