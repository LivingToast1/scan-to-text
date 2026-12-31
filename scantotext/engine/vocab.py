"""Word lists and library word counts shipped with the program."""

import gzip, json, os
from functools import lru_cache

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')


@lru_cache(None)
def words(n):
    with gzip.open(os.path.join(DATA, n + '.words.gz'), 'rt', encoding='utf8') as f:
        return f.read().split('\n')


@lru_cache(None)
def counts():
    """form -> [times seen, books it was seen in], from 300 older theological and reference books"""
    with gzip.open(os.path.join(DATA, 'counts.json.gz'), 'rt', encoding='utf8') as f:
        return json.load(f)


@lru_cache(None)
def common():
    return frozenset(w for w, v in counts().items() if v[0] >= 60 and len(w) > 2 and w.isalpha()) | frozenset(
        w for w in words('english') if len(w) > 2
    )
