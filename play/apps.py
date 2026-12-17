from django.apps import AppConfig


class PlayConfig(AppConfig):
    """Мини-апп Weconomics: короткие форматы под телефон и Telegram.

    Свои модели приложению заводить нельзя (CLAUDE.md: модели только в
    `problems`), поэтому всё, что нужно хранить, лежит в `problems/models_play.py`.
    """
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'play'
    verbose_name = 'Мини-апп'
