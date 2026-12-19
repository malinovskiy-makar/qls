"""Демо-комплекты для локального просмотра нового раздела олимпиад (19.12.2026).

Запуск на ПУСТОЙ базе разработки (не на копии боя):
    python manage.py shell --settings=config.settings_olympiads_screens \
        -c "exec(open('claude/olymp_v2_20261219/tools/dev_seed.py').read())"

Справочник берётся из `import_olympiads_data --yes`; здесь только комплекты
ВсОШ, ВП и МОШ с несколькими задачами. Тексты задач придуманы для экрана,
это не настоящие варианты. На базе с настоящим пакетом скрипт не нужен.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model

from olympiads.models import (Olympiad, OlympiadStage, OlympiadVariant,
                              OlympiadVariantGrade, OlympiadVariantItem)
from problems.models import Problem, ProblemPart

MARK = 'dev-v2'
CRIT = ('\n\n## Критерии оценивания\n'
        'K1 Выражены цены покупателя и продавца через количество → 4 балла\n'
        'K2 Записана прибыль и найден оптимум → 6 баллов\n'
        'K3 Проверено условие максимума → 4 балла\n'
        'K4 Решён пункт б → 6 баллов\n')

if OlympiadVariant.objects.filter(kit_key__startswith=MARK).exists():
    print('уже засеяно')
else:
    n = {'i': 0}

    def prob(statement, solution='', answer='', ptype='', parts=()):
        n['i'] += 1
        p = Problem.objects.create(title='', statement=statement, solution=solution,
                                   answer=answer, problem_type=ptype)
        for order, (label, text, ans, pts) in enumerate(parts):
            ProblemPart.objects.create(problem=p, label=label, statement=text,
                                       answer=ans, points=pts, order=order)
        return p

    def single(statement, options, right):
        return prob(statement, answer=right, ptype='тест: один ответ',
                    parts=[(chr(1072 + i), o, '', None) for i, o in enumerate(options)])

    def multi(statement, options, right):
        return prob(statement, answer=right, ptype='тест: все верные',
                    parts=[(chr(1072 + i), o, '', None) for i, o in enumerate(options)])

    def numeric(statement, right):
        return prob(statement, answer=right, ptype='тест: числовой ответ')

    def long(statement, solution, parts=(), criteria=True):
        return prob(statement, solution + (CRIT if criteria else ''), parts=parts)

    def kit(olymp, stage, season, tour, grades, tasks, minutes=None):
        start = int(season.split('/')[0])
        v = OlympiadVariant.objects.create(
            olympiad=olymp, stage=stage, season=season, year=start + 1, tour=tour,
            grade_raw='-'.join(map(str, grades)), duration_minutes=minutes,
            kit_key='%s-%s-%s-%s-%s-%s' % (MARK, olymp.slug, stage.code, season, tour,
                                           '-'.join(map(str, grades))))
        for g in grades:
            OlympiadVariantGrade.objects.create(variant=v, grade=g)
        for i, (p, score, crit) in enumerate(tasks, start=1):
            OlympiadVariantItem.objects.create(
                variant=v, problem=p, number=str(i), order=i, ref_key='%s:%d' % (v.kit_key, i),
                max_score=Decimal(score), has_solution=bool(p.solution), has_criteria=crit)
        return v

    def reg_tasks(seed):
        return [
            (single('Нобелевскую премию по экономике 2025 года получили за объяснение роста, '
                    'который движут инновации. Кто из учёных среди лауреатов?',
                    ['Аджемоглу', 'Голдин', 'Бернанке', 'Мокир'], 'г'), 2, False),
            (single('Спрос задан $Q_d = 20 - P$. При какой цене выручка максимальна?',
                    ['5', '8', '10', '20'], 'в'), 2, False),
            (multi('Какие из перечисленных благ являются общественными? Отметьте все верные.',
                   ['Маяк', 'Платная парковка', 'Национальная оборона', 'Кинотеатр'], 'а,в'), 3, False),
            (numeric('Общество из двух групп: 80 % населения бедные, остальные богатые, внутри '
                     'групп доходы равны. Коэффициент Джини равен 0,3. Во сколько раз доход '
                     'богатого больше дохода бедного?', '4'), 3, False),
            (numeric('Монополист продаёт 200 единиц товара. Эластичность спроса по цене в точке '
                     'оптимума равна $-3$, наклон кривой спроса по модулю равен 2. Найдите цену.',
                     '1200'), 3, False),
            (long('Служба такси — монополист. Спрос на поездки $Q_d = 400 - P_d$, предложение '
                  'водителей $Q_s = P_s - 100$. Служба назначает цену для пассажиров $P_d$ и '
                  'выплату водителю $P_s$.',
                  'Служба выбирает $Q_d = Q_s = Q$. Тогда $P_d = 400 - Q$, $P_s = Q + 100$, '
                  'прибыль $\\pi = (300 - 2Q)Q$, максимум при $Q = 75$.',
                  parts=[('а', 'Найдите цены и число поездок, при которых прибыль службы максимальна.', '', Decimal(14)),
                         ('б', 'Как изменится ответ, если город введёт минимальную выплату водителю 200?', '', Decimal(6))]),
             20, True),
            (long('Рынок труда описан спросом $L_d = 100 - w$ и предложением $L_s = w$. '
                  'Государство вводит налог $t = 10$ с каждого нанятого работника, уплачиваемый '
                  'фирмой. Найдите равновесие, налоговые сборы и потери благосостояния.',
                  'До налога $w = 50$, $L = 50$. После налога $w = 45$, $L = 45$, сборы 450, '
                  'потери 25.'), 20, True),
            (long('Страна производит пшеницу и ткани. Кривая производственных возможностей '
                  '$x^2 + y^2 = 100$. Мировые цены $p_x = 3$, $p_y = 4$. Найдите оптимальное '
                  'производство и потребление при открытии торговли.',
                  'Касание: $x/y = 3/4$, $x = 6$, $y = 8$.', criteria=False), 20, False),
        ]

    def final_tasks():
        return [
            (long('Фирма с функцией издержек $TC = Q^2$ работает на рынке совершенной конкуренции '
                  'с ценой $P = 40$. Найдите выпуск и прибыль. Как изменится ответ при '
                  'потоварном налоге 10?', 'Q = 20, прибыль 400; после налога Q = 15.'), 12, True),
            (long('Докажите, что при линейном спросе выручка максимальна в точке единичной '
                  'эластичности.', 'TR\' = 0 ⇔ |e| = 1.'), 12, True),
            (long('В экономике два потребителя с функциями полезности $U = xy$. Найдите '
                  'контрактную кривую.', 'Диагональ ящика Эджуорта.'), 12, True),
            (long('Центральный банк повышает ключевую ставку. Опишите влияние на курс и '
                  'чистый экспорт в модели IS-LM-BP.', 'Курс растёт, NX падает.'), 12, True),
        ]

    vseros = Olympiad.objects.get(slug='vseros')
    reg = OlympiadStage.objects.get(olympiad=vseros, code='reg')
    fin = OlympiadStage.objects.get(olympiad=vseros, code='final')
    for season in ('2025/26', '2024/25', '2023/24'):
        for g in (9, 10, 11):
            kit(vseros, reg, season, '', (g,), reg_tasks(g), minutes=180)
        for g in (9, 10, 11):
            for tour in ('1', '2'):
                kit(vseros, fin, season, tour, (g,), final_tasks(), minutes=210)

    vp = Olympiad.objects.get(slug='vp')
    vq = OlympiadStage.objects.get(olympiad=vp, code='qual')
    vf = OlympiadStage.objects.get(olympiad=vp, code='final')
    for season in ('2025/26', '2024/25'):
        for grades in ((9,), (10,), (11,)):
            kit(vp, vq, season, '1', grades, reg_tasks(0)[:5], minutes=90)
            kit(vp, vf, season, '', grades, final_tasks(), minutes=240)

    mosh = Olympiad.objects.get(slug='mosh')
    mq = OlympiadStage.objects.get(olympiad=mosh, code='qual')
    mf = OlympiadStage.objects.get(olympiad=mosh, code='final')
    for season in ('2025/26', '2024/25'):
        kit(mosh, mq, season, '', (9, 10, 11), reg_tasks(0)[:5], minutes=120)
        for grades in ((9,), (10, 11)):
            kit(mosh, mf, season, '', grades, final_tasks(), minutes=240)

    User = get_user_model()
    if not User.objects.filter(username='olymp_dev').exists():
        u = User.objects.create_user('olymp_dev', password='olymp_dev_12345')
        try:
            from legal import consent
            from problems.models_legal import ConsentRecord
            consent.grant(u, ConsentRecord.Kind.PD, ConsentRecord.Source.REGISTER)
            consent.grant(u, ConsentRecord.Kind.AI, ConsentRecord.Source.CHAT)
        except Exception as exc:  # noqa: BLE001
            print('согласия не записаны:', exc)
        # Онбординг пройден — иначе шлюз /welcome/ перехватит все страницы.
        from django.utils import timezone
        from problems.models import UserProfile
        UserProfile.objects.update_or_create(user=u, defaults={'onboarded_at': timezone.now()})
    print('засеяно: комплектов', OlympiadVariant.objects.filter(kit_key__startswith=MARK).count())

# Профили по другим предметам (на базе с пакетом их заводит kits_import).
# Нужны, чтобы главная показала их карточки в своих уровнях, как на холсте.
for slug, full, short, gmin in (
        ('vp-fingram', 'Высшая проба по финансовой грамотности', 'ВП: финграмотность', 9),
        ('vp-ob', 'Высшая проба по основам бизнеса', 'ВП: основы бизнеса', 9),
        ('mosh-fingram', 'Московская олимпиада школьников по финансовой грамотности',
         'МОШ: финграмотность', 9)):
    Olympiad.objects.get_or_create(slug=slug, defaults=dict(
        name_full=full, name_short=short, kind=Olympiad.Kind.PERECHEN,
        grade_min=gmin, grade_max=11, display_group='related',
        is_published=True, is_placeholder=False))
