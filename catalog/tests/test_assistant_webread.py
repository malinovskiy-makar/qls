"""Чтение страниц новым помощником: что можно открыть и как это защищено (22.12.2026). Сети нет."""
from django.test import SimpleTestCase

from catalog.assistant import web

PUBLIC = [(2, 1, 6, '', ('93.184.216.34', 443))]
PRIVATE = [(2, 1, 6, '', ('10.0.0.5', 443))]


def dns(table):
    return lambda host, port, **kw: table.get(host, PUBLIC)


class Net:
    """Подменная сеть: адрес → (код, заголовки, тело). Запоминает, куда реально соединялись."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, host, ip, target, deadline):
        self.calls.append((host, ip, target))
        code, headers, body = self.pages['https://%s%s' % (host, target)]
        return code, {k.lower(): v for k, v in headers.items()}, body


HTML = {'Content-Type': 'text/html; charset=utf-8'}


class ReadPageTests(SimpleTestCase):
    def refuse(self, url, reason, net=None, table=None, allowed=()):
        with self.assertRaises(web.Refused) as got:
            web.read_url(url, allowed=set(allowed) | {url}, resolver=dns(table or {}), connect=net or Net({}))
        self.assertEqual(str(got.exception), reason)

    def test_page_from_results_opens_and_is_cleaned_to_text(self):
        url = 'https://news.example/rate'
        net = Net({url: (200, HTML, '<title>Ставка</title><nav>меню</nav><script>alert(1)</script><p>Ключевая ставка 15,0 %</p>'
                                    '<p>с 19.12.2026</p>'.encode())})
        page = web.read_url(url, allowed={url}, resolver=dns({}), connect=net)
        self.assertEqual(page['title'], 'Ставка')
        self.assertIn('Ключевая ставка 15,0 %\nс 19.12.2026', page['text'])
        self.assertNotIn('alert', page['text'])
        # Соединяемся с тем самым адресом, который проверили: подмена DNS между ними не поможет.
        self.assertEqual(net.calls, [('news.example', '93.184.216.34', '/rate')])

    def test_cp1251_page(self):
        url = 'https://old.example/'
        net = Net({url: (200, {'Content-Type': 'text/html'}, '<meta charset="windows-1251"><p>Олимпиада</p>'.encode('cp1251'))})
        self.assertIn('Олимпиада', web.read_url(url, allowed={url}, resolver=dns({}), connect=net)['text'])

    def test_address_nobody_gave_is_refused(self):
        with self.assertRaises(web.Refused) as got:
            web.read_url('https://evil.example/', allowed=set(), resolver=dns({}), connect=Net({}))
        self.assertEqual(str(got.exception), 'host')

    def test_official_host_needs_no_result(self):
        url = 'https://olymp.hse.ru/mmo/'
        net = Net({url: (200, HTML, '<p>даты</p>'.encode())})
        self.assertIn('даты', web.read_url(url, allowed=set(), resolver=dns({}), connect=net)['text'])

    def test_bad_schemes_and_ports(self):
        for url in ('http://a.example/', 'file:///etc/passwd', 'https://u:p@a.example/', 'https://a.example:8080/'):
            with self.subTest(url):
                self.refuse(url, 'scheme')

    def test_private_address_is_refused_at_every_hop(self):
        self.refuse('https://in.example/', 'private', table={'in.example': PRIVATE})
        url = 'https://a.example/'
        net = Net({url: (302, {'Location': 'https://in.example/x'}, b'')})
        self.refuse(url, 'private', net=net, table={'in.example': PRIVATE})
        self.assertEqual(len(net.calls), 1)

    def test_redirect_to_http_and_loops_are_refused(self):
        url = 'https://a.example/'
        self.refuse(url, 'scheme', net=Net({url: (301, {'Location': 'http://a.example/'}, b'')}))
        self.refuse(url, 'redirect', net=Net({url: (301, {'Location': '/'}, b'')}))

    def test_type_size_and_status(self):
        url = 'https://a.example/'
        self.refuse(url, 'type', net=Net({url: (200, {'Content-Type': 'image/png'}, b'x')}))
        self.refuse(url, 'size', net=Net({url: (200, HTML, b'x' * (web.PAGE_MAX_BYTES + 1))}))
        self.refuse(url, 'http_404', net=Net({url: (404, HTML, b'')}))

    def test_pdf_becomes_text(self):
        import fitz
        doc = fitz.open()
        doc.new_page().insert_text((72, 72), 'Final round 17.03.2027')
        url = 'https://a.example/r.pdf'
        net = Net({url: (200, {'Content-Type': 'application/pdf'}, doc.tobytes())})
        self.assertIn('Final round 17.03.2027', web.read_url(url, allowed={url}, resolver=dns({}), connect=net)['text'])


class ExcerptTests(SimpleTestCase):
    def test_keeps_the_asked_place_of_a_long_page(self):
        text = '\n'.join(['Абзац %d о разном.' % i for i in range(2000)] + ['Апелляция подаётся в течение суток.'])
        got = web.excerpt(text, 'порядок апелляции', 3000)
        self.assertIn('Апелляция подаётся в течение суток.', got)
        self.assertLess(len(got), 3300)

    def test_short_page_goes_whole(self):
        self.assertEqual(web.excerpt('коротко', 'что угодно', 3000), 'коротко')


class PrivateQueryTests(SimpleTestCase):
    def test_personal_data_does_not_go_to_search(self):
        said = 'Меня зовут Иван Петров, школа 57, найди мои результаты в интернете'
        for query in ('Иван Петров результаты олимпиады', 'Петров Иван школа 57', 'результаты школа № 57'):
            with self.subTest(query):
                self.assertTrue(web.personal(query, said=said, own=[]))
        self.assertFalse(web.personal('результаты олимпиады по экономике 2026', said=said, own=[]))

    def test_account_data_does_not_go_to_search(self):
        self.assertTrue(web.personal('Сидорова ВсОШ регион', said='', own=['Анна', 'Сидорова', '']))
        self.assertFalse(web.personal('школьный этап ВсОШ', said='', own=['Анна', 'Сидорова']))
