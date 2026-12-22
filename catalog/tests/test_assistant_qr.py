"""QR-код читается обратно: формат, маска, блоки, коррекция, текст. Чтение написано отдельно от записи."""
from django.test import SimpleTestCase

from catalog.assistant import qr

#: Биты формата уровня M по маскам из таблицы стандарта (ISO/IEC 18004, приложение C).
FORMAT_M = ['101010000010010', '101000100100101', '101111001111100', '101101101001011',
            '100010111111001', '100000011001110', '100111110010111', '100101010100000']


def read(grid):
    size = len(grid)
    version = (size - 17) // 4
    bit = lambda r, c: '1' if grid[r][c] else '0'  # noqa: E731
    info = ''.join(bit(8, c) for c in (0, 1, 2, 3, 4, 5, 7, 8)) + ''.join(bit(r, 8) for r in (7, 5, 4, 3, 2, 1, 0))
    again = ''.join(bit(size - 1 - i, 8) for i in range(7)) + ''.join(bit(8, size - 8 + i) for i in range(8))
    assert info == again, 'копии формата разные'
    mask = qr._MASKS[FORMAT_M.index(info)]

    def service(r, c):
        corner = (r < 9 and c < 9) or (r < 9 and c >= size - 8) or (r >= size - 8 and c < 9)
        mid = version > 1 and abs(r - (size - 7)) <= 2 and abs(c - (size - 7)) <= 2
        return corner or mid or r == 6 or c == 6
    bits, col, up = '', size - 1, True
    while col > 0:
        if col == 6:
            col -= 1
        for step in range(size):
            r = size - 1 - step if up else step
            for c in (col, col - 1):
                if not service(r, c):
                    bits += '1' if grid[r][c] != mask(r, c) else '0'
        col, up = col - 2, not up
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits) // 8 * 8, 8)]
    n, blocks, count = qr._LEVEL_M[version]
    assert len(words) == blocks * (count + n), 'слов %d' % len(words)
    data = []
    for b in range(blocks):
        block = [words[i * blocks + b] for i in range(count + n)]
        for power in range(n):          # все синдромы нулевые: коррекция посчитана верно
            total = 0
            for w in block:
                total = qr._mul(total, qr._EXP[power]) ^ w
            assert total == 0, 'синдром %d' % power
        data += block[:count]
    stream = ''.join(format(w, '08b') for w in data)
    assert stream[:4] == '0100'
    size = int(stream[4:12], 2)
    return bytes(int(stream[12 + 8 * i:20 + 8 * i], 2) for i in range(size)).decode()


class QrTests(SimpleTestCase):
    def test_every_version_reads_back(self):
        for length in (5, 14, 15, 26, 42, 43, 62, 70, 84, 106):
            text = ('https://weconomics.ai/assistant/photo/' + 'aZ3_-' * 20)[:length]
            with self.subTest(length=length):
                self.assertEqual(read(qr.matrix(text)), text)

    def test_too_long(self):
        with self.assertRaises(ValueError):
            qr.matrix('a' * 107)

    def test_known_check_words(self):
        # Пример стандарта: «01234567», версия 1-M.
        data = [0x10, 0x20, 0x0C, 0x56, 0x61, 0x80] + [0xEC, 0x11] * 5
        self.assertEqual(qr._check_words(data, 10), [0xA5, 0x24, 0xD4, 0xC1, 0xED, 0x36, 0xC7, 0x87, 0x2C, 0x55])
