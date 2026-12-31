"""Local, evidence-backed reconciliation of two readings of the same scan."""

import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher


def norm(text):
    return re.sub(r'[^\w]', '', unicodedata.normalize('NFKC', text).casefold())


def tokens(page):
    return [w for tag, lines in page if tag == 'body' for _, line in lines for w in line if norm(w[0])]


def restore_words(page, alternate, refs):
    """Restore short fragments only within unique context supported by independent texts."""
    from .correct import inlex, isrom

    if len(refs) < 2 or any([tag for tag, _ in pg if tag != 'margin'] != ['body']
                            for pg in (page, alternate)):
        return []
    def locations(pg):
        return [(index, key[0]) for index, (tag, key, w) in enumerate(
            (tag, key, w) for tag, lines in pg for key, line in lines for w in line if norm(w[0]))
                if tag == 'body']
    left, right = locations(page), locations(alternate)
    old, new = tokens(page), tokens(alternate)
    a, b = ([norm(w[0]) for w in line] for line in (old, new))
    anchors = Counter(zip(b, b[1:], b[2:]))
    changes = []
    for op, i, j, k, end in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != 'replace' or j != i+1 or end != k+1 or not (0 < i < len(a)-1 and 0 < k < len(b)-1):
            continue
        x, y = a[i], b[k]
        if any(len({loc[z][1] for z in range(pos-1, pos+2)}) != 1 or
               loc[pos+1][0]-loc[pos-1][0] != 2 for loc,pos in ((left,i),(right,k))):
            continue
        if isrom(x) or isrom(y) or inlex(x) or not inlex(y) or old[i][1] >= 95 or new[k][1] < 80:
            continue
        if re.search(r"[-‐‑‒–—'’\u00ad]", old[i][0] + new[k][0]):
            continue
        if not (x.isascii() and y.isascii() and x.isalpha() and y.isalpha() and len(y) >= 4):
            continue
        if not (len(x) >= 2 and (y.endswith(x) or y.startswith(x) or
                (len(x) >= 4 and SequenceMatcher(None, x, y).ratio() >= 0.75))):
            continue
        before, after = tuple(a[i-1:i+2]), tuple(b[k-1:k+2])
        if before[::2] != after[::2] or anchors[after] != 1 or any(before in ref for ref in refs):
            continue
        support = [ref for ref in refs if after in ref]
        if not support or not any(ref != support[0] for ref in support[1:]):
            continue
        match = re.fullmatch(r'(\W*)([A-Za-z]+)(\W*)', old[i][0])
        replacement = new[k][0].strip('.,:;!?()[]“”‘’"')
        if not match or not replacement.isascii() or not replacement.isalpha():
            continue
        if len(x) >= len(y) and (not match[2].islower() or not replacement.islower()):
            continue
        text = match[1] + replacement + match[3]
        changes.append((left[i][0], old[i][0], text))
        old[i][0] = text
    return changes


def split_rows(lines):
    """Keep runs of dot-led or numeric rows distinct from adjacent prose."""
    marked = []
    explicit = set()
    for i, (key, line) in enumerate(lines):
        if len(key) > 1 and isinstance(key[1], int) and key[1] < 0:
            explicit.add(i)
        text = ' '.join(w[0] for w in line)
        if re.search(r'[.·…_]{4,}', text) or len(re.findall(r'(?<!\w)\d[\d,]*\b', text)) >= 3 and (
            len(text.split()) <= 9 and re.search(r'\b\d{1,3}(?:,\d{3})+\b', text)
        ):
            marked.append(i)
    rows = set()
    for a, c in zip(marked, marked[2:]):
        if c-a <= 5 and all(lines[j][0][0] == lines[a][0][0] for j in range(a+1,c+1)):
            rows.update(range(a, c+1))
    return rows | explicit


def bands(page):
    """Separate table rows for presentation without changing OCR words or coordinates."""
    for tag, lines in page:
        rows = split_rows(lines) if tag == 'body' else set()
        start = 0
        for i in sorted(rows):
            if i > start:
                yield tag, lines[start:i]
            yield 'row', [lines[i]]
            start = i+1
        if start < len(lines) or not rows:
            yield tag, lines[start:]
