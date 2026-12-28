"""
Модели платформы для репетиторов (сессия «Основание платформы»).

Почему отдельный файл, а не `models.py`: основной `models.py` уже 1200 строк
и его правят параллельные ветки. Модуль лежит ВНУТРИ приложения `problems`,
поэтому Django сам определяет app_label='problems' — миграции и таблицы идут
в то же приложение, что и остальные модели. Единственная связь с `models.py` —
одна строка импорта в самом его конце.

Все новые модели этой сессии живут здесь.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from problems import problem_types


# ===========================================================================
# Фаза 1. Профиль пользователя и роли
# ===========================================================================

# Как роль профиля ложится на старое поле `User.role`.
#
# В проекте УЖЕ есть `User.role` (teacher/student/editor/viewer/public), на
# нём держатся декораторы `teacher_required` / `student_required` и
# `limit_choices_to` у StudentGroup. Заводить вторую независимую систему ролей
# нельзя — они разъедутся. Поэтому профиль — источник правды для новой
# платформы, а `User.role` синхронизируется с ним автоматически.
#
# Родитель получает 'viewer': прав ученика у него быть не должно
# (кабинет родителя — отдельная задача, пока это просто «наблюдатель»).
PROFILE_ROLE_TO_USER_ROLE = {
    'tutor': 'teacher',
    'student': 'student',
    'parent': 'viewer',
}

# Обратное соответствие — когда профиль создаётся уже существующему
# пользователю. Всё, что не преподаватель, считаем учеником.
USER_ROLE_TO_PROFILE_ROLE = {
    'teacher': 'tutor',
    'student': 'student',
    'viewer': 'parent',
}


class UserProfile(models.Model):
    """Профиль пользователя: роль на платформе и учебные данные.

    Имя и фамилия НЕ дублируются — они уже есть в `User` (AbstractUser),
    вторая копия неминуемо разъехалась бы с первой.

    Пароль здесь не хранится и не отображается НИКОГДА: аутентификация —
    только штатным механизмом Django (хэш в `User.password`).
    """

    class Role(models.TextChoices):
        TUTOR = 'tutor', 'Репетитор'
        STUDENT = 'student', 'Ученик'
        PARENT = 'parent', 'Родитель'

    class Level(models.TextChoices):
        """Уровень подготовки — одна ось «дальше всего дошёл» (18.09.2026).

        Было две оси вперемешку: «сколько знаю» (Новичок, Базовый) и «куда
        доходил» (Региональный, Всеросник) — ответы несравнимы. Коды в базе
        прежние, меняются только подписи и описания.

        22.09.2026: подписи стали короткими словами («Новичок», «Профи»), а
        длинное объяснение ушло в `LEVEL_HINTS` — в списке оно стоит второй
        строкой под названием. КОДЫ ПРЕЖНИЕ, данные не переписываются.
        """
        NOVICE = 'novice', 'Новичок'
        BASIC = 'basic', 'Начинающий'
        REGION = 'region', 'Продолжающий'
        FINAL = 'final', 'Профи'

    # Описание уровня — рядом с самим уровнем, чтобы не разъехалось.
    LEVEL_HINTS = {
        'novice': 'Олимпиадной экономикой пока совсем не занимался',
        'basic': 'Уже дошёл до школьного или муниципального этапа ВсОШ',
        'region': 'Писал региональный этап ВсОШ или выходил на заключительный '
                  'этап перечневой',
        'final': 'Участник финала ВсОШ или призёр перечневой',
    }

    class Grade(models.TextChoices):
        """Класс — списком, а не числом (18.09.2026): нужны «7 и младше» и
        «уже не школьник», которых в числе 5…11 не было."""
        LE7 = 'le7', '7 класс и младше'
        G8 = '8', '8 класс'
        G9 = '9', '9 класс'
        G10 = '10', '10 класс'
        G11 = '11', '11 класс'
        NONE = 'none', 'Уже не школьник'

    class HoursWeek(models.TextChoices):
        LT1 = 'lt1', 'Меньше 1'
        H1_3 = '1_3', '1–3'
        H3_6 = '3_6', '3–6'
        GT6 = 'gt6', 'Больше 6'

    class SourceChannel(models.TextChoices):
        """«Откуда узнали» — ОДИН список на сайт (решение 29.10.2026).

        Те же 8 кодов, тот же порядок и те же подписи, что у анкеты стены ВП
        (`vp.models.VPWall.SOURCE_CHOICES`). Прежние пять кодов вошли в восьмёрку
        как есть, переводить данные не пришлось; поменялись подписи.
        ⚠️ «Instagram*» без сноски про Meta не показывать нигде.
        """
        TELEGRAM = 'telegram', 'Telegram-канал'
        TIKTOK = 'tiktok', 'TikTok'
        INSTAGRAM = 'instagram', 'Instagram*'
        VK = 'vk', 'ВКонтакте'
        FRIEND = 'friend', 'Друг или одноклассник'
        TEACHER = 'teacher', 'Учитель'
        SEARCH = 'search', 'Поиск'
        OTHER = 'other', 'Другое'

    # Цели — ответ онбординга «К чему готовитесь?» (раунд 2, решение 29.10.2026):
    # можно несколько, «Пока не решил» — только одна. Список кодов, как
    # `olympiad_history`. Заменили одно поле «Главная олимпиада» (миграция 0085
    # перевела старые ответы: hse/mosh/listed → listed, ieo → international).
    GOALS = (
        ('vsosh', 'ВсОШ'),
        ('listed', 'Перечневые олимпиады'),
        ('international', 'Международные олимпиады'),
        ('knowledge', 'Разобраться в экономике'),
        ('undecided', 'Пока не решил'),
    )
    #: Вторая строка плитки цели (макет `Goals.png`).
    GOAL_NOTES = {
        'listed': 'Высшая проба, МОШ, РАНХиГС и другие',
        'international': 'IEO и другие',
    }
    #: Короткие подписи — в карточке «Ваш профиль» и в чипах плана.
    GOAL_SHORT = {
        'vsosh': 'ВсОШ', 'listed': 'Перечневые', 'international': 'Международные',
        'knowledge': 'Разобраться в экономике', 'undecided': 'Пока не решил',
    }
    # Ветка преподавателя в онбординге: где и кого учит. Списки кодов, как
    # `olympiad_history`.
    TEACH_PLACES = (
        ('school', 'В школе'),
        ('circle', 'Кружок или онлайн-школа'),
        ('private', 'Частные занятия'),
    )
    TEACH_GRADES = tuple((str(n), str(n)) for n in range(5, 12))

    # Множественный выбор хранится списком кодов (JSONField). Допустимые
    # коды — здесь, и форма, и выгрузка читают отсюда.
    PREP_MODES = (
        ('self', 'Сам'),
        ('tutor', 'С репетитором'),
        ('club', 'В кружке или школе'),
        ('course', 'На курсах'),
    )
    # ⚠️ КОДЫ ПРЕЖНИЕ (22.09.2026): «Перечневые» стали «Другими перечневыми»
    # тем же кодом `listed`, данные не переписываются. Короткие подписи нужны
    # плашкам закрытого списка, выгрузке и кабинету учителя.
    OLYMPIAD_HISTORY = (
        ('vsosh_school', 'ВсОШ, школьный'),
        ('vsosh_municipal', 'ВсОШ, муниципальный'),
        ('vsosh_region', 'ВсОШ, региональный'),
        ('vsosh_final', 'ВсОШ, заключительный'),
        ('mosh', 'МОШ'),
        ('hse', 'Высшая проба'),
        ('ranepa', 'РАНХиГС'),
        ('mission', 'Миссия выполнима'),
        ('spbu', 'СПбГУ'),
        ('listed', 'Другие перечневые'),
        ('none', 'Пока ни одной'),
    )
    # Раскрытый список: группы и полные подписи (ТЗ владельца 22.09.2026).
    # ⚠️ В «Миссии» тире КОРОТКОЕ (U+2013): длинное на сайте запрещено.
    OLYMPIAD_GROUPS = (
        ('Всероссийская олимпиада (ВсОШ)', (
            ('vsosh_school', 'Школьный этап'),
            ('vsosh_municipal', 'Муниципальный этап'),
            ('vsosh_region', 'Региональный этап'),
            ('vsosh_final', 'Заключительный этап'),
        )),
        ('Перечневые олимпиады', (
            ('mosh', 'МОШ'),
            ('hse', 'Высшая проба'),
            ('ranepa', 'Олимпиада РАНХиГС'),
            ('mission', 'Миссия выполнима. Твоё призвание – финансист!'),
            ('spbu', 'Олимпиада СПбГУ'),
            ('listed', 'Другие перечневые'),
        )),
    )
    OLYMPIAD_NONE = ('none', 'Пока ни одной')

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='profile', verbose_name='Пользователь',
    )
    # Одна роль на аккаунт. Совмещения (репетитор, который ещё и ученик)
    # не поддерживаем: это отдельный аккаунт.
    role = models.CharField('Роль', max_length=16,
                            choices=Role.choices, default=Role.STUDENT)

    grade = models.CharField('Класс', max_length=8, blank=True, default='',
                             choices=Grade.choices)
    school = models.CharField('Школа', max_length=200, blank=True)
    # ⚠️ ГОРОД И ЦЕЛЬ — ПЕРСОНАЛЬНЫЕ ДАННЫЕ НЕСОВЕРШЕННОЛЕТНЕГО (сессия 7,
    # фаза 10.2). Оба НЕОБЯЗАТЕЛЬНЫ, наружу не отдаются и в родительский
    # кабинет не добавляются. Заполняет их сам ученик в своём профиле;
    # репетитор только смотрит.
    city = models.CharField('Город', max_length=120, blank=True,
                            help_text='Необязательно.')
    goal = models.CharField(
        'Цель на год', max_length=200, blank=True,
        help_text='Например: «призёр регионального этапа». Необязательно.')
    # ⚠️ ТЕЛЕФОНА НЕТ: с 22.09.2026 его не собирали, а 09.10.2026 колонка с уже
    # собранными номерами удалена миграцией problems/0081 (правовой контур, часть Б;
    # Политика обработки ПДн его больше не называет). Возвращать поле нельзя.

    level = models.CharField(
        'Уровень подготовки', max_length=16, blank=True,
        choices=Level.choices,
        help_text='Необязательно. Нужен, чтобы подбирать задачи по силам.')

    # ⚠️ Самоотчёт для аналитики беты (18.09.2026). Всё необязательно, видно
    # только в своём профиле и в staff-выгрузке `profiles_export`; в модель
    # ИИ НЕ УХОДИТ НИКОГДА (P0, CLAUDE.md).
    prep_mode = models.JSONField('Как готовлюсь', default=list, blank=True)
    hours_week = models.CharField('Часов в неделю', max_length=8, blank=True,
                                  default='', choices=HoursWeek.choices)
    source_channel = models.CharField('Откуда узнали', max_length=16,
                                      blank=True, default='',
                                      choices=SourceChannel.choices)
    olympiad_history = models.JSONField('Какие олимпиады писал',
                                        default=list, blank=True)
    # Ник без «@»; нормализует форма (`clean_telegram`). P0: в модель ИИ не
    # уходит, как все поля профиля — сторож `problems/tests/profile_markers.py`.
    telegram = models.CharField('Telegram', max_length=32, blank=True, default='')

    # ── Онбординг (решения 29.10.2026, problems/views_onboarding.py) ────────
    # В базе всё необязательно; обязательность — в шагах онбординга.
    # Пустой `onboarded_at` — шлюз (problems/middleware_onboarding.py) ведёт
    # человека на /welcome/, пока анкета не пройдена.
    onboarded_at = models.DateTimeField('Онбординг пройден', null=True, blank=True)
    # ⚠️ `db_default` у четырёх полей ниже (миграция 0088) — чтобы откат КОДА без отката базы был
    # безопасен: старый код вставляет профиль, не зная этих колонок, а колонка NOT NULL без
    # DEFAULT в базе роняла бы каждую новую регистрацию. Значения те же, что у `default`.
    goals = models.JSONField('К чему готовится', default=list, db_default=[], blank=True)
    # «Откуда узнали → Другое»: своими словами, по желанию. P0: в модель ИИ не
    # уходит, как все поля профиля — сторож `problems/tests/profile_markers.py`.
    source_other = models.CharField('Откуда узнали: другое', max_length=120,
                                    blank=True, default='', db_default='')
    teach_places = models.JSONField('Где учит', default=list, db_default=[], blank=True)
    teach_grades = models.JSONField('Классы учеников', default=list, db_default=[], blank=True)
    # Заполняется только из VK ID / Яндекс ID и только при SOCIAL_STORE_BIRTHDATE=1 —
    # после ред. 3 документов. Решение 29.10. P0: в модель ИИ не уходит, как все
    # поля профиля — сторож `problems/tests/profile_markers.py`.
    birth_date = models.DateField('Дата рождения', null=True, blank=True)

    # ⚠️ ПЕРВОЕ ПОЛЕ С ФАЙЛОМ В ПРОЕКТЕ. Что кладётся — решает НЕ загрузчик:
    # форма пересжимает картинку Pillow в JPEG 256×256 и сама задаёт имя
    # `avatars/<id>.jpg`. Имя из запроса не участвует нигде — иначе это был
    # бы обход каталога. Отдаётся файл только своей же вьюхой (`avatar`),
    # напрямую из `/media/` nginx его не покажет: см. docs/SECURITY.md.
    avatar = models.ImageField('Аватар', upload_to='avatars/', blank=True)

    created_at = models.DateTimeField('Создан', auto_now_add=True)
    updated_at = models.DateTimeField('Изменён', auto_now=True)

    class Meta:
        verbose_name = 'Профиль пользователя'
        verbose_name_plural = 'Профили пользователей'

    def __str__(self):
        return f'{self.user} — {self.get_role_display()}'

    @property
    def is_tutor(self):
        return self.role == self.Role.TUTOR

    @property
    def is_student(self):
        return self.role == self.Role.STUDENT

    @property
    def is_parent(self):
        return self.role == self.Role.PARENT

    @property
    def display_name(self):
        """Как звать пользователя на экране."""
        full = f'{self.user.first_name} {self.user.last_name}'.strip()
        return full or self.user.username

    # --- Связь родитель ↔ ребёнок (Фаза 1) --------------------------------
    # Методы на профиле, а на модели связи — только данные: экраны спрашивают
    # «чьи дети» у профиля, а не собирают запрос сами.

    def children(self):
        """Дети этого родителя. У кого угодно другого — пусто."""
        from .models import User
        return User.objects.filter(parent_links__parent=self.user).distinct()

    def parents(self):
        """Родители этого ученика (их может быть несколько)."""
        from .models import User
        return User.objects.filter(children_links__student=self.user).distinct()

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.sync_user_role()

    def sync_user_role(self):
        """Подтягивает старое поле `User.role` под роль профиля.

        Пишем через `queryset.update()`, а НЕ через `user.save()`: иначе
        сработает post_save на User и мы уйдём в рекурсию профиль → юзер →
        профиль. Суперпользователя не трогаем — у него роль служебная.
        """
        target = PROFILE_ROLE_TO_USER_ROLE.get(self.role)
        if not target:
            return
        user_model = type(self.user)
        if self.user.is_superuser:
            return
        if self.user.role != target:
            user_model.objects.filter(pk=self.user_id).update(role=target)
            self.user.role = target


# ===========================================================================
# Фаза 2. Комментарии к задачам в домашке
# ===========================================================================

class ProblemCommentQuerySet(models.QuerySet):
    """Правила доступа к комментариям живут ЗДЕСЬ, а не в шаблоне.

    Причина простая: шаблон легко забыть. Если правило доступа записано
    один раз в queryset, то любой экран, любой JSON-эндпоинт и любой экспорт
    получают его автоматически.
    """

    def alive(self):
        """Без удалённых (удаление у нас мягкое)."""
        return self.filter(is_deleted=False)

    def visible_for(self, user):
        """Что этот пользователь имеет право видеть.

        Одним запросом на обе роли:
        * репетитор (автор домашки или преподаватель её группы) видит ВСЁ,
          КРОМЕ чужих заметок для себя;
        * все видят комментарии с видимостью «группа»;
        * автор видит свои — в том числе свои заметки;
        * адресат личного замечания видит обращённое к нему.

        Ученик Б не увидит личное замечание ученику А ни при каких условиях:
        он не автор, не адресат и не репетитор.

        ⚠️ ЗАМЕТКА ДЛЯ СЕБЯ НЕ ВИДНА НИКОМУ, КРОМЕ АВТОРА, — даже
        репетитору этой домашки. Иначе «заметка для себя» была бы обещанием,
        которого система не держит: у группы бывает и второй преподаватель.
        """
        if not user or not user.is_authenticated:
            return self.none()
        shared = (
            models.Q(assignment__author=user)
            | models.Q(assignment__group__teacher=user)
            | models.Q(visibility=ProblemComment.Visibility.GROUP)
            | models.Q(recipient=user)
        )
        return self.alive().filter(
            models.Q(author=user)
            | (~models.Q(visibility=ProblemComment.Visibility.SELF) & shared)
        ).distinct()


class ProblemComment(models.Model):
    """Комментарий к КОНКРЕТНОЙ ЗАДАЧЕ В КОНКРЕТНОЙ ДОМАШКЕ.

    Это не мессенджер: у разговора всегда есть предмет — вот эта задача вот
    в этой домашке. Поэтому привязка идёт к ПОЗИЦИИ задачи в домашке
    (`AssignmentItem`), а не к задаче каталога: одна и та же задача может
    стоять в трёх разных домашках, и обсуждения у них разные.

    `assignment` хранится отдельно (хотя выводится из позиции) — по нему
    строятся выборки «все комментарии домашки» без лишнего JOIN, и по нему же
    работает правило доступа.
    """

    class Visibility(models.TextChoices):
        """Кому видно.

        ⚠️ НАЗВАНИЯ ФОРМУЛИРУЮТСЯ ОТ ЛИЦА ТОГО, КТО ПИШЕТ, и потому зависят
        от роли — см. `visibility_choices_for` и `visibility_note`. Здесь
        стоят нейтральные, «модельные» подписи: их видит админка, где важно
        не «кому я пишу», а «кто это увидит».

        Прежний набор был из двух значений, и второе — «Только репетитор и
        автор» — написано ОТ ЛИЦА УЧЕНИКА. Когда комментарий пишет
        репетитор, «автор» это он сам, и получалось «только я и я»: ученик
        такой комментарий не видел, хотя по названию должен был.
        """

        GROUP = 'group', 'Видят все в группе'
        PRIVATE = 'private', 'Узкий круг: автор, репетитор, адресат'
        SELF = 'self', 'Заметка автора для себя'

    assignment = models.ForeignKey(
        'problems.Assignment', on_delete=models.CASCADE,
        related_name='problem_comments', verbose_name='Домашка')
    problem_item = models.ForeignKey(
        'problems.AssignmentItem', on_delete=models.CASCADE,
        related_name='comments', verbose_name='Задача в домашке')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='problem_comments', verbose_name='Автор')

    # Кому адресован приватный ответ. Нужен ровно для одного случая: репетитор
    # отвечает ученику приватно. Без этого поля ответ репетитора формально
    # «принадлежит репетитору», и ученик своего же ответа не увидел бы.
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='problem_comments_received', verbose_name='Адресат')

    text = models.TextField('Текст')
    # По умолчанию 'group': это значение для репетитора. Комментарий ученика
    # интерфейс создаёт с 'private' — публичные вопросы учеников это канал
    # списывания («а что у тебя получилось в пункте б?»).
    visibility = models.CharField('Видимость', max_length=16,
                                  choices=Visibility.choices,
                                  default=Visibility.GROUP)

    created_at = models.DateTimeField('Создан', auto_now_add=True)
    updated_at = models.DateTimeField('Изменён', auto_now=True)
    # Удаление мягкое: переписка — это история проверки, физически её терять
    # нельзя (в том числе на случай спора об оценке).
    is_deleted = models.BooleanField('Удалён', default=False)

    objects = ProblemCommentQuerySet.as_manager()

    class Meta:
        verbose_name = 'Комментарий к задаче'
        verbose_name_plural = 'Комментарии к задачам'
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['assignment', 'problem_item'],
                         name='idx_comment_assign_item'),
            models.Index(fields=['author', 'created_at'],
                         name='idx_comment_author_date'),
        ]

    def __str__(self):
        return f'{self.author}: {self.text[:40]}'

    @property
    def by_tutor(self):
        """Написано преподавателем.

        Нужно ровно для одного — отличить на экране реплику преподавателя от
        реплики ученика. Признак считается ПО РОЛИ В ЭТОЙ РАБОТЕ, а не по
        `User.role`: автор домашки и преподаватель группы это и есть здешний
        преподаватель, кем бы он ни был записан в профиле.

        Требует `select_related('assignment', 'assignment__group')`, иначе
        выйдет запрос на каждое сообщение.
        """
        assignment = self.assignment
        if assignment.author_id == self.author_id:
            return True
        group = assignment.group
        return group is not None and group.teacher_id == self.author_id

    def note_for(self, viewer):
        """Пометка видимости для читающего — или пустая строка.

        ⚠️ ПОМЕТКА СТАВИТСЯ ТОЛЬКО У ИСКЛЮЧЕНИЙ. Обычный комментарий виден
        всей группе, и подписывать это на каждой строке значит писать одно и
        то же под каждым сообщением. Выделять надо то, что отличается.
        """
        if self.visibility == self.Visibility.GROUP:
            return ''
        viewer_pk = getattr(viewer, 'pk', None)
        if self.visibility == self.Visibility.SELF:
            return 'только я'
        if self.recipient_id:
            return ('лично вам' if self.recipient_id == viewer_pk
                    else 'лично ученику')
        # Личное без адресата — вопрос ученика преподавателю. Автору
        # говорим, кому он написал; остальным (то есть репетитору) — что
        # это личный вопрос, а не сообщение группе.
        if self.author_id == viewer_pk:
            return 'только преподавателю'
        return 'личный вопрос'


def visibility_choices_for(role, individual=False):
    """Варианты видимости ОТ ЛИЦА ТОГО, КТО ПИШЕТ.

    ⚠️ Формулировка зависит от роли, и это не украшение. Прежнее «Только
    репетитор и автор» написано от лица УЧЕНИКА: когда пишет репетитор,
    «автор» это он сам, и вариант означал «только я и я» — ученик такого
    комментария не видел, хотя по названию должен был.

    `role` — 'tutor' или 'student'. Ученику выбор не показывается вовсе
    (его вопрос всегда личный), но список ему тоже нужен: по нему
    подписывается поле ввода.

    ⚠️ `individual` — занятие один на один (сессия 9, фаза 9). Круг
    читателей у `GROUP` там ТОТ ЖЕ, что у `PRIVATE`, но надпись «видно всей
    группе» обещает группу, которой нет. Меняется ТОЛЬКО подпись; правило
    доступа не трогаем — иначе уже написанные комментарии сменили бы
    видимость задним числом.
    """
    visibility = ProblemComment.Visibility
    if role == 'tutor':
        return [
            (visibility.GROUP,
             'видно ученику' if individual else 'видно всей группе'),
            (visibility.PRIVATE, 'видно только этому ученику'),
            (visibility.SELF, 'заметка для себя'),
        ]
    return [
        (visibility.PRIVATE, 'видно вам и преподавателю'),
        (visibility.SELF, 'заметка для себя'),
    ]


# ===========================================================================
# Фаза 3. Собственные задачи репетитора, варианты ответа, позиция в домашке
# ===========================================================================

class CustomProblem(models.Model):
    """Задача, написанная самим репетитором. ПРИВАТНАЯ.

    В общий каталог не попадает НИКОГДА: каталог — это выверенный банк
    олимпиадных задач, туда нельзя подмешивать чужой непроверенный контент.
    Видят её автор и его ученики — и только в составе выданной домашки.

    Отдельная модель, а не `Problem` с флагом: у `Problem` 30 полей импорта,
    эмбеддинги, шлюз качества, дедупликация — всё это к задаче репетитора
    отношения не имеет, а любой недосмотр в фильтрах вывалил бы её в каталог.
    """

    class Kind(models.TextChoices):
        OPEN = 'open', 'Открытая задача'
        TF = 'tf', 'Верно / неверно'
        SINGLE = 'single', 'Один верный вариант'
        MULTIPLE = 'multiple', 'Несколько верных вариантов'

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='custom_problems', verbose_name='Автор')
    title = models.CharField('Название', max_length=300, blank=True,
                             help_text='Необязательно.')
    statement = models.TextField(
        'Условие',
        help_text='Формулы в долларах: $Q_d = 100 - P$. Рендерит KaTeX.')
    kind = models.CharField('Тип', max_length=16,
                            choices=Kind.choices, default=Kind.OPEN)

    # Только для открытых задач.
    correct_answer = models.TextField('Правильный ответ', blank=True)
    # Допуск числового сравнения. По умолчанию 0 — точное совпадение.
    # ⚠️ Сравнение чисел идёт через fractions.Fraction (как в «Классике»
    # Econ Rush), а НЕ через float: 0,1 + 0,2 во float даёт 0.30000000000000004
    # и честный ответ ученика был бы засчитан неверным.
    answer_tolerance = models.DecimalField(
        'Допуск', max_digits=12, decimal_places=6, default=0)

    solution = models.TextField('Эталонное решение', blank=True)
    # [{"text": "...", "result": "..."}, ...] — разбивка решения на шаги.
    # Необязательна: свободный текст решения тоже принимается.
    solution_steps = models.JSONField('Шаги решения', null=True, blank=True)

    topic = models.ForeignKey(
        'problems.Topic', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='custom_problems', verbose_name='Тема')
    difficulty = models.PositiveSmallIntegerField(
        'Сложность (1–5)', null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)])

    created_at = models.DateTimeField('Создана', auto_now_add=True)
    updated_at = models.DateTimeField('Изменена', auto_now=True)
    is_deleted = models.BooleanField('Удалена', default=False)

    class Meta:
        verbose_name = 'Своя задача репетитора'
        verbose_name_plural = 'Свои задачи репетиторов'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['owner', '-created_at'],
                         name='idx_customprob_owner'),
        ]

    def __str__(self):
        return self.title or f'Своя задача #{self.pk}'

    @property
    def is_test(self):
        """Тест это или открытая задача (тесты проверяются автоматически)."""
        return self.kind != self.Kind.OPEN

    def correct_option_ids(self):
        return set(self.options.filter(is_correct=True)
                   .values_list('id', flat=True))


class CustomProblemPart(models.Model):
    """Пункт (а, б, в) в СВОЕЙ задаче репетитора.

    ⚠️ ЗАЧЕМ ОТДЕЛЬНАЯ ТАБЛИЦА, А НЕ `ProblemPart`. `ProblemPart` ссылается
    на `Problem` — задачу общего каталога, куда задача репетитора не
    попадает НИКОГДА. Повесить пункт своей задачи на каталожную строку
    значит завести в каталоге запись, которой там быть не должно.

    ⚠️ НОЛЬ ПУНКТОВ — ЗАДАЧА БЕЗ ПУНКТОВ, и это ЧАСТНЫЙ СЛУЧАЙ «одного
    пункта», а не вторая ветка логики: список пунктов любой задачи
    возвращает хотя бы один элемент (`assignment_rows.answer_parts`).
    Так у ввода, автопроверки и показа результата ровно один путь кода.

    Поля названы КАК У `ProblemPart` (`label`, `statement`, `answer`,
    `points`, `order`) намеренно: весь конвейер проверки по пунктам
    обращается к ним по именам, и совпадение имён избавляет от ветки «если
    пункт свой — спрашивать иначе».
    """

    problem = models.ForeignKey(
        CustomProblem, on_delete=models.CASCADE, related_name='parts',
        verbose_name='Задача')
    label = models.CharField('Метка пункта', max_length=10,
                             help_text='Например: а, б, в')
    statement = models.TextField('Условие пункта', blank=True)
    answer = models.TextField('Правильный ответ', blank=True)
    # Свой допуск на каждый пункт: «а» может просить целое, «б» — процент
    # с точностью до десятых.
    answer_tolerance = models.DecimalField(
        'Допуск', max_digits=12, decimal_places=6, default=0)
    # ⚠️ ТОЛЬКО ВЕС. Сколько стоит задача целиком — решает балл позиции
    # (`AssignmentItem.points`), а `points` пункта делит его между пунктами
    # (`assignment_rows.part_max_score`). То же правило, что у каталожных.
    points = models.DecimalField('Вес пункта', max_digits=5, decimal_places=2,
                                 null=True, blank=True)
    order = models.PositiveIntegerField('Порядок', default=0)

    class Meta:
        verbose_name = 'Пункт своей задачи'
        verbose_name_plural = 'Пункты своих задач'
        ordering = ['order', 'id']

    def __str__(self):
        return '%s — пункт (%s)' % (self.problem, self.label)


class CustomProblemOption(models.Model):
    """Вариант ответа у теста репетитора (tf / single / multiple)."""

    problem = models.ForeignKey(
        CustomProblem, on_delete=models.CASCADE,
        related_name='options', verbose_name='Задача')
    text = models.CharField('Текст варианта', max_length=500)
    is_correct = models.BooleanField('Правильный', default=False)
    order = models.PositiveIntegerField('Порядок', default=0)

    class Meta:
        verbose_name = 'Вариант ответа'
        verbose_name_plural = 'Варианты ответа'
        ordering = ['order', 'id']

    def __str__(self):
        mark = '✓' if self.is_correct else '·'
        return f'{mark} {self.text[:40]}'


def assignment_deadline(assignment):
    """Срок сдачи работы одним понятием — `Assignment.deadline`.

    Полей срока когда-то было два (`deadline` у домашки и `due_at` у
    контрольной типа Б), и они разъехались ровно так, как и должны были:
    экран, спросивший не то поле, печатал «без срока» у работы со сроком.
    С Фазы 0.3 поле одно, а эта функция осталась единственной точкой
    вопроса — чтобы следующий такой раскол ловился в одном месте.
    """
    if assignment is None:
        return None
    return assignment.deadline


class SolutionVisibility(models.TextChoices):
    """Когда ученик увидит эталонное решение."""
    DEADLINE = 'deadline', 'После дедлайна'
    SUBMIT = 'submit', 'Сразу после сдачи'
    MANUAL = 'manual', 'Вручную'
    NEVER = 'never', 'Никогда'


# --- Максимальный балл за позицию: значения по умолчанию -------------------
# Открытая задача дороже теста: тест — одно попадание, задача — рассуждение
# с подпунктами. Числа согласованы с владельцем, менять их можно только тут:
# они же показываются в интерфейсе и складываются в «всего баллов».
DEFAULT_POINTS_PROBLEM = Decimal('10')
DEFAULT_POINTS_TEST = Decimal('3')
# Чего стоит позиция, у которой балл не проставлен вовсе. Единица —
# историческое поведение всей системы, менять нельзя: иначе задним числом
# переоценятся все работы, собранные до появления баллов.
LEGACY_POINTS = Decimal('1')


def default_points(is_test):
    """Балл по умолчанию для НОВОЙ позиции."""
    return DEFAULT_POINTS_TEST if is_test else DEFAULT_POINTS_PROBLEM


def suggested_points(is_test, difficulty):
    """Что подставить в поле балла на шаге «Состав» (ревью 17.08, фаза 10).

    ⚠️ ЭТО ПОДСКАЗКА КОНСТРУКТОРА, А НЕ ЗНАЧЕНИЕ ПО УМОЛЧАНИЮ В БАЗЕ.
    `default_points` остаётся прежней: по ней уже собраны существующие
    работы, и трогать её значило бы переоценить их задним числом. Здесь
    другое правило и другой смысл — «сколько эта задача, скорее всего,
    стоит»: у задачи столько баллов, какова её сложность (1–5), у теста
    один. Репетитор меняет число прямо в строке, и его выбор всегда
    главнее подсказки.

    Сложность в банке проставлена не у всех задач; ноль баллов за задачу —
    это не подсказка, поэтому у безсложностной берём середину шкалы.
    """
    if is_test:
        return Decimal('1')
    level = int(difficulty or 0)
    if not 1 <= level <= 5:
        level = 3
    return Decimal(str(level))


class AssignmentItem(models.Model):
    """Позиция задачи в домашке.

    Зачем нужна отдельная модель, а не просто M2M `Assignment.problems`:
    в домашке рядом стоят задачи каталога и свои задачи репетитора, и у
    КАЖДОЙ ПОЗИЦИИ своя обвязка — порядок, балл, комментарии, решалка,
    график. Повесить это на M2M некуда, а на задачу каталога вешать нельзя:
    одна и та же задача стоит в разных домашках с разными баллами и разными
    обсуждениями.

    Ровно одна из двух ссылок заполнена — это проверяется на уровне БАЗЫ
    (CheckConstraint), а не только в коде: позиция без задачи или с двумя
    задачами сразу — это порча данных, её надо ловить до записи.
    """

    assignment = models.ForeignKey(
        'problems.Assignment', on_delete=models.CASCADE,
        related_name='items', verbose_name='Домашка')
    order = models.PositiveIntegerField('Порядок', default=0)

    catalog_problem = models.ForeignKey(
        'problems.Problem', on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='assignment_items', verbose_name='Задача каталога')
    custom_problem = models.ForeignKey(
        CustomProblem, on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='assignment_items', verbose_name='Своя задача')

    # Максимальный балл за позицию. Правится репетитором прямо на странице
    # задания. Пусто бывает только у позиций, созданных до появления значений
    # по умолчанию, — миграция 0032 их заполнила, а новые заполняет save().
    points = models.DecimalField('Балл', max_digits=6, decimal_places=2,
                                 null=True, blank=True)

    # --- Утверждение ответов репетитором ---------------------------------
    # {"": "5000", "<pk пункта>": "50"} — что именно проверять автоматически.
    #
    # ⚠️ ЗАЧЕМ ОТДЕЛЬНОЕ ПОЛЕ, А НЕ ПРАВКА КАТАЛОГА. Каталог общий на всех
    # репетиторов, а утверждение — решение КОНКРЕТНОГО человека для
    # КОНКРЕТНОЙ работы. Правка каталога из конструктора домашки означала бы,
    # что один репетитор молча меняет задачу всем остальным.
    #
    # ⚠️ ПУСТО = НЕ УТВЕРЖДАЛ. Это не «нет ответа», а «человек не смотрел», и
    # поведение по умолчанию тут безопасное: задача уходит на ручную
    # проверку. Причина конкретная: в банке поле «ответ» сплошь и рядом не
    # ответ, а фраза целиком или число из середины решения, и автопроверка
    # по такому эталону ставит незаслуженный ноль.
    answer_override = models.JSONField(
        'Утверждённые ответы', null=True, blank=True)

    # --- Фаза 19. График к задаче ----------------------------------------
    # Ссылка на сохранённый график калькулятора. Пока показывается плашкой
    # с названием: формат сцены не определён (calc2 в этой сессии не
    # трогали), полноценная отрисовка появится, когда он будет известен.
    graph = models.ForeignKey(
        'problems.SavedGraph', on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='assignment_items', verbose_name='График')

    # --- Фаза 5. Решалка ---------------------------------------------------
    # Пусто = берём решение из каталога (или из своей задачи). Заполнено =
    # репетитор написал своё и оно главнее. Так у задач каталога без решения
    # появляется решение, а у задач с решением — возможность его заменить,
    # и при этом каталог остаётся нетронутым.
    solution_override = models.TextField('Своё решение', blank=True)
    # [{"text": "...", "result": "..."}, ...] — то же, что у своей задачи.
    solution_steps = models.JSONField('Шаги решения', null=True, blank=True)
    solution_visible_after = models.CharField(
        'Когда показать решение', max_length=16,
        choices=SolutionVisibility.choices,
        default=SolutionVisibility.DEADLINE)
    # Момент, когда репетитор нажал «Открыть решение сейчас».
    solution_released_at = models.DateTimeField(
        'Открыто вручную', null=True, blank=True)

    class Meta:
        verbose_name = 'Задача в домашке'
        verbose_name_plural = 'Задачи в домашке'
        ordering = ['order', 'id']
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(catalog_problem__isnull=False,
                             custom_problem__isnull=True)
                    | models.Q(catalog_problem__isnull=True,
                               custom_problem__isnull=False)
                ),
                name='assignment_item_exactly_one_problem',
            ),
        ]

    def __str__(self):
        return f'{self.assignment}: {self.order}. {self.problem_title}'

    def save(self, *args, **kwargs):
        """Новой позиции проставляем балл по умолчанию: 10 задаче, 3 тесту.

        ⚠️ Только при СОЗДАНИИ и только если балл не задан. Уже собранные
        задания править нельзя: репетитор мог поставить свои числа, и
        «умное» переназначение молча переоценило бы сданные работы.
        """
        if self._state.adding and self.points is None:
            self.points = default_points(self.is_test)
        return super().save(*args, **kwargs)

    # -- Единая точка доступа к задаче, какой бы она ни была ---------------
    # Экраны не должны каждый раз писать «если каталожная — то так, если
    # своя — то эдак»: расхождение в одном шаблоне и половина страницы пустая.

    @property
    def problem(self):
        """Сама задача — каталожная или своя."""
        return self.catalog_problem or self.custom_problem

    @property
    def is_custom(self):
        return self.custom_problem_id is not None

    @property
    def problem_title(self):
        problem = self.problem
        if problem is None:
            return '(задача удалена)'
        return problem.title or f'Задача #{problem.pk}'

    @property
    def statement(self):
        problem = self.problem
        return problem.statement if problem is not None else ''

    @property
    def is_test(self):
        """Тест ли это (тесты проверяются автоматически, сразу после сдачи)."""
        if self.custom_problem_id is not None:
            return self.custom_problem.is_test
        if self.catalog_problem_id is None:
            return False
        return problem_types.is_test(self.catalog_problem.problem_type)

    @property
    def correct_answer(self):
        """Правильный ответ в человекочитаемом виде (для страницы репетитора)."""
        if self.custom_problem_id is not None:
            if self.custom_problem.is_test:
                return ', '.join(
                    o.text for o in self.custom_problem.options.filter(
                        is_correct=True))
            return self.custom_problem.correct_answer
        if self.catalog_problem_id is None:
            return ''
        return self.catalog_problem.answer

    @property
    def answers_approved(self):
        """Утвердил ли репетитор, что именно проверять автоматически.

        Своя задача репетитора и тест утверждения не требуют: у первой
        эталон писал живой человек именно как эталон, у второго верный
        вариант задан разметкой, а не угадан из текста.
        """
        if self.is_custom or self.is_test:
            return True
        return bool(self.answer_override)

    def approved_answer(self, part=None):
        """Утверждённый ответ на пункт (или на задачу целиком). '' — нет."""
        if not self.answer_override:
            return ''
        key = str(part.pk) if part is not None else ''
        return (self.answer_override.get(key) or '').strip()

    # --- Фаза 5. Решение: что показывать и кому --------------------------

    @property
    def solution_source(self):
        """Откуда решение: 'own' — своё, 'catalog' — из каталога, '' — нет."""
        if self.solution_override.strip():
            return 'own'
        problem = self.problem
        if problem is not None and (problem.solution or '').strip():
            return 'catalog' if not self.is_custom else 'own'
        return ''

    @property
    def solution_text(self):
        """Текст решения с учётом замены."""
        if self.solution_override.strip():
            return self.solution_override
        problem = self.problem
        return (problem.solution or '') if problem is not None else ''

    @property
    def has_solution(self):
        return bool(self.solution_text.strip())

    def is_tutor_for(self, user):
        """Репетитор этой домашки: её автор или преподаватель её группы."""
        if user is None or not user.is_authenticated:
            return False
        assignment = self.assignment
        if assignment.author_id == user.pk:
            return True
        group = getattr(assignment, 'group', None)
        return group is not None and group.teacher_id == user.pk

    def _student_submitted(self, user):
        """Сдал ли этот ученик эту позицию."""
        from .models import Submission
        return Submission.objects.filter(
            student=user, assignment=self.assignment,
            status__in=('submitted', 'reviewed'),
        ).filter(
            models.Q(problem_item=self)
            | models.Q(problem_item__isnull=True,
                       problem=self.catalog_problem_id)
        ).exists()

    def is_solution_visible_for(self, user, now=None):
        """Можно ли ЭТОМУ пользователю показать эталонное решение.

        Репетитор видит всегда — он его и написал. Для ученика:
        * `deadline` — после дедлайна домашки. ЕСЛИ ДЕДЛАЙНА НЕТ, решение
          НЕ показывается, пока репетитор не откроет вручную: «после
          никогда» не наступает, а показать решение раньше времени —
          необратимо (задачу уже не задать заново);
        * `submit`   — после того, как ЭТОТ ученик сдал;
        * `manual`   — только если репетитор нажал «Открыть решение»;
        * `never`    — никогда, и ручное открытие тут не работает.
        """
        if user is None or not getattr(user, 'is_authenticated', False):
            return False
        if self.is_tutor_for(user):
            return True
        if not self.has_solution:
            return False

        now = now or timezone.now()
        mode = self.solution_visible_after
        released = (self.solution_released_at is not None
                    and self.solution_released_at <= now)

        if mode == SolutionVisibility.NEVER:
            return False
        if mode == SolutionVisibility.MANUAL:
            return released
        if mode == SolutionVisibility.SUBMIT:
            return self._student_submitted(user)
        # SolutionVisibility.DEADLINE
        deadline = assignment_deadline(self.assignment)
        if deadline is None:
            return released
        return now >= deadline or released

    def solution_unlock_hint(self):
        """Человеческая подсказка «когда откроется» — вместо пустоты."""
        mode = self.solution_visible_after
        if mode == SolutionVisibility.NEVER:
            return 'Решение к этой задаче не показывается.'
        if mode == SolutionVisibility.SUBMIT:
            return 'Решение откроется сразу после того, как вы сдадите работу.'
        if mode == SolutionVisibility.MANUAL:
            return 'Решение откроет преподаватель.'
        deadline = assignment_deadline(self.assignment)
        if deadline is None:
            return 'Дедлайна нет — решение откроет преподаватель.'
        # Через `timefmt`: f-строка напечатала бы UTC (см. `problems/timefmt.py`).
        from .timefmt import fmt

        return 'Решение откроется после дедлайна %s.' % fmt(deadline)


# ===========================================================================
# Фаза 4. Сохранённое и папки
# ===========================================================================

class SavedFolder(models.Model):
    """Папка «Сохранённого». ПЛОСКАЯ — вложенности нет.

    Дерево папок соблазнительно, но у него всегда одна и та же судьба:
    пользователь строит иерархию один раз, а потом не может вспомнить, куда
    что положил. Плоский список + поиск закрывает задачу и не требует
    ни хлебных крошек, ни перетаскивания, ни разрешения циклов.
    """

    class Kind(models.TextChoices):
        PROBLEMS = 'problems', 'Задачи'
        GRAPHS = 'graphs', 'Графики'

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='saved_folders', verbose_name='Владелец')
    name = models.CharField('Название', max_length=120)
    # Папки задач и папки графиков не смешиваются: список «переместить в
    # папку» на странице задачи не должен предлагать папки для графиков.
    kind = models.CharField('Для чего', max_length=16,
                            choices=Kind.choices, default=Kind.PROBLEMS)
    order = models.PositiveIntegerField('Порядок', default=0)
    created_at = models.DateTimeField('Создана', auto_now_add=True)

    class Meta:
        verbose_name = 'Папка сохранённого'
        verbose_name_plural = 'Папки сохранённого'
        ordering = ['order', 'name']
        constraints = [
            models.UniqueConstraint(fields=['owner', 'kind', 'name'],
                                    name='uniq_saved_folder_name'),
        ]

    def __str__(self):
        return f'{self.name} ({self.get_kind_display()})'


class SavedProblem(models.Model):
    """Задача, отложенная пользователем «к себе».

    Как и позиция в домашке, ссылается либо на каталожную задачу, либо на
    свою — ровно одну из двух (проверяется базой).
    """

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='saved_problems', verbose_name='Владелец')
    catalog_problem = models.ForeignKey(
        'problems.Problem', on_delete=models.CASCADE, null=True, blank=True,
        related_name='saved_by', verbose_name='Задача каталога')
    custom_problem = models.ForeignKey(
        CustomProblem, on_delete=models.CASCADE, null=True, blank=True,
        related_name='saved_by', verbose_name='Своя задача')
    # null = «Без папки». Отдельной служебной папки не заводим: она была бы
    # неудаляемой и всё равно означала бы «не в папке».
    folder = models.ForeignKey(
        SavedFolder, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='problems', verbose_name='Папка')
    note = models.TextField('Заметка', blank=True)
    created_at = models.DateTimeField('Сохранена', auto_now_add=True)
    is_deleted = models.BooleanField('Удалена', default=False)

    class Meta:
        verbose_name = 'Сохранённая задача'
        verbose_name_plural = 'Сохранённые задачи'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(catalog_problem__isnull=False,
                             custom_problem__isnull=True)
                    | models.Q(catalog_problem__isnull=True,
                               custom_problem__isnull=False)
                ),
                name='saved_problem_exactly_one_problem',
            ),
            # Одну и ту же задачу нельзя сохранить дважды.
            models.UniqueConstraint(
                fields=['owner', 'catalog_problem'],
                condition=models.Q(catalog_problem__isnull=False),
                name='uniq_saved_catalog_problem'),
            models.UniqueConstraint(
                fields=['owner', 'custom_problem'],
                condition=models.Q(custom_problem__isnull=False),
                name='uniq_saved_custom_problem'),
        ]

    def __str__(self):
        return f'{self.owner}: {self.problem_title}'

    @property
    def problem(self):
        return self.catalog_problem or self.custom_problem

    @property
    def problem_title(self):
        problem = self.problem
        if problem is None:
            return '(задача удалена)'
        return problem.title or f'Задача #{problem.pk}'



class ProblemProgress(models.Model):
    """Как прошла задача у ученика (каталог «Стол», 18.09.2026, ADR 0119).

    Статус в строке ленты и «Как прошло?» под условием. Одна строка на пару
    (пользователь, задача). Правила — в `catalog/progress.py`: открытие
    вошедшим заводит `opened`; «решил сам» после открытого решения
    недоступно; тест ставит статус сам по попыткам.
    """

    class Status(models.TextChoices):
        OPENED = 'opened', 'Открывал'
        SOLVED_SELF = 'solved_self', 'Решил сам'
        SOLVED_HINT = 'solved_hint', 'С подсказкой'
        FAILED = 'failed', 'Не получилось'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='problem_progress', verbose_name='Ученик')
    problem = models.ForeignKey(
        'problems.Problem', on_delete=models.CASCADE,
        related_name='progress', verbose_name='Задача')
    status = models.CharField('Как прошло', max_length=16, choices=Status.choices,
                              default=Status.OPENED)
    hints_opened = models.PositiveSmallIntegerField('Открыто подсказок', default=0)
    solution_viewed = models.BooleanField('Смотрел решение', default=False)
    # ⚠️ «РЕШИТЬ ЗАНОВО» — МЯГКИЙ СБРОС (решение владельца 24.09.2026, ADR 0130).
    # Сброс чистит ЭКРАН ученика: `hints_opened`, `solution_viewed` и статус
    # снова как у новой задачи. Что было до сброса, не теряется: максимум
    # открытых подсказок и факт «смотрел решение» копятся здесь, и честный
    # факт — это «до сброса ИЛИ после» (`catalog/progress.py`). Чат и попытки
    # на экране — только новее `reset_at`; в базе не удаляется ничего.
    reset_at = models.DateTimeField('Решить заново: когда', null=True, blank=True)
    hints_before_reset = models.PositiveSmallIntegerField(
        'Подсказок до сброса (максимум)', default=0)
    solution_before_reset = models.BooleanField('Смотрел решение до сброса', default=False)
    updated_at = models.DateTimeField('Изменено', auto_now=True, db_index=True)

    class Meta:
        verbose_name = 'Прогресс по задаче'
        verbose_name_plural = 'Прогресс по задачам'
        constraints = [models.UniqueConstraint(fields=['user', 'problem'],
                                               name='uniq_progress_user_problem')]

    def __str__(self):
        return '%s, %s' % (self.problem_id, self.get_status_display())

class SavedGraph(models.Model):
    """График, сохранённый пользователем из калькулятора.

    ⚠️ Формат `scene` в этой сессии НЕ выясняется и calc2 НЕ трогается.
    Здесь заведено только место для хранения: JSON произвольной формы.
    Что именно в него кладёт калькулятор — вопрос отдельной задачи после
    слияния ветки feat/calc2-shipu.
    """

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='saved_graphs', verbose_name='Владелец')
    name = models.CharField('Название', max_length=200)
    scene = models.JSONField('Сцена калькулятора', default=dict, blank=True)
    # Путь к картинке-превью (например, PNG, снятый калькулятором).
    preview = models.CharField('Превью (путь)', max_length=500, blank=True)
    folder = models.ForeignKey(
        SavedFolder, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='graphs', verbose_name='Папка')
    created_at = models.DateTimeField('Создан', auto_now_add=True)
    updated_at = models.DateTimeField('Изменён', auto_now=True)
    is_deleted = models.BooleanField('Удалён', default=False)

    class Meta:
        verbose_name = 'Сохранённый график'
        verbose_name_plural = 'Сохранённые графики'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['owner', '-created_at'],
                         name='idx_savedgraph_owner'),
        ]

    def __str__(self):
        return self.name


# ===========================================================================
# Фаза 5. Решалка — правила показа эталонного решения
# ===========================================================================

# ===========================================================================
# Фаза 6. Контрольные: попытка и черновики ответов
# ===========================================================================

class ExamAttempt(models.Model):
    """Попытка ученика написать контрольную.

    ⚠️ ГЛАВНОЕ: `expires_at` вычисляет СЕРВЕР в момент старта. Часам на
    устройстве ученика доверия нет — перевести системное время на час назад
    умеет любой школьник. Клиент получает готовый момент истечения и только
    рисует обратный отсчёт; решение «время вышло» принимает сервер.
    """

    assignment = models.ForeignKey(
        'problems.Assignment', on_delete=models.CASCADE,
        related_name='exam_attempts', verbose_name='Работа')
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='exam_attempts', verbose_name='Ученик')

    started_at = models.DateTimeField('Начата', auto_now_add=True)
    expires_at = models.DateTimeField('Истекает', null=True, blank=True)
    submitted_at = models.DateTimeField('Сдана', null=True, blank=True)
    is_auto_submitted = models.BooleanField('Сдана автоматически',
                                            default=False)
    # Обновляется при автосохранении черновика: видно, что ученик жив и
    # работа не брошена.
    last_heartbeat = models.DateTimeField('Последняя активность',
                                          null=True, blank=True)

    class Meta:
        verbose_name = 'Попытка контрольной'
        verbose_name_plural = 'Попытки контрольных'
        ordering = ['-started_at']
        constraints = [
            # Одна попытка на пару (работа, ученик). Вторая попытка — это
            # уже другая контрольная, а не «ещё разок».
            models.UniqueConstraint(fields=['assignment', 'student'],
                                    name='uniq_exam_attempt'),
        ]

    def __str__(self):
        return f'{self.student} — {self.assignment}'

    @classmethod
    def start(cls, assignment, student, now=None):
        """Начинает попытку (или возвращает уже начатую).

        Момент истечения считается ЗДЕСЬ, от серверного времени:
        * окно (тип A) — до конца окна;
        * лимит (тип Б) — старт + лимит, но не позже срока сдачи (иначе
          ученик, стартовавший за минуту до дедлайна, получил бы лишний час).
        """
        now = now or timezone.now()
        attempt = cls.objects.filter(assignment=assignment,
                                     student=student).first()
        if attempt is not None:
            return attempt

        expires_at = None
        mode = assignment.exam_mode
        if mode == assignment.ExamMode.WINDOW:
            expires_at = assignment.ends_at
        elif mode == assignment.ExamMode.LIMIT:
            if assignment.duration_minutes:
                expires_at = now + timezone.timedelta(
                    minutes=assignment.duration_minutes)
            due = assignment.deadline
            if due and (expires_at is None or expires_at > due):
                expires_at = due

        return cls.objects.create(assignment=assignment, student=student,
                                  expires_at=expires_at, last_heartbeat=now)

    def seconds_left(self, now=None):
        """Сколько секунд осталось (None — без ограничения)."""
        if self.expires_at is None:
            return None
        now = now or timezone.now()
        return max(0, int((self.expires_at - now).total_seconds()))

    @property
    def is_expired(self):
        left = self.seconds_left()
        return left is not None and left <= 0

    def touch(self, now=None):
        """Отметка «ученик на связи» при автосохранении."""
        self.last_heartbeat = now or timezone.now()
        self.save(update_fields=['last_heartbeat'])


class AnswerDraft(models.Model):
    """Черновик ответа — автосохранение во время контрольной.

    Требование, ради которого модель существует: при обрыве связи или
    закрытии вкладки написанное НЕ теряется. Ученик возвращается, видит свои
    ответы, а таймер идёт от `expires_at` попытки — не от нуля и не от того,
    сколько он реально просидел за экраном.
    """

    attempt = models.ForeignKey(
        ExamAttempt, on_delete=models.CASCADE,
        related_name='drafts', verbose_name='Попытка')
    problem_item = models.ForeignKey(
        'problems.AssignmentItem', on_delete=models.CASCADE,
        related_name='drafts', verbose_name='Задача в домашке')
    answer_draft = models.TextField('Черновик ответа', blank=True)
    # Развёрнутый ход решения. Отдельным полем, а не в одном с ответом:
    # набор полей ответа един для всех задач (ответ + решение + файл), и
    # черновик обязан сохранять ровно то же, что покажет форма при возврате.
    # Файл не автосохраняем — его нельзя переслать «по ходу набора»;
    # прикреплённое уезжает при сдаче.
    solution_draft = models.TextField('Черновик решения', blank=True)
    # ⚠️ Пункт задачи (а/б/в). NULL = «задача целиком» — так выглядит
    # задача БЕЗ пунктов, и это ЕДИНСТВЕННОЕ отличие: она обрабатывается
    # тем же кодом как задача с одним безымянным пунктом. Двух веток логики
    # («если есть пункты, то так, иначе эдак») в проекте уже хватило.
    part = models.ForeignKey(
        'problems.ProblemPart', on_delete=models.CASCADE,
        null=True, blank=True, related_name='drafts', verbose_name='Пункт')
    # Пункт СВОЕЙ задачи репетитора — своя таблица, своя ссылка
    # (см. объяснение у `PartAnswer.custom_part`).
    custom_part = models.ForeignKey(
        'problems.CustomProblemPart', on_delete=models.CASCADE,
        null=True, blank=True, related_name='drafts',
        verbose_name='Пункт своей задачи')
    updated_at = models.DateTimeField('Сохранён', auto_now=True)

    class Meta:
        verbose_name = 'Черновик ответа'
        verbose_name_plural = 'Черновики ответов'
        constraints = [
            # Два ограничения вместо одного: в SQL два NULL НЕ равны друг
            # другу, поэтому обычный UNIQUE(attempt, item, part) не запретил
            # бы два черновика «задачи целиком». Условные ограничения
            # закрывают оба случая честно.
            models.UniqueConstraint(
                fields=['attempt', 'problem_item', 'part'],
                condition=models.Q(part__isnull=False),
                name='uniq_answer_draft_part'),
            models.UniqueConstraint(
                fields=['attempt', 'problem_item', 'custom_part'],
                condition=models.Q(custom_part__isnull=False),
                name='uniq_answer_draft_custom'),
            # ⚠️ «Задача целиком» — это когда пусты ОБЕ ссылки. Без второго
            # условия три пункта своей задачи (part=NULL) считались бы тремя
            # черновиками одной задачи и ломались об уникальность.
            models.UniqueConstraint(
                fields=['attempt', 'problem_item'],
                condition=models.Q(part__isnull=True,
                                   custom_part__isnull=True),
                name='uniq_answer_draft_whole'),
        ]

    def __str__(self):
        return f'{self.attempt}: позиция {self.problem_item_id}'


class WorkFeedback(models.Model):
    """Комментарий преподавателя КО ВСЕЙ РАБОТЕ одного ученика.

    ⚠️ Зачем отдельно от `TeacherFeedback`. Тот привязан к решению ОДНОЙ
    задачи, а «в целом разобрался, но следи за единицами» относится к
    работе целиком. Класть такое в комментарий к последней задаче — значит
    прятать главное в случайном месте: ученик открывает разбор и должен
    видеть общий вывод сразу под баллом, а не искать его внизу страницы.

    `ProblemComment` для этого не годится: он требует позицию задачи.
    """

    assignment = models.ForeignKey(
        'problems.Assignment', on_delete=models.CASCADE,
        related_name='work_feedback', verbose_name='Работа')
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='work_feedback', verbose_name='Ученик')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='work_feedback_written',
        verbose_name='Написал')
    comment = models.TextField('Комментарий к работе', blank=True)
    updated_at = models.DateTimeField('Обновлён', auto_now=True)

    class Meta:
        verbose_name = 'Комментарий к работе'
        verbose_name_plural = 'Комментарии к работам'
        constraints = [
            models.UniqueConstraint(fields=['assignment', 'student'],
                                    name='uniq_work_feedback'),
        ]

    def __str__(self):
        return f'{self.assignment}: {self.student}'


class AiUsageLog(models.Model):
    """Расход на обращения к ИИ — по одной строке на запрос.

    ⚠️ Считаем ТОКЕНЫ И ДЕНЬГИ, а не «сколько раз нажали». Без этого нельзя
    ни назвать цену функции, ни заметить, что она подорожала. Цена берётся
    из настроек на момент записи: тариф поменяется — прошлые записи не
    должны молча пересчитаться.
    """

    # ⚠️ ПУСТОЙ «КТО» РАЗРЕШЁН С 13.09.2026, И ЭТО НЕ ПОСЛАБЛЕНИЕ, А
    # ЧИНКА УЧЁТА. Обязательный автор был верен, пока к модели обращались
    # только вошедшие репетиторы. Переранжирование поиска работает и для
    # ГОСТЯ — а строку расхода без пользователя записать было некуда, и
    # `core._log` такие строки молча не писал вовсе. Денежный потолок,
    # считающий по этому журналу, не видел бы тогда основную часть трат
    # именно той функции, ради которой он и заведён. Пустое значение
    # читается однозначно: «обращение без входа».
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='ai_usage', verbose_name='Кто',
        null=True, blank=True)
    kind = models.CharField('Что делали', max_length=40,
                            default='homework_plan')
    model_name = models.CharField('Модель', max_length=80)
    input_tokens = models.PositiveIntegerField('Токенов на входе', default=0)
    output_tokens = models.PositiveIntegerField('Токенов на выходе', default=0)
    cost_usd = models.DecimalField('Стоимость, $', max_digits=10,
                                   decimal_places=6, default=0)
    # ⚠️ ТОКЕНЫ КЭША СЧИТАЕМ ОТДЕЛЬНО. Скидка за повторно отправляемое
    # начало запроса — 90%, но она достаётся только при ПОБАЙТНОМ совпадении
    # кэшируемого блока. Без отдельного счётчика «работает ли кэш вообще»
    # проверить нечем: общая сумма входных токенов выглядит одинаково и при
    # 100% попаданий, и при нуле.
    cache_write_tokens = models.PositiveIntegerField(
        'Токенов записано в кэш', default=0)
    cache_read_tokens = models.PositiveIntegerField(
        'Токенов прочитано из кэша', default=0)
    # ⚠️ ТОКЕНЫ РАССУЖДЕНИЯ СЧИТАЕМ ОТДЕЛЬНО. У моделей с рассуждением они
    # тарифицируются как выходные, но в output_tokens от полезного ответа
    # неотличимы — без отдельного поля нельзя понять, куда ушла половина
    # бюджета прогона.
    reasoning_tokens = models.IntegerField(
        'Токенов рассуждения', default=0)
    provider = models.CharField('Поставщик', max_length=40, blank=True)
    seconds = models.FloatField('Секунд', default=0)
    ok = models.BooleanField('Успешно', default=True)
    note = models.CharField('Заметка', max_length=300, blank=True)
    created_at = models.DateTimeField('Когда', auto_now_add=True)

    class Meta:
        verbose_name = 'Расход на ИИ'
        verbose_name_plural = 'Расходы на ИИ'
        ordering = ['-created_at']
        # Второй индекс — под суточный денежный потолок (`core.spent_today`):
        # он суммирует стоимость по ВИДУ работы за сегодня, а не по автору.
        indexes = [models.Index(fields=['user', 'created_at']),
                   models.Index(fields=['kind', 'created_at'])]

    def __str__(self):
        return f'{self.user}: {self.model_name} ${self.cost_usd}'


class PartAnswer(models.Model):
    """Ответ ученика на ОДИН пункт задачи.

    ⚠️ ЗАЧЕМ. Задача «а) найдите TC, б) найдите ATC» полностью
    автопроверяема — в каждом пункте просят число. Но поле ответа было
    ОДНО на всю задачу, и проверить её машина не могла: непонятно, где
    кончается ответ на «а» и начинается ответ на «б». Ученик писал в одну
    строку, репетитор разбирался руками.

    `part = NULL` — «задача целиком»: так хранится ответ на задачу БЕЗ
    пунктов. Это не костыль, а способ иметь ОДИН путь кода: список пунктов
    для любой задачи возвращает хотя бы один элемент.

    Развёрнутое решение («Моё решение») остаётся ОДНО на задачу и живёт в
    `Submission.solution_text`: ход рассуждения общий, разрезать его по
    пунктам — значит заставить ученика писать одно и то же дважды.
    """

    submission = models.ForeignKey(
        'problems.Submission', on_delete=models.CASCADE,
        related_name='part_answers', verbose_name='Решение')
    part = models.ForeignKey(
        'problems.ProblemPart', on_delete=models.CASCADE,
        null=True, blank=True, related_name='student_answers',
        verbose_name='Пункт')
    # ⚠️ ПУНКТ СВОЕЙ ЗАДАЧИ ЖИВЁТ В ДРУГОЙ ТАБЛИЦЕ, поэтому ссылка вторая.
    # Заполнена ровно одна из двух (или ни одной — тогда это «вся задача»).
    # Складывать их в одно поле нельзя: номера в двух таблицах свои, и
    # пункт №3 каталога перепутался бы с пунктом №3 своей задачи.
    custom_part = models.ForeignKey(
        CustomProblemPart, on_delete=models.CASCADE,
        null=True, blank=True, related_name='student_answers',
        verbose_name='Пункт своей задачи')
    answer = models.TextField('Ответ ученика', blank=True)
    # None — машина не проверяла (нет эталона или ответ словесный и
    # эталона нет). Явное «не знаю» лучше молчаливого False.
    is_correct = models.BooleanField('Верно', null=True, blank=True)
    score = models.DecimalField('Балл за пункт', max_digits=6,
                                decimal_places=2, null=True, blank=True)
    max_score = models.DecimalField('Максимум за пункт', max_digits=6,
                                    decimal_places=2, null=True, blank=True)
    # Ноль поставлен машиной за ПУСТОТУ, а не за ошибку.
    #
    # ⚠️ Зачем отдельный признак, а не «score = 0». Ноль за неверный ответ и
    # ноль за отсутствие ответа выглядят одинаково в базе, но говорят
    # репетитору разное: первый он перепроверять не станет, второй — может
    # захотеть (ученик сдал не туда, прикрепил файл не тем полем). Признак
    # позволяет честно написать «ответа не было» и дать кнопку «изменить».
    auto_zero = models.BooleanField('Ноль автоматом за пустоту', default=False)

    class Meta:
        verbose_name = 'Ответ на пункт'
        verbose_name_plural = 'Ответы на пункты'
        ordering = ['part__order', 'part__label', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['submission', 'part'],
                condition=models.Q(part__isnull=False),
                name='uniq_part_answer_part'),
            models.UniqueConstraint(
                fields=['submission', 'custom_part'],
                condition=models.Q(custom_part__isnull=False),
                name='uniq_part_answer_custom'),
            # ⚠️ «Задача целиком» — это когда пусты ОБЕ ссылки (см. выше).
            models.UniqueConstraint(
                fields=['submission'],
                condition=models.Q(part__isnull=True,
                                   custom_part__isnull=True),
                name='uniq_part_answer_whole'),
        ]

    def __str__(self):
        part = self.part or self.custom_part
        label = part.label if part is not None else 'вся задача'
        return f'{self.submission_id}: {label}'


# ===========================================================================
# Фаза 7. Логирование учебных событий
# ===========================================================================

class LearningEvent(models.Model):
    """Одно учебное событие: кто, что, где, сколько времени.

    Зачем собирать это ДО того, как появились экраны статистики: историю
    нельзя восстановить задним числом. Экран можно нарисовать в любой
    момент, а данные за прошлый месяц взять неоткуда.

    Тема и сложность продублированы прямо в событии — намеренно. Статистика
    «сколько верных по теме N за квартал» иначе требовала бы join через
    задачу к M2M-темам на каждой строке; к тому же тема у задачи может
    смениться, а событие должно остаться таким, каким было в момент решения.
    """

    class Source(models.TextChoices):
        CATALOG = 'catalog', 'Каталог'
        HOMEWORK = 'homework', 'Домашка'
        EXAM = 'exam', 'Контрольная'
        GAME = 'game', 'Игра'

    class EventType(models.TextChoices):
        OPENED = 'opened', 'Открыл'
        ATTEMPTED = 'attempted', 'Попытался'
        SOLVED = 'solved', 'Решил верно'
        FAILED = 'failed', 'Ошибся'
        HINT_USED = 'hint_used', 'Открыл подсказку'
        SKIPPED = 'skipped', 'Пропустил'

    # Пусто у анонимных партий игры — игра работает без входа.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='learning_events', verbose_name='Пользователь')
    session_key = models.CharField('Ключ сессии', max_length=64,
                                   blank=True, db_index=True)

    source = models.CharField('Откуда', max_length=16, choices=Source.choices)
    event_type = models.CharField('Событие', max_length=16,
                                  choices=EventType.choices)

    catalog_problem = models.ForeignKey(
        'problems.Problem', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='learning_events', verbose_name='Задача каталога')
    custom_problem = models.ForeignKey(
        CustomProblem, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='learning_events', verbose_name='Своя задача')
    assignment = models.ForeignKey(
        'problems.Assignment', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='learning_events', verbose_name='Работа')

    topic = models.ForeignKey(
        'problems.Topic', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='learning_events', verbose_name='Тема')
    difficulty = models.PositiveSmallIntegerField('Сложность',
                                                  null=True, blank=True)
    time_spent_seconds = models.PositiveIntegerField('Секунд потрачено',
                                                     null=True, blank=True)
    # Режим игры, комбо, номер вопроса — всё, что специфично для источника.
    payload = models.JSONField('Подробности', default=dict, blank=True)

    created_at = models.DateTimeField('Когда', auto_now_add=True,
                                      db_index=True)

    class Meta:
        verbose_name = 'Учебное событие'
        verbose_name_plural = 'Учебные события'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', '-created_at'],
                         name='idx_event_user_date'),
            models.Index(fields=['user', 'topic'], name='idx_event_user_topic'),
            models.Index(fields=['source', '-created_at'],
                         name='idx_event_source_date'),
        ]

    def __str__(self):
        who = self.user or f'аноним({self.session_key[:8]})'
        return f'{who}: {self.get_event_type_display()} ({self.source})'


# ===========================================================================
# Сессия 7, фаза 9 — субъективная сложность работы
# ===========================================================================

class WorkDifficulty(models.Model):
    """Насколько сложной работа показалась УЧЕНИКУ. Шкала 1–10.

    ⚠️ ЭТО ЕДИНСТВЕННЫЙ ИСТОЧНИК МЕТРИКИ «СРЕДНЯЯ СЛОЖНОСТЬ». Вычислить её
    из баллов нельзя: низкий балл говорит о том, что ученик не справился, а
    не о том, что задача трудная — он мог не разобраться в лёгкой теме или
    не успеть. Спрашиваем прямо.

    ⚠️ ВОПРОС НЕОБЯЗАТЕЛЬНЫЙ. Строки нет — значит ученик не ответил, и это
    нормальное состояние, а не пропущенные данные. Поэтому «нет оценок»
    пишется словами, а не нулём: ноль по шкале 1–10 означал бы оценку.

    Одна оценка на пару (работа, ученик): повторная отправка ОБНОВЛЯЕТ, а не
    плодит записи.
    """

    MIN = 1
    MAX = 10

    assignment = models.ForeignKey(
        'problems.Assignment', on_delete=models.CASCADE,
        related_name='difficulty_votes', verbose_name='Работа')
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='work_difficulty_votes', verbose_name='Ученик')
    value = models.PositiveSmallIntegerField(
        'Сложность', validators=[MinValueValidator(MIN),
                                 MaxValueValidator(MAX)],
        help_text='1 — легко, 10 — очень сложно.')
    created_at = models.DateTimeField('Когда', auto_now_add=True)
    updated_at = models.DateTimeField('Изменено', auto_now=True)

    class Meta:
        verbose_name = 'Оценка сложности работы'
        verbose_name_plural = 'Оценки сложности работ'
        constraints = [
            models.UniqueConstraint(fields=['assignment', 'student'],
                                    name='uniq_difficulty_per_work'),
        ]

    def __str__(self):
        return '%s — %s: %d' % (self.assignment, self.student, self.value)


def average_difficulty(votes):
    """Среднее по оценкам сложности. Пусто — None, а не ноль.

    Одна функция на оба места показа (карточка ученика и блок «Проверены»),
    чтобы «4,3 из 10» считалось одинаково.
    """
    values = [vote.value if hasattr(vote, 'value') else vote for vote in votes]
    values = [v for v in values if v is not None]
    if not values:
        return None
    return round(sum(values) / float(len(values)), 1)


def difficulty_for_work(assignment):
    """Средняя сложность ОДНОЙ работы по всем ответившим ученикам."""
    return average_difficulty(
        list(WorkDifficulty.objects.filter(assignment=assignment)))


def difficulty_for_student(student, tutor=None):
    """Средняя сложность по всем работам ОДНОГО ученика."""
    queryset = WorkDifficulty.objects.filter(student=student)
    if tutor is not None:
        queryset = queryset.filter(assignment__author=tutor)
    return average_difficulty(list(queryset))


def difficulty_label(value):
    """«4,3 из 10» или None. ЕДИНСТВЕННАЯ точка форматирования.

    ⚠️ ЗАЧЕМ ФУНКЦИЯ, А НЕ ФИЛЬТР В ШАБЛОНЕ. На обзоре занятия стояло
    `{{ solo_difficulty|stringformat:"s"|cut:"." }}` — попытка убрать точку
    из «7.0». Точку она убирала вместе со смыслом: на экране выходило
    «70» по шкале от 1 до 10. Найдено, как только у индивидуального ученика
    появилась хоть одна оценка (обзор 13.08, п. 29).

    Запятая русская: `floatformat` даёт её только при русской локали, и
    полагаться на локаль ради одного числа не стоит. Нет оценок — None,
    а не ноль: ноль по шкале 1–10 означал бы оценку.
    """
    if value is None:
        return None
    return ('%.1f' % value).replace('.', ',') + ' из 10'


class TutorNote(models.Model):
    """Заметка репетитора об ученике. ВИДНА ТОЛЬКО АВТОРУ.

    ⚠️ «Только автору» здесь — обещание, которое система держит: у группы
    один преподаватель (решение владельца), второго не бывает, и заметка
    физически не попадает ни на один чужой экран. Ученик её не видит и не
    узнаёт о её существовании.

    Одна заметка на пару (репетитор, ученик): это блокнот, а не переписка.
    """

    tutor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='tutor_notes', verbose_name='Репетитор')
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='notes_about_me', verbose_name='Ученик')
    text = models.TextField('Заметка', blank=True)
    updated_at = models.DateTimeField('Изменено', auto_now=True)

    class Meta:
        verbose_name = 'Заметка об ученике'
        verbose_name_plural = 'Заметки об учениках'
        constraints = [
            models.UniqueConstraint(fields=['tutor', 'student'],
                                    name='uniq_note_per_student'),
        ]

    def __str__(self):
        return 'заметка %s об %s' % (self.tutor, self.student)


# ===========================================================================
# Обратная связь беты (04.09.2026, ADR 0076)
# ===========================================================================

class Feedback(models.Model):
    """«Проблема или предложение» — то, что человек написал с экрана.

    ⚠️ ПИШЕТСЯ В БАЗУ И ЧИТАЕТСЯ В АДМИНКЕ. Ни бота, ни почты (решение
    владельца 04.09.2026): бот требует токена, дежурного и своей истории, а
    почта — рассылки, которой у платформы нет. На бете важно НЕ ПОТЕРЯТЬ
    сообщение, а не доставить его за секунду.

    ⚠️ ГОСТЮ МОЖНО. Половина беты — люди, которые ещё не завели аккаунт, и
    именно у них ломается вход. Требовать логин, чтобы пожаловаться на форму
    входа, — верный способ не узнать о поломке.
    """

    class Kind(models.TextChoices):
        PROBLEM = 'problem', 'Проблема'
        IDEA = 'idea', 'Предложение'
        # «Всё ли нравится?» для вернувшегося (18.09.2026, problems/pulse.py).
        PULSE = 'pulse', 'Пульс'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='feedback',
        verbose_name='Кто написал',
        help_text='Пусто — писал гость.')
    kind = models.CharField('Что это', max_length=16, choices=Kind.choices)

    # Ключ экрана: по нему подбирается список вариантов и группируются
    # жалобы. Строкой, а не выбором из списка: набор экранов меняется
    # чаще, чем схема базы, и живёт в `problems/feedback_options.py`.
    page_key = models.CharField('Экран', max_length=32, db_index=True)
    url = models.CharField('Адрес', max_length=500, blank=True)

    choices = models.JSONField('Выбранные варианты', default=list, blank=True)
    other_text = models.TextField('Своими словами', blank=True)
    comment = models.TextField('Комментарий', blank=True)

    # ⚠️ ВТОРАЯ (И ПОСЛЕДНЯЯ) ФАЙЛОВАЯ ВЬЮХА ПРОЕКТА — за этим полем.
    # Отдаётся только staff и только из админки; путь берётся из поля, а не
    # из запроса. Разбор — docs/SECURITY.md, раздел «Пользовательские файлы».
    screenshot = models.ImageField('Снимок экрана', upload_to='feedback/%Y/%m/',
                                   blank=True)
    # Что стало со снимком на стороне браузера: ok — снят; timeout —
    # html2canvas не уложился в 6 с; error — упал; nolib — не загрузился.
    # Без поля пустой снимок в админке не отличить от сбоя (15.09.2026).
    # Строкой без choices: значение присылает клиент, сервер его только режет.
    screenshot_note = models.CharField('Что со снимком', max_length=16, blank=True)

    viewport = models.CharField('Окно', max_length=32, blank=True)
    theme = models.CharField('Тема', max_length=16, blank=True)
    user_agent = models.CharField('Браузер', max_length=300, blank=True)

    created_at = models.DateTimeField('Когда', auto_now_add=True, db_index=True)
    handled = models.BooleanField('Разобрано', default=False, db_index=True)
    note = models.TextField('Пометка для своих', blank=True)

    class Meta:
        verbose_name = 'Обратная связь'
        verbose_name_plural = 'Обратная связь'
        ordering = ['-created_at']

    def __str__(self):
        who = self.user.username if self.user_id else 'гость'
        return '%s, %s, %s' % (self.get_kind_display(), self.page_key, who)

    @property
    def short(self):
        """Первая осмысленная строка — для списка в админке."""
        if self.other_text.strip():
            return self.other_text.strip()[:90]
        if self.choices:
            return '; '.join(str(c) for c in self.choices)[:90]
        return self.comment.strip()[:90] or '—'


class ProblemReport(models.Model):
    """«Плохая задача?» — жалоба на КОНКРЕТНУЮ задачу из каталога или игры.

    ⚠️ ОТДЕЛЬНО ОТ `Feedback`. Та — про экран («поиск не находит»), эта — про
    саму задачу («это не задача», «нет графика»): одну чинят в коде, другую в
    банке задач. Кнопка одинаковая в каталоге и в Wecon Rush, пять причин, без
    снимка экрана (решение владельца 15.09.2026).

    ⚠️ ГОСТЮ МОЖНО — как и у `Feedback`: битую задачу видит любой школьник.

    ⚠️ `game_question_id` — ЧИСЛО, А НЕ ВНЕШНИЙ КЛЮЧ: `game` зависит от
    `problems`, а не наоборот. Задачу игрового вопроса находит сервер и кладёт
    в `problem`; у сгенерированных вопросов задачи нет, и `problem` пуст.
    """

    class Kind(models.TextChoices):
        NOT_PROBLEM = 'not_problem', 'Это вообще не задача'
        NO_QUESTION = 'no_question', 'Непонятно, что нужно найти'
        FIGURE = 'figure', 'Графика или таблицы нет, либо они неправильные'
        DISPLAY = 'display', 'Плохо отображается: формулы, символы, обрывки текста'
        OTHER = 'other', 'Другое'

    class Source(models.TextChoices):
        CATALOG = 'catalog', 'Каталог'
        GAME = 'game', 'Wecon Rush'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='problem_reports',
        verbose_name='Кто написал', help_text='Пусто — писал гость.')
    problem = models.ForeignKey(
        'problems.Problem', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='problem_reports', verbose_name='Задача')
    game_question_id = models.PositiveIntegerField('Вопрос игры', null=True, blank=True)
    source = models.CharField('Откуда', max_length=16, choices=Source.choices)
    kind = models.CharField('Что не так', max_length=16, choices=Kind.choices)
    text = models.TextField('Подробнее', blank=True)   # обязателен при kind=other
    url = models.CharField('Адрес', max_length=500, blank=True)
    user_agent = models.CharField('Браузер', max_length=300, blank=True)
    created_at = models.DateTimeField('Когда', auto_now_add=True, db_index=True)
    handled = models.BooleanField('Разобрано', default=False, db_index=True)
    note = models.TextField('Пометка для своих', blank=True)

    class Meta:
        verbose_name = 'Жалоба на задачу'
        verbose_name_plural = 'Жалобы на задачи'
        ordering = ['-created_at']

    def __str__(self):
        who = self.user.username if self.user_id else 'гость'
        return '%s, %s, %s' % (self.get_kind_display(), self.get_source_display(), who)

    @property
    def short(self):
        """Первые слова жалобы — для списка в админке; без текста — причина."""
        return self.text.strip()[:90] or self.get_kind_display()


class Event(models.Model):
    """Событие беты: экран, клик, время на экране, путь (решение владельца 15.09.2026).

    ⚠️ СЫРЫЕ СОБЫТИЯ В СВОЮ ТАБЛИЦУ, БЕЗ ВНЕШНИХ СЕРВИСОВ: данные остаются у
    нас, разбор — после беты. Согласие участников есть, но из профиля сверх
    `user` и cookie посетителя ничего не пишется, а текст поиска — только
    длиной (`q_len`).

    Пишет `POST /api/track/` (`views_platform.api_track`), шлёт
    `static/track.js`. `page_key` считает сервер по пути — как у `Feedback`.
    """

    ts = models.DateTimeField('Когда', auto_now_add=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='events', verbose_name='Кто', help_text='Пусто — гость.')
    visitor = models.CharField('Посетитель', max_length=40, db_index=True,
                               help_text='Cookie weco_vid: один браузер.')
    session_key = models.CharField('Сессия', max_length=40, blank=True)
    page_key = models.CharField('Экран', max_length=32, db_index=True)
    path = models.CharField('Адрес', max_length=500)
    name = models.CharField('Событие', max_length=48, db_index=True)
    props = models.JSONField('Подробности', default=dict, blank=True)
    duration_ms = models.PositiveIntegerField('Длительность, мс', null=True, blank=True)
    viewport = models.CharField('Окно', max_length=16, blank=True)
    user_agent = models.CharField('Браузер', max_length=200, blank=True)

    class Meta:
        verbose_name = 'Событие беты'
        verbose_name_plural = 'События беты'
        ordering = ['-ts']
        indexes = [models.Index(fields=['name', 'ts']),
                   models.Index(fields=['visitor', 'ts'])]

    def __str__(self):
        return '%s, %s' % (self.name, self.path)


class SearchLog(models.Model):
    """Поисковый запрос каталога и оценка выдачи (18.09.2026, ADR 0117).

    ⚠️ ТЕКСТ ЗАПРОСА — ЗДЕСЬ, А НЕ В `Event`: события пишет клиент, и там
    запрос хранится только длиной. Строку заводит СЕРВЕР при полном рендере
    каталога (`catalog/search_log.py`), со склейкой повторов за 30 с —
    иначе каждое нажатие фильтра под тем же запросом давало бы строку.

    Текст запроса в модель ИИ не уходит; выгрузка — staff-командой
    `search_export`.
    """

    class Rating(models.TextChoices):
        YES = 'yes', 'Да'
        NO = 'no', 'Нет'

    ts = models.DateTimeField('Когда', auto_now_add=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='search_logs', verbose_name='Кто', help_text='Пусто — гость.')
    visitor = models.CharField('Посетитель', max_length=64, blank=True, db_index=True,
                               help_text='Cookie weco_vid: один браузер.')
    session_key = models.CharField('Сессия', max_length=40, blank=True)
    query = models.CharField('Запрос', max_length=300)
    status = models.CharField('Умный поиск', max_length=16, blank=True)
    ms = models.PositiveIntegerField('Думали, мс', null=True, blank=True)
    total = models.PositiveIntegerField('Нашли', default=0)
    degraded = models.BooleanField('Упрощённый режим', default=False)
    top_ids = models.JSONField('Первые выданные задачи', default=list, blank=True)
    rating = models.CharField('Оценка', max_length=4, blank=True,
                              choices=Rating.choices)
    rated_at = models.DateTimeField('Когда оценил', null=True, blank=True)
    rating_text = models.CharField('Что не так', max_length=300, blank=True)

    class Meta:
        verbose_name = 'Поисковый запрос'
        verbose_name_plural = 'Поисковые запросы'
        ordering = ['-ts']
        indexes = [models.Index(fields=['visitor', 'ts'])]

    def __str__(self):
        return self.query


class SignupSource(models.Model):
    """Откуда пришёл человек, заведший аккаунт: первая UTM-метка (ADR 0133).

    Строка на КАЖДУЮ регистрацию, даже без метки: тогда метки пусты, а вид
    регистрации заполнен — иначе «сколько пришло без метки» не посчитать.
    Пишет `problems.signup_source.record_signup`, метку до регистрации держит
    подписанная кука (`FirstTouchMiddleware`, 90 дней).

    ⚠️ МЕТКА ПЕРВАЯ, А НЕ ПОСЛЕДНЯЯ: первое касание не перезаписывается,
    последнее знает Метрика. ⚠️ Значения — строки из чужой ссылки, обрезаны
    до 100 символов и на страницы сайта не выводятся; читает их только
    админка.

    ⚠️ `user` — CASCADE: удалили аккаунт — источник уходит вместе с ним.
    """

    class Kind(models.TextChoices):
        TEACHER = 'teacher', 'Преподаватель'
        STUDENT = 'student', 'Ученик сам'
        INVITED = 'invited', 'Ученик по приглашению'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='signup_source', verbose_name='Кто')
    signup_kind = models.CharField('Вид регистрации', max_length=8,
                                   choices=Kind.choices)
    utm_source = models.CharField('utm_source', max_length=100, blank=True)
    utm_medium = models.CharField('utm_medium', max_length=100, blank=True)
    utm_campaign = models.CharField('utm_campaign', max_length=100, blank=True)
    utm_content = models.CharField('utm_content', max_length=100, blank=True)
    utm_term = models.CharField('utm_term', max_length=100, blank=True)
    landing_path = models.CharField('Посадочная страница', max_length=100, blank=True)
    referrer = models.CharField('Откуда перешёл (Referer)', max_length=100, blank=True)
    first_seen_at = models.DateTimeField(
        'Первый заход с меткой', null=True, blank=True,
        help_text='Пусто — метки не было.')
    created_at = models.DateTimeField('Зарегистрирован', auto_now_add=True,
                                      db_index=True)

    class Meta:
        verbose_name = 'Источник регистрации'
        verbose_name_plural = 'Источники регистраций'
        ordering = ['-created_at']

    def __str__(self):
        return '%s, %s' % (self.get_signup_kind_display(),
                            self.utm_source or 'без метки')


# ===========================================================================
# Чат на странице задачи: вложения и полный журнал реплик (15.09.2026)
# ===========================================================================

class ChatAttachment(models.Model):
    """Фото или PDF решения, приложенное к реплике чата на странице задачи.

    ⚠️ ФАЙЛ НИКОМУ НЕ ОТДАЁТСЯ НАРУЖУ: `/media/` закрыт на всех слоях
    (docs/SECURITY.md). Смотрит его только сотрудник — файловой вьюхой внутри
    админки `ChatTurnAdmin`, тем же механизмом, что снимок экрана обратной связи.

    `pages_json` — пути картинок, которые уйдут в модель зрения (не больше
    пяти): страницы PDF в PNG шириной 1 400 px, картинка больше 1 600 px —
    уменьшенным JPEG, картинка меньше — сам файл. Считаются один раз при
    загрузке, а не на каждой реплике.

    ⚠️ `user` — CASCADE: фото и переписка школьника уходят вместе с его
    аккаунтом.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='chat_attachments', verbose_name='Кто')
    problem = models.ForeignKey(
        'problems.Problem', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='chat_attachments', verbose_name='Задача')
    file = models.FileField('Файл', upload_to='chat/%Y/%m/')
    mime = models.CharField('Тип', max_length=40)
    size = models.PositiveIntegerField('Размер, байт', default=0)
    pages = models.PositiveSmallIntegerField('Картинок в модель', default=0)
    pages_json = models.JSONField('Картинки для модели', default=list, blank=True)
    # Имя с устройства ученика — ТОЛЬКО для подписи в пузыре и истории
    # (18.09.2026). В хранилище файл лежит под нашим uuid-именем.
    name = models.CharField('Имя файла у ученика', max_length=80, blank=True)
    # Разговор помощника, в который загружена страница (22.12.2026): по нему она доступна дальше
    # в этом же разговоре и ни в каком другом. У вложений старого чата пусто.
    thread = models.UUIDField('Разговор', null=True, blank=True, db_index=True)
    created_at = models.DateTimeField('Когда', auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Вложение чата'
        verbose_name_plural = 'Вложения чата'
        ordering = ['-created_at']

    def __str__(self):
        return '%s, %s' % (self.mime, self.file.name)


class ChatTurn(models.Model):
    """Одна реплика чата на странице задачи — полный журнал беты.

    ⚠️ ADR 0080 ХРАНЕНИЕ ПЕРЕПИСКИ ОТВЕРГАЛ; решение владельца 15.09.2026 его
    пересматривает: цель беты — понять, подходит ли модель ученикам (почерк,
    плохие фото, графики), а без журнала этого не узнать. Пишется КАЖДАЯ
    реплика — и с ответом, и с ошибкой поставщика или отказом по лимиту.
    История для модели по-прежнему приходит от клиента: журнал модель не читает.

    `vision_*` — шаг зрения: расшифровка фото моделью зрения и её токены;
    `input_tokens`/`output_tokens` — шаг разговора; `cost_usd` — оба шага
    (из кэша ответов — ноль: второй раз за это не платили).
    """

    class Mode(models.TextChoices):
        FREE = 'free', 'Вопрос'
        THEORY = 'theory', 'Объясни теорию'
        METHOD = 'method', 'Как решать'
        CHECK = 'check', 'Проверь моё решение'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='chat_turns', verbose_name='Кто')
    problem = models.ForeignKey(
        'problems.Problem', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='chat_turns', verbose_name='Задача')
    thread = models.UUIDField('Разговор', null=True, blank=True, db_index=True,
                              help_text='Генерирует страница при загрузке: вкладка — разговор.')
    mode = models.CharField('Режим', max_length=10, choices=Mode.choices,
                            default=Mode.FREE)
    user_text = models.TextField('Реплика ученика', blank=True)
    attachment = models.ForeignKey(
        ChatAttachment, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='turns', verbose_name='Вложение')
    # До трёх файлов к реплике (18.09.2026). Старое `attachment` оставлено:
    # журнал беты до этой даты читается по нему; новое — первое вложение.
    attachments = models.ManyToManyField(
        ChatAttachment, blank=True, related_name='turns_all',
        verbose_name='Вложения')
    vision_text = models.TextField('Расшифровка фото', blank=True)
    vision_input_tokens = models.PositiveIntegerField('Зрение: вход', default=0)
    vision_output_tokens = models.PositiveIntegerField('Зрение: выход', default=0)
    reply = models.TextField('Ответ помощника', blank=True)
    # Цитата, с которой ушла реплика (24.09.2026): выделенный фрагмент
    # условия или ответа помощника — «Ответить». Хранится, чтобы после
    # перезагрузки пузырь ученика показывал её так же, как при отправке.
    quote = models.TextField('Цитата', blank=True, default='')
    quote_source = models.CharField('Откуда цитата', max_length=10, blank=True, default='')
    provider = models.CharField('Поставщик', max_length=20, blank=True)
    model = models.CharField('Модель', max_length=80, blank=True)
    input_tokens = models.PositiveIntegerField('Вход', default=0)
    output_tokens = models.PositiveIntegerField('Выход', default=0)
    cost_usd = models.DecimalField('Стоимость, $', max_digits=10,
                                   decimal_places=6, default=0)
    latency_ms = models.PositiveIntegerField('Время ответа, мс', default=0)
    error = models.CharField('Ошибка', max_length=500, blank=True)
    created_at = models.DateTimeField('Когда', auto_now_add=True, db_index=True)
    # ── Единый помощник (catalog/assistant, флаг WECO_ASSISTANT, 20.12.2026) ──
    # Ключ реплики от клиента: повтор после таймаута отдаёт ту же реплику,
    # а не второй платный вызов (одна доставка).
    client_uuid = models.UUIDField('Ключ реплики клиента', null=True, blank=True)
    # Где задан вопрос: `home` — общий помощник, `card` — карточка задачи.
    # db_default у четырёх полей: при откате кода без отката 0090 старый код
    # пишет реплики без этих колонок, и база подставляет пустое значение.
    surface = models.CharField('Вход', max_length=8, blank=True, default='', db_default='')
    # Режим, который ВЫБРАЛ СЕРВЕР (hint, explain, solve, check, lore…), —
    # не то, что прислал клиент. В `mode` для совместимости остаётся старое.
    effective_mode = models.CharField('Режим сервера', max_length=12, blank=True,
                                      default='', db_default='')
    # Версия условия, по которой шёл разговор (`assistant.context.revision`):
    # учебная ветка = беседа + задача + версия; повтор по ключу сверяет её.
    revision = models.CharField('Версия условия', max_length=12, blank=True, default='',
                                db_default='')
    # Всё, что сервер доставил вместе с текстом (действия, источники, пометки,
    # уточнение): повтор по ключу отдаёт тот же конверт, а не одну строку.
    envelope = models.JSONField('Конверт ответа', default=dict, blank=True, db_default={})
    # Ученик изменил эту реплику или повторил её: на экране и в памяти разговора вместо неё новая,
    # а строка остаётся в журнале (22.12.2026).
    replaced = models.BooleanField('Заменена', default=False, db_default=False)
    # «Полезно» или «Не то» под ответом.
    rating = models.CharField('Оценка ученика', max_length=4, blank=True, default='', db_default='',
                              choices=[('up', 'Полезно'), ('down', 'Не то')])
    # Что именно хорошо или плохо, словами: пишут вместе с оценкой, в модель не уходит.
    rating_text = models.CharField('Комментарий к оценке', max_length=500, blank=True, default='', db_default='')

    class Meta:
        verbose_name = 'Реплика чата'
        verbose_name_plural = 'Реплики чата'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['thread', 'created_at'])]
        constraints = [models.UniqueConstraint(
            fields=['user', 'client_uuid'], condition=models.Q(client_uuid__isnull=False),
            name='chatturn_user_client_uuid_uniq')]

    def __str__(self):
        return '%s, %s' % (self.get_mode_display(), self.user_text[:60])


