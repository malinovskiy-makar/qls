"""Отпечаток данных S4 и позиций комплектов (добивка 31.10): одна строка-хеш.

    ./venv313/bin/python claude/finish_olymp_20261031/tools/digest.py [база]

Задачи с id ≥ 53709 (условие, ответ, тип, решение), их пункты (метка, текст,
баллы, ответ, решение) и все позиции комплектов (качество, причины,
исключение, эталон). Один хеш до и после круга цепочки — изменилось ли что-то.
База открывается только на чтение.
"""
import hashlib
import sqlite3
import sys

db = sys.argv[1] if len(sys.argv) > 1 else 'db_screens.sqlite3'
con = sqlite3.connect('file:{}?mode=ro'.format(db), uri=True)
h = hashlib.sha256()
for q in ('SELECT id, statement, answer, problem_type, solution FROM problems_problem WHERE id >= 53709 ORDER BY id',
          'SELECT id, problem_id, label, statement, points, answer, solution, "order" FROM problems_problempart WHERE problem_id >= 53709 ORDER BY id',
          'SELECT id, quality, quality_reasons, excluded, has_answer FROM olympiads_olympiadvariantitem ORDER BY id'):
    for row in con.execute(q):
        h.update(repr(row).encode())
print(h.hexdigest())
