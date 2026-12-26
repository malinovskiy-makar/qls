"""Новая главная (19.12.2026): живые данные и правило нуля.

Главная говорит фактами: числа каталога, даты туров, льготы, имена олимпиад.
Каждый факт берётся из базы через `catalog/home_data.py`. Здесь проверяется,
что факт есть, когда он есть в базе, и что его нет, когда нет данных:
неподтверждённая дата не превращается в обратный отсчёт, пустая соцсеть не
выходит на экран заглушкой.
"""
from datetime import date, timedelta
from unittest import mock

from django.test import TestCase

from catalog import home_data
from olympiads.models import (
    Olympiad, OlympiadBenefit, OlympiadEvent, OlympiadStage, OlympiadVariant,
    UniversityProgram,
)
from problems.tests.factories import make_problem

TODAY = date(2026, 12, 19)


def make_olympiad(slug, short, published=True):
    return Olympiad.objects.create(
        slug=slug, name_full=short, name_short=short, organizer='Организатор',
        is_published=published)


class CountsTests(TestCase):
    def test_with_solution_follows_the_catalog_filter(self):
        """«С решением» = фильтр каталога `has_solution=1`: непустое и проверенное."""
        make_problem('Без решения.')
        make_problem('С решением.', solution='Разбор.')
        make_problem('Решение ждёт проверки.', solution='Разбор.',
                     solution_needs_review=True)
        make_problem('Скрытая с решением.', solution='Разбор.', flagged=True)
        numbers = home_data.counts()
        self.assertEqual(numbers['problems'], 3)
        self.assertEqual(numbers['with_solution'], 1)

    def test_only_published_olympiads_are_counted(self):
        make_olympiad('vseros', 'ВсОШ')
        make_olympiad('draft', 'Черновик', published=False)
        self.assertEqual(home_data.counts()['olympiads'], 1)
        self.assertEqual(home_data.olympiad_names(), ['ВсОШ'])


class OlympiadCardsTests(TestCase):
    def setUp(self):
        self.vseros = make_olympiad('vseros', 'ВсОШ')
        self.reg = OlympiadStage.objects.create(
            olympiad=self.vseros, code='reg', name='Региональный этап', order=3)

    def _event(self, **kw):
        kw.setdefault('olympiad', self.vseros)
        kw.setdefault('stage', self.reg)
        kw.setdefault('academic_year', '2026/27')
        return OlympiadEvent.objects.create(kind=OlympiadEvent.Kind.STAGE, **kw)

    def test_confirmed_date_becomes_a_countdown(self):
        self._event(date_start=TODAY + timedelta(days=38),
                    date_status=OlympiadEvent.DateStatus.CONFIRMED)
        card = home_data.olympiad_cards(today=TODAY)[0]
        self.assertEqual(card['days'], 38)
        self.assertEqual(card['what'], 'Региональный этап через')

    def test_unconfirmed_date_is_never_a_number(self):
        self._event(approx_text='обычно в январе',
                    date_status=OlympiadEvent.DateStatus.AWAITING)
        card = home_data.olympiad_cards(today=TODAY)[0]
        self.assertIsNone(card['days'])
        self.assertIsNone(card['date'])

    def test_past_tour_is_not_counted_down(self):
        self._event(date_start=TODAY - timedelta(days=1),
                    date_status=OlympiadEvent.DateStatus.CONFIRMED)
        self.assertIsNone(home_data.olympiad_cards(today=TODAY)[0]['date'])

    def test_unpublished_or_missing_olympiad_has_no_button(self):
        make_olympiad('vp', 'Высшая проба', published=False)
        slugs = [c['slug'] for c in home_data.olympiad_cards(today=TODAY)]
        self.assertEqual(slugs, ['vseros'])

    def test_benefits_skip_none_and_mark_winners_only(self):
        fen = UniversityProgram.objects.create(
            university_name='ВШЭ', university_short='ФЭН ВШЭ', program_name='Экономика', order=1)
        miem = UniversityProgram.objects.create(
            university_name='ВШЭ', university_short='МИЭФ ВШЭ', program_name='МИЭФ', order=2)
        msu = UniversityProgram.objects.create(
            university_name='МГУ', university_short='МГУ', program_name='Экономика', order=3)
        OlympiadBenefit.objects.create(
            olympiad=self.vseros, program=fen, admission_year=2026,
            benefit_type=OlympiadBenefit.BenefitType.BVI,
            who_gets=OlympiadBenefit.WhoGets.WINNERS)
        OlympiadBenefit.objects.create(
            olympiad=self.vseros, program=miem, admission_year=2026,
            benefit_type=OlympiadBenefit.BenefitType.NONE)
        OlympiadBenefit.objects.create(
            olympiad=self.vseros, program=msu, admission_year=2026,
            benefit_type=OlympiadBenefit.BenefitType.SCORE_100)
        card = home_data.olympiad_cards(today=TODAY)[0]
        self.assertEqual(card['gives_year'], 2026)  # год правил приёма виден на экране
        self.assertEqual(card['gives'], [
            {'who': 'ФЭН ВШЭ', 'what': 'без вступительных, победителям'},
            {'who': 'МГУ', 'what': '100 баллов за экзамен'},
        ])

    def test_trainer_numbers_come_from_the_latest_complete_variant(self):
        OlympiadVariant.objects.create(olympiad=self.vseros, year=2026, grade=11)
        OlympiadVariant.objects.create(olympiad=self.vseros, year=2025, grade=11,
                                       problem_count=18, max_score=100,
                                       duration_minutes=180)
        variant = home_data.olympiad_cards(today=TODAY)[0]['variant']
        self.assertEqual(variant, {'tasks': 18, 'score': 100, 'time': '3 ч', 'year': 2025})

    def test_timeline_holds_only_confirmed_tours_of_the_season(self):
        self._event(date_start=date(2027, 1, 26), date_end=date(2027, 1, 28),
                    date_status=OlympiadEvent.DateStatus.CONFIRMED)
        self._event(date_start=date(2027, 9, 1),
                    date_status=OlympiadEvent.DateStatus.CONFIRMED)
        self._event(approx_text='весной', date_status=OlympiadEvent.DateStatus.AWAITING)
        self.assertEqual(home_data.timeline(today=TODAY), [{
            'slug': 'vseros', 'start': '2027-01-26',
            'title': 'ВсОШ, региональный этап', 'when': '26–28 января',
        }])


