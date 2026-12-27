"""Проверки настроек каталога: печатаются перед каждой командой manage.py."""
from django.conf import settings
from django.core.checks import Warning, register


@register()
def assistant_knowledge(app_configs, **kwargs):
    """Папка знаний задана, а поиск по ней выключен: помощник молча отвечал без базы, и замеры шли без неё."""
    if settings.ASSISTANT_KNOWLEDGE_DIR and not settings.ASSISTANT_RETRIEVAL:
        return [Warning('ASSISTANT_KNOWLEDGE_DIR задана, а ASSISTANT_RETRIEVAL выключен: помощник отвечает без базы знаний.',
                        hint='Поставь ASSISTANT_RETRIEVAL=1 или убери ASSISTANT_KNOWLEDGE_DIR.', id='catalog.W001')]
    return []
