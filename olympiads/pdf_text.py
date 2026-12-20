"""Текст исходных PDF комплектов олимпиад (добивка 31.10, Д8): судья разбора.

Текст достаётся `pdftotext -layout` (poppler) — постранично и целиком — и
кэшируется рядом с файлами (`media/olympiads_text_cache/`, в git не попадает).
Позиция комплекта знает свои страницы: `pages.source_pages` —
«<слаг>/sources/<событие>/<файл>.pdf#p4»; файл ищется среди
`OlympiadVariantFile` того же комплекта по имени.

⚠️ Нет pdftotext или файла — пустой текст, не ошибка: разбор такой позиции
просто не снимает пометку (судьи нет — пометка остаётся).
"""
import hashlib
import os
import re
import shutil
import subprocess

from django.conf import settings

CACHE = 'olympiads_text_cache'
_memory = {}


def _cache_path(path, page):
    digest = hashlib.sha1(path.encode(), usedforsecurity=False).hexdigest()[:16]
    return os.path.join(settings.MEDIA_ROOT, CACHE, '{}_{}.txt'.format(digest, page or 'all'))


def text(path, page=None):
    """Текст PDF (страница `page`, с 1) или '' (нет файла, нет pdftotext, не PDF)."""
    key = (path, page)
    if key in _memory:
        return _memory[key]
    cached = _cache_path(path, page)
    if os.path.exists(cached):
        with open(cached, encoding='utf-8') as fh:
            _memory[key] = fh.read()
        return _memory[key]
    out = ''
    if os.path.exists(path) and shutil.which('pdftotext'):
        args = ['pdftotext', '-layout', '-enc', 'UTF-8']
        if page:
            args += ['-f', str(page), '-l', str(page)]
        try:
            out = subprocess.run(args + [path, '-'], capture_output=True, timeout=60,
                                 check=False).stdout.decode('utf-8', 'replace')
        except (OSError, subprocess.SubprocessError):
            out = ''
        os.makedirs(os.path.dirname(cached), exist_ok=True)
        with open(cached, 'w', encoding='utf-8') as fh:
            fh.write(out)
    _memory[key] = out
    return out


def variant_files(variant):
    """{имя файла пакета: абсолютный путь} у файлов комплекта, лежащих в хранилище."""
    found = {}
    for f in variant.files.all():
        if f.file:
            found[os.path.basename(f.file.name)] = os.path.join(settings.MEDIA_ROOT, f.file.name)
    return found


_PAGE = re.compile(r'#p(\d+)$')


def item_pages(item, key='source_pages'):
    """[(путь, страница)] страниц позиции: условия (`source_pages`), решения, критерии."""
    files = variant_files(item.variant)
    pages = []
    for ref in (item.pages or {}).get(key) or []:
        m = _PAGE.search(ref)
        name = os.path.basename(_PAGE.sub('', ref))
        if name in files:
            pages.append((files[name], int(m.group(1)) if m else None))
    return pages


def item_text(item, key='source_pages'):
    """Склеенный текст страниц позиции (или целых файлов, если страниц нет)."""
    pages = item_pages(item, key)
    if not pages and key == 'source_pages':
        files = variant_files(item.variant)
        pages = [(files[os.path.basename(n)], None)
                 for n in (item.pages or {}).get('source_file') or []
                 if os.path.basename(n) in files]
    return '\n'.join(text(path, page) for path, page in pages)


def kind_files(variant, *kinds):
    """Пути файлов комплекта нужного вида («ответы», «решения»…), по порядку."""
    files = []
    for f in variant.files.all().order_by('order', 'id'):
        if f.file and any(k in (f.kind or '') for k in kinds):
            files.append(os.path.join(settings.MEDIA_ROOT, f.file.name))
    return files