class HomePageTests(TestCase):
    def test_numbers_and_words_agree(self):
        make_problem('Одна.')
        make_problem('Две.')
        html = self.client.get('/').content.decode()
        self.assertIn('<b>2</b><span>задачи в&nbsp;каталоге</span>', html)

    def test_empty_blocks_are_not_rendered(self):
        """Нет решений и олимпиад — нет их чисел и блока олимпиад."""
        make_problem('Без решения.')
        html = self.client.get('/').content.decode()
        self.assertNotIn('has_solution=1"><b>', html)
        self.assertNotIn('id="ol"', html)
        self.assertNotIn('id="home-ol"', html)

    def test_olympiad_block_carries_its_data_as_json(self):
        make_olympiad('vseros', 'ВсОШ')
        html = self.client.get('/').content.decode()
        self.assertIn('data-o="vseros">ВсОШ</button>', html)
        self.assertIn('<script id="home-ol" type="application/json">', html)

    def test_no_placeholders_reach_the_page(self):
        """Соцсеть без адреса и пустая роль на экран не выходят."""
        html = self.client.get('/').content.decode()
        for stub in ('@ссылка', 'роль, одна строка', 'href="#"', 'Здесь будет'):
            self.assertNotIn(stub, html)
        self.assertIn('href="https://t.me/weconomics_ru"', html)

    def test_instagram_card_carries_the_meta_footnote(self):
        """Instagram на странице — значит, рядом сноска про Meta (запрещена в России)."""
        html = self.client.get('/').content.decode()
        self.assertIn('href="https://www.instagram.com/weconomics.ai/"', html)
        self.assertIn('href="https://www.tiktok.com/t/ZPL7h6mAn"', html)
        self.assertIn('признана экстремистской организацией', html)

    def test_team_section_is_gone_but_socials_stay(self):
        """Раздел команды снят 19.12.2026 до хороших фото; соцсети остаются своим разделом."""
        html = self.client.get('/').content.decode()
        self.assertNotIn('Кто делает Weconomics', html)
        self.assertNotIn('id="team"', html)
        self.assertIn('id="socials"', html)
        self.assertIn('Мы в&nbsp;соцсетях', html)

    def test_social_without_url_is_hidden_with_its_footnote(self):
        only_tg = tuple(s for s in home_data.SOCIALS if s['key'] == 'tg')
        with mock.patch.object(home_data, 'SOCIALS', only_tg):
            html = self.client.get('/').content.decode()
        self.assertNotIn('Instagram', html)
        self.assertNotIn('экстремистской', html)

    def test_template_comments_never_reach_the_page(self):
        """Многострочный {# #} Django не считает комментарием и печатает на экран (поймано 19.12)."""
        html = self.client.get('/').content.decode()
        self.assertNotIn('{#', html)
        self.assertNotIn('#}', html)

    def test_assistant_off_leaves_only_task_search(self):
        """Помощник выключен (решение владельца 26.12.2026): вместо него «Умный поиск задач»,
        второго поиска ниже нет, помощник на главной не упомянут вовсе."""
        with self.settings(HOME_ASSISTANT_URL='', ASSISTANT_WINDOW_URL='/assistant/',
                           WECO_ASSISTANT='off'):
            html = self.client.get('/').content.decode()
        self.assertIn('id="hero-search" action="/catalog/" method="get" role="search">', html)
        self.assertIn('Умный поиск задач</label>', html)
        self.assertNotIn('Ищет только задачи', html)
        self.assertEqual(html.count('id="q"'), 1)
        self.assertNotIn('id="askf"', html)
        self.assertNotIn('data-endpoint', html)
        self.assertNotIn('/assistant/', html)
        self.assertNotIn('омощник', html)

    def test_news_block_shows_dated_items_with_sources(self):
        """Блок «Новости Weconomics»: у каждой новости дата и ссылка https на источник."""
        html = self.client.get('/').content.decode()
        self.assertIn('<h2 id="news-t">Новости Weconomics</h2>', html)
        for item in home_data.NEWS:
            self.assertTrue(item['url'].startswith('https://'), item['title'])
        for item in home_data.news():
            self.assertIn(item['url'], html)
            self.assertIn(item['when'], html)

    def test_stale_news_leaves_by_itself(self):
        """После `until` новость не показывается: регистрация закрылась, тур прошёл."""
        titles = [n['title'] for n in home_data.news(date(2027, 1, 19))]
        self.assertNotIn('Финал РАНХиГС по экономике 3 февраля', titles)
        self.assertIn('Отбор МОШ проверен', titles)

    def test_instagram_footnote_mark_sticks_to_the_name(self):
        """Звёздочка в одном элементе с названием: у родителя flex с промежутком."""
        html = self.client.get('/').content.decode()
        if 'Instagram' in html:
            self.assertIn('Instagram<sup>*</sup></span>', html)

    def test_assistant_window_with_endpoint_talks_to_it(self):
        """Адрес задан: окно отправляет вопрос помощнику (нужен CSRF), пометок «в разработке» нет."""
        with self.settings(HOME_ASSISTANT_URL='/api/assistant/'):
            html = self.client.get('/').content.decode()
        self.assertIn('data-endpoint="/api/assistant/"', html)
        self.assertIn('csrfmiddlewaretoken', html)
        self.assertNotIn('Помощник ещё учится', html)
        self.assertNotIn('в&nbsp;разработке', html)

    def test_new_fonts_and_styles_are_served_from_our_static(self):
        html = self.client.get('/').content.decode()
        self.assertIn('home/home.css', html)
        self.assertIn('home/home.js', html)
        self.assertNotIn('fonts.googleapis.com', html)

    def test_separate_assistant_window_link_only_when_configured(self):
        """Место под отдельное окно помощника (20.12.2026): адрес задан — ссылка есть, пусто — нет."""
        with self.settings(HOME_ASSISTANT_URL='/api/assistant/', ASSISTANT_WINDOW_URL=''):
            self.assertNotIn('class="ask-win"', self.client.get('/').content.decode())
        with self.settings(HOME_ASSISTANT_URL='/api/assistant/', ASSISTANT_WINDOW_URL='/assistant/'):
            self.assertIn('<a class="ask-win" href="/assistant/">', self.client.get('/').content.decode())

    def test_tag_count_sits_next_to_themes(self):
        """Число тегов карты стоит в статистике рядом с темами (20.12.2026)."""
        html = self.client.get('/').content.decode()
        self.assertIn('на&nbsp;карте тем</span>', html)
