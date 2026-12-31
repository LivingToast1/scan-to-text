"""Check the existing text against a low-resolution reading of the visible page."""

import re
import unicodedata
from difflib import SequenceMatcher

from .engine.mkpdf import clean
from .engine.ocrlib import tess


def tokens(text):
    return re.findall(r'\w+', unicodedata.normalize('NFKC', text).casefold())


def read_layer(tp):
    """PDFium may mark a line-end hyphen with U+0002. Never strip arbitrary controls."""
    text = tp.get_text_bounded(errors='strict')
    if '\x02' not in text:
        return text
    import pypdfium2.raw as raw
    from .engine.correct import D

    def join(m):
        left, right = m.groups()
        index = m.end(1)
        if (
            raw.FPDFText_GetUnicode(tp, index) == 2
            and raw.FPDFText_IsHyphen(tp, index) == 1
            and (left + right).lower() in D
            and not (left.lower() in D and right in D)
        ):
            return left + right
        return m[0]

    return re.sub(r'\b([A-Za-z]+)\x02([a-z]+)\b', join, text)


def extract(src, p, lang):
    if not src.pdf:
        return None
    try:
        with src.lock:
            page = src.pdf[p - 1]
            try:
                tp = page.get_textpage()
                try:
                    text = read_layer(tp)
                finally:
                    tp.close()
            finally:
                page.close()
        lines = [' '.join(l.split()) for l in text.splitlines() if l.strip()]
        body = ' '.join(lines)
        if not body or len(body) > 18000 or clean(body) != body or re.search(r'[�□\x00]', body):
            return None
        a = tokens(body)
        if not a or sum(map(len, a)) < len(body) * 0.50:
            return None
        sample = tess(src.render(p, 180), lang, 3, 180)
        b = tokens(' '.join(w[0] for _, line in sample for w in line))
        if not b or min(len(a), len(b)) < 0.78 * max(len(a), len(b)):
            return None
        score = SequenceMatcher(None, a, b, autojunk=False).ratio()
        if score < (0.90 if len(a) >= 15 else 1):
            return None
        # These are not image boxes. Keep them out of the crop-based correction passes.
        rows = [((0, i, 0), [[word, 0, 0, 0, 0, 0] for word in line.split()]) for i, line in enumerate(lines)]
        return [('layer', rows)], {'layer_agreement': round(score, 5)}
    except Exception:
        # A broken character map must not prevent a normal conversion.
        return None


def _matches(actual, expected):
    def normalized(s):
        return ' '.join(unicodedata.normalize('NFC', s).split())

    actual, expected = normalized(actual), normalized(expected)
    if actual == expected:
        return True
    # Consume every source character. Only an additional layout mark directly
    # before a mirrored glyph may be skipped, never a mark in the source.
    j = 0
    for c in expected:
        if unicodedata.mirrored(c) and actual[j:j+1] == '\u200e':
            j += 1
        if actual[j:j+1] != c:
            return False
        j += 1
    return j == len(actual)


def verify(result, filename):
    """Compare the complete word stream, including punctuation, ignoring layout whitespace."""
    import pypdfium2 as pdf

    from .export import page_text

    checked = []
    doc = pdf.PdfDocument(filename)
    try:
        if len(doc) != len(result.pages):
            raise ValueError('The exported page count changed.')
        for i, (p, pg) in enumerate(zip(result.numbers, result.pages)):
            if not pg or pg[0][0] != 'layer':
                continue
            page = doc[i]
            try:
                tp = page.get_textpage()
                try:
                    actual = tp.get_text_bounded(top=page.get_height() - 50, errors='strict')
                finally:
                    tp.close()
            finally:
                page.close()
            if not _matches(actual, page_text(pg)):
                raise ValueError(f'PDF text changed on page {p}. Retry with --force-ocr or export plain text.')
            checked.append(p)
    finally:
        doc.close()
    result.notes['layer_verified'] = checked