class AssistantReservation(models.Model):
    """Резерв денег под один вызов единого помощника (ADR 0182, 20.12.2026).

    Месячный потолок пилота (`ASSISTANT_MONTH_CAP_RUB`) сверяется ДО вызова:
    потрачено по журналу расхода + открытые резервы + верхняя оценка этого
    вызова. Резерв закрывается после вызова с известным исходом — тогда
    фактический расход уже лежит в `AiUsageLog`. Обрыв после отправки
    (списание неизвестно) оставляет резерв открытым до сверки
    (`unsettled`): деньги удержаны, пока человек не сверит их с поставщиком.
    Две вкладки на остатке денег не пробивают потолок: резерв под блокировкой.
    """

    created_at = models.DateTimeField('Когда', auto_now_add=True, db_index=True)
    reserved_usd = models.DecimalField('Резерв, $', max_digits=10, decimal_places=6)
    closed = models.BooleanField('Закрыт', default=False, db_index=True)
    unsettled = models.BooleanField('Ждёт сверки', default=False)
    turn = models.ForeignKey(ChatTurn, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+')

    class Meta:
        verbose_name = 'Резерв помощника'
        verbose_name_plural = 'Резервы помощника'

    def __str__(self):
        return '$%s%s' % (self.reserved_usd, ' (закрыт)' if self.closed else '')


class AssistantThread(models.Model):
    """Разговор единого помощника в списке истории ученика (20.12.2026).

    Реплики живут в `ChatTurn` с тем же `thread`; здесь только то, что нужно
    списку: заголовок, закрепление, привязанная задача и время. Удаление мягкое
    (`deleted_at`): тред пропадает из списка и чтения, а текст реплик пока
    остаётся в журнале беты (`ChatTurn`), как и раньше.
    """

    class Surface(models.TextChoices):
        HOME = 'home', 'Главная'
        CARD = 'card', 'Карточка задачи'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='assistant_threads', verbose_name='Кто')
    thread = models.UUIDField('Разговор')
    title = models.CharField('Заголовок', max_length=120, blank=True, default='')
    title_auto = models.BooleanField('Заголовок по первой реплике', default=True)
    pinned = models.BooleanField('Закреплён', default=False)
    deleted_at = models.DateTimeField('Удалён', null=True, blank=True)
    problem = models.ForeignKey('problems.Problem', on_delete=models.SET_NULL, null=True,
                                blank=True, related_name='+', verbose_name='Задача')
    surface = models.CharField('Вход', max_length=8, choices=Surface.choices,
                               default=Surface.HOME)
    # О чём разговор: подпись в списке («Подборка», «Олимпиады»). Ставит сервер по ответам.
    kind = models.CharField('О чём', max_length=10, blank=True, default='', db_default='')
    created_at = models.DateTimeField('Создан', auto_now_add=True)
    updated_at = models.DateTimeField('Обновлён', default=timezone.now)

    class Meta:
        verbose_name = 'Разговор помощника'
        verbose_name_plural = 'Разговоры помощника'
        indexes = [models.Index(fields=['user', 'updated_at'])]
        constraints = [models.UniqueConstraint(fields=['user', 'thread'],
                                               name='assistantthread_user_thread_uniq')]

    def __str__(self):
        return self.title or str(self.thread)


class AssistantNote(models.Model):
    """Что помощник запомнил об ученике из его же слов (28.12.2026, ADR 0185).

    Одна строка это одна короткая заметка об учёбе: класс, к чему готовится, что
    даётся трудно, как удобнее объяснять. Это НЕ поля профиля: заметку пишет
    помощник со слов ученика в разговоре, ученик видит её и может стереть.
    Правила записи и чтения только в `catalog/assistant/memory.py`.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='assistant_notes', verbose_name='О ком')
    text = models.CharField('Заметка', max_length=200)
    turn = models.ForeignKey('problems.ChatTurn', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Из какой реплики')
    created_at = models.DateTimeField('Когда', auto_now_add=True)

    class Meta:
        verbose_name = 'Заметка помощника об ученике'
        verbose_name_plural = 'Заметки помощника об ученике'
        indexes = [models.Index(fields=['user', 'created_at'])]

    def __str__(self):
        return self.text
