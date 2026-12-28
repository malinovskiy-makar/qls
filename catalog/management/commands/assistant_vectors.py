"""Векторы карточек базы знаний и кусков учебников: `vectors.npy` и `vectors.json` в папке знаний.

Запускать там, где есть модель BGE-M3 (рабочий компьютер), потом положить оба файла на сервер рядом с карточками.
Считает только новое: у прежних карточек вектор берётся из старого файла. Базу и сеть не трогает.

    manage.py assistant_vectors --dir C:/…/knowledge
"""
import json
import os

import numpy as np
from django.core.management.base import BaseCommand
from django.test.utils import override_settings

from catalog.assistant import evidence, library, meaning
from problems.embedding_config import EMBEDDING_DIM, EMBEDDING_MAX_SEQ_LENGTH, EMBEDDING_MODEL_BUILD, EMBEDDING_MODEL_NAME

KINDS = ('method', 'formula', 'book')


def encoder():
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(EMBEDDING_MODEL_NAME, device='cpu')
    model.max_seq_length = EMBEDDING_MAX_SEQ_LENGTH
    return lambda texts: model.encode(texts, batch_size=8, show_progress_bar=False)


class Command(BaseCommand):
    help = 'Посчитать векторы базы знаний помощника'

    def add_arguments(self, parser):
        parser.add_argument('--dir', required=True)

    def handle(self, *args, **options):
        folder = options['dir']
        with override_settings(ASSISTANT_KNOWLEDGE_DIR=folder):
            old, texts = meaning._cards(), {}
            for kind in KINDS:
                for card in evidence._jsonl(library._FILES[kind]):
                    text = meaning.text_of(kind, card)
                    if text and card.get('mode') != 'disabled':
                        texts[(kind, meaning.mark(text))] = text
        fresh = [key for key in texts if key not in old]
        rows = {key: old[key] for key in texts if key in old}
        encode = encoder() if fresh else None
        for start in range(0, len(fresh), 32):
            part = fresh[start:start + 32]
            rows.update(zip(part, np.asarray(encode([texts[k] for k in part]), dtype=np.float32)))
            self.stdout.write('посчитано %d из %d' % (min(start + 32, len(fresh)), len(fresh)))
        keys = list(texts)
        matrix = meaning.unit(np.stack([rows[k] for k in keys])) if keys else np.empty((0, EMBEDDING_DIM), np.float32)
        # Через временные имена: оборванная запись не должна оставить пару из разных прогонов.
        with open(os.path.join(folder, 'vectors.tmp'), 'wb') as fh:
            np.save(fh, matrix.astype(np.float16), allow_pickle=False)
        with open(os.path.join(folder, 'vectors.json.tmp'), 'w', encoding='utf-8') as fh:
            json.dump({'build': EMBEDDING_MODEL_BUILD, 'keys': keys}, fh)
        os.replace(os.path.join(folder, 'vectors.tmp'), os.path.join(folder, 'vectors.npy'))
        os.replace(os.path.join(folder, 'vectors.json.tmp'), os.path.join(folder, 'vectors.json'))
        self.stdout.write('карточек %d, новых %d' % (len(keys), len(fresh)))
