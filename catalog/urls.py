from django.urls import path

from . import chat_files, views, views_assistant, views_assistant_files, views_assistant_threads

app_name = 'catalog'

urlpatterns = [
    path('',                                    views.problem_list,       name='problem_list'),
    path('random/',                             views.random_problem,     name='random_problem'),
    path('problem/<int:pk>/',                   views.problem_detail,     name='problem_detail'),
    # Сгенерированные системой картинки (TikZ -> SVG). Отдаются ТОЛЬКО
    # по первичному ключу ProblemFigure — адрес никогда не берётся из
    # текста задачи (см. problems/figures.py).
    path('figure/<int:pk>.svg',                 views.problem_figure_svg, name='problem_figure_svg'),
    # Публичный API для модального окна
    path('api/problem/<int:pk>/',               views.catalog_api_problem, name='api_problem'),
    # Поиск для доски `/board/`: короткие строки, только видимое (docs/BOARD.md).
    path('api/board-ask/',                      views.api_board_ask,      name='api_board_ask'),
    path('api/board-labels/',                   views.api_board_labels,   name='api_board_labels'),
    path('api/board-homework/',                 views.catalog_api_board_homework, name='api_board_homework'),
    path('api/board-search/',                   views.catalog_api_board_search, name='api_board_search'),
    # Подсказки тегов для поля фильтра: тегов 552, списком их не показать.
    path('api/tags/',                           views.api_tags,           name='api_tags'),
    # Живое состояние фильтров: числа по вариантам, чипы и список одним
    # ответом — окно «Все фильтры» обновляет выдачу, не закрываясь.
    path('api/filter-state/',                   views.api_filter_state,   name='api_filter_state'),
    # Попытка решения на странице задачи → проверка ИИ (только вход, ADR 0079).
    path('api/attempt/',                        views.api_attempt,        name='api_attempt'),
    path('api/attempt-file/',                   views.api_attempt_file,   name='api_attempt_file'),
    # Чат по задаче — одна реплика, история на клиенте (ADR 0080).
    # Единый помощник (ADR 0182): реплика с главной и привязка к задаче. Флаг выключен — 404.
    path('api/assistant/turn/',                 views_assistant.api_assistant_turn, name='assistant_turn'),
    path('api/assistant/stream/',               views_assistant.api_assistant_stream, name='assistant_stream'),
    path('api/assistant/stop/',                 views_assistant.api_assistant_stop, name='assistant_stop'),
    path('api/assistant/context/',              views_assistant.api_assistant_context, name='assistant_context'),
    path('api/assistant/source-check/',         views_assistant.api_source_check, name='assistant_source_check'),
    path('api/assistant/fragment/read/',        views_assistant.api_fragment_read, name='assistant_fragment_read'),
    path('api/assistant/fragment/check/',       views_assistant.api_fragment_check, name='assistant_fragment_check'),
    path('api/assistant/threads/',              views_assistant_threads.api_threads, name='assistant_threads'),
    path('api/assistant/threads/<str:thread_id>/', views_assistant_threads.api_thread, name='assistant_thread'),
    path('api/assistant/files/',                views_assistant_files.api_files, name='assistant_files'),
    path('api/assistant/files/link/',           views_assistant_files.api_photo_link, name='assistant_photo_link'),
    path('api/assistant/files/<int:pk>/delete/', views_assistant_files.api_file_delete, name='assistant_file_delete'),
    path('api/assistant/rate/',                 views_assistant_files.api_rate, name='assistant_rate'),
    path('api/assistant/memory/',               views_assistant_threads.api_memory, name='assistant_memory'),
    path('api/assistant/quota/',                views_assistant_threads.api_quota, name='assistant_quota'),
    path('api/chat/',                           views.api_chat,           name='api_chat'),
    # Фото или PDF решения к реплике чата: только вход, 10 файлов в сутки.
    path('api/chat/upload/',                    views.api_chat_upload,    name='api_chat_upload'),
    # Ленты «Стола»: «Похожие» и «Мои ★» (строки одним партиалом).
    path('api/rail/similar/<int:problem_id>/',  views.api_rail_similar,   name='api_rail_similar'),
    path('api/rail/saved/',                     views.api_rail_saved,     name='api_rail_saved'),
    # «Как прошло?» и следы помощи (каталог «Стол», ADR 0119).
    path('api/progress/<int:problem_id>/',      views.api_progress,       name='api_progress'),
    # «Решить заново»: чистит экран ученика, статистика та же (ADR 0130).
    path('api/progress/<int:problem_id>/reset/', views.api_progress_reset, name='api_progress_reset'),
    # Решение и ответ к пункту — только вошедшему, POST (ADR 0129).
    path('api/solution/<int:problem_id>/',      views.api_solution,       name='api_solution'),
    path('api/chat/history/<int:problem_id>/',  views.api_chat_history,   name='api_chat_history'),
    # Третья файловая вьюха: только владельцу или сотруднику (ADR 0118).
    path('chat/attachment/<int:pk>/',            chat_files.chat_attachment, name='chat_attachment'),
    # Подсказки уровнями: n с единицы, за пределом 404 (этап 6).
    path('api/hint/<int:problem_id>/<int:n>/',  views.api_hint,           name='api_hint'),
    # Тест как игра (этап 7): всё-или-ничего, попытки в сессии.
    path('api/test-check/<int:problem_id>/',    views.api_test_check,     name='api_test_check'),
    path('api/test-reveal/<int:problem_id>/',   views.api_test_reveal,    name='api_test_reveal'),

    # ⚠️ ОТДЕЛЬНОГО ЭКРАНА УМНОГО ПОИСКА БОЛЬШЕ НЕТ (решение владельца
    # 01.09.2026): он слился с каталогом, поиск там один и всегда по
    # смыслу. Адрес оставлен ПОСТОЯННЫМ редиректом — по нему ходят
    # закладки и поисковые системы, а маршрут ещё зовут по имени
    # `catalog:smart_search` старые ссылки в шаблонах и тестах.
    path('smart-search/',                         views.smart_search,       name='smart_search'),

    # Карта тем и тегов — трёхмерный граф корпуса.
    # Пока живёт отдельной страницей; позже станет всплывающим окном-фильтром
    # в переработанном поиске+каталоге (карточка идеи в Notion).
    path('map/',                                views.topic_map,          name='topic_map'),
    path('map/data.json',                       views.topic_map_data,     name='topic_map_data'),
    # Стенд предпросмотра карты для чужого экрана. Не в навигации: он нужен
    # приёмке встраиваемого режима, а не человеку в каталоге.
    path('map/preview-demo/',                   views.topic_map_preview_demo,
         name='topic_map_preview_demo'),

    # Конструктор подборок (Этап Б1)
    path('collection/new/',                     views.collection_new,     name='collection_new'),
    path('collection/from-basket/',             views.collection_from_basket, name='collection_from_basket'),
    path('collection/<str:token>/',             views.collection_detail,  name='collection_detail'),
    path('collection/<str:token>/add/',         views.collection_add,     name='collection_add'),
    path('collection/<str:token>/remove/',      views.collection_remove,  name='collection_remove'),
    path('collection/<str:token>/reorder/',     views.collection_reorder,      name='collection_reorder'),
    path('collection/<str:token>/export/',      views.collection_export,        name='collection_export'),
    path('collection/<str:token>/download/pdf/', views.collection_download_pdf,  name='collection_download_pdf'),
    path('collection/<str:token>/download/tex/', views.collection_download_tex,  name='collection_download_tex'),
]
