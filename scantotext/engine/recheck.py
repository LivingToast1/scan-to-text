"""Second look at doubtful words. The printed line is read again in other ways, and by a local model when one is loaded.
A word changes by itself only when it is no known word, the new readings agree, and the new form is a well-attested near neighbour.
Everything else is listed for the reader to decide."""

import collections, difflib, re, unicodedata
import numpy as np
from PIL import Image
from . import letterfix as F
from .ocrlib import tess_many
from .vocab import words

OTHER = re.compile(r'[\u0370-\u08ff\u1200-\u139f\u1c80-\u1c8f\u1f00-\u1fff'
                   r'\u2c80-\u2cff\u2d80-\u2ddf\u2de0-\u2dff\ua640-\ua69f'
                   r'\uab00-\uab2f\ufb13-\ufdfd\ufe70-\ufefc]')
NO_DICTIONARY = frozenset(('spa', 'spa_old', 'por', 'nld', 'ita_old'))
CORE = re.compile(r"^(\W*)(.*?)(\W*)$", re.S)
LISTS = {
    'eng': ('english', 'english2'),
    'enm': ('english2',),
    'lat': ('lat',),
    'deu': ('deu',),
    'frk': ('deu',),
    'fra': ('fra',),
    'frm': ('fra',),
    'ita': ('ita',),
}
_L = {}


def lexicon(langs):
    k = frozenset(langs)
    # A partial dictionary would mark ordinary Spanish in an English/Spanish
    # volume as erroneous. Keep confidence and mixed-digit checks available.
    if NO_DICTIONARY.intersection(k):
        return frozenset()
    names = frozenset(n for lang in k for n in LISTS.get(lang, ()))
    if names not in _L:
        # Keep references to already lowercase entries rather than copying each string.
        _L[names] = frozenset(w if w == lower else lower for n in names for w in words(n)
                              for lower in (w.lower(),))
    return _L[names]


JUNK = {'ct': 'et', 'ctiam': 'etiam', 'tlie': 'the', 'tbe': 'the', 'huie': 'huic'}  # no words in any language read here


def core(w):
    return CORE.match(w).groups()


def flat(w):
    return re.sub(
        r'[\W_]', '', w.replace('æ', 'ae').replace('œ', 'oe').replace('Æ', 'AE').replace('Œ', 'OE').replace('ſ', 's')
    ).lower()


def bare(w):
    return ''.join(c for c in unicodedata.normalize('NFD', w.replace('ſ', 's')) if not unicodedata.combining(c)).lower()


def spell(w):
    return w.lower().replace('ſ', 's').replace('æ', 'ae').replace('œ', 'oe')


def listed(w, lex):
    return w.lower() in lex or spell(w) in lex


def known(w, lex):
    return listed(w, lex) or F.known(w.lower())


def strange(w, lex):
    """no dictionary has it and older books do not use it either"""
    w = w.lower().replace('ſ', 's')
    return not listed(w, lex) and (not F.known(w) and F.C(w) <= 6 or w.isalpha() and F.rare(w))


def doubtful(w, lex):
    a, c, b = core(w[0])
    if len(c) < 2 or OTHER.search(c):
        return False
    if re.search(r'\d', c) and re.search(r'[^\W\d_]', c):
        return not re.fullmatch(r'\d+(st|nd|rd|th|d|s|ff?|[a-e])', c)
    if c.isdigit() or re.fullmatch(r'[ivxlcdmIVXLCDM.]+', c):
        return w[1] < 50
    p = [x for x in re.split(r"[-’'.]", c) if len(x) > 2]
    if b[:1] == '-':
        return w[1] < 40  # half of a divided word
    return w[1] < 45 or bool(lex) and any(strange(x, lex) for x in p)


def strip(g, l):
    """picture of one printed line, with the line's height taken from its middle words"""
    y0, y1 = np.median([w[3] for w in l]), np.median([w[5] for w in l])
    x0, x1 = min(w[2] for w in l), max(w[4] for w in l)
    return g[max(0, int(y0 - 14)) : int(y1 + 14), max(0, int(x0 - 20)) : int(x1 + 20)]


def readings(strips, lang):
    """three more readings of every line: smaller, larger, and with the contrast raised -> for each line its three lists of words"""
    if not strips:
        return []
    padded = []
    for c in strips:
        m = int(np.median(c[::3, ::3]))
        padded.append((np.pad(c, 24, constant_values=m), m))

    def scaled(a, z):
        h, w = a.shape
        return np.array(Image.fromarray(a).resize((max(1, int(w * z)), max(1, int(h * z))), Image.LANCZOS))

    def contrast(a, m):
        lo = float(np.percentile(a, 2))
        return np.clip((a.astype(np.float32) - lo) / max(1, m - lo) * 300 - 30, 0, 255).astype(np.uint8)

    # Release each set of pictures before building the next one.
    def read(pictures, dpi):
        return [[w[0] for _, l in r for w in l] for r in tess_many(pictures, lang, 7, dpi)]

    small = read([scaled(a, 0.75) for a, _ in padded], 300)
    large = read([scaled(a, 1.3) for a, _ in padded], 520)
    strong = read([contrast(a, m) for a, m in padded], 400)
    return list(zip(small, large, strong))


def tidy(t):
    """a model's answer as plain words: raised marks and formula signs removed"""
    t = re.sub(r'\^\{?\s*([^{}]*?)\s*\}?(?=\W|$)', lambda m: ' ' + m[1].replace(' ', '') + ' ', t) if '^' in t else t
    return re.sub(r'[$\\`]|<[^>]+>', '', t).split()


def align(A, B):
    """A: words of the text; B: words of another reading -> ({index: other word}, [indexes confirmed], [indexes compared])"""
    a = [flat(w) for w in A]
    b = [flat(w) for w in B]
    ia = [i for i, x in enumerate(a) if x]
    ib = [i for i, x in enumerate(b) if x]
    R = {}
    ok = []
    for t, i, j, k, l in difflib.SequenceMatcher(
        None, [a[x] for x in ia], [b[x] for x in ib], autojunk=False
    ).get_opcodes():
        if t == 'equal':
            ok += ia[i:j]
        elif t == 'replace':
            if ''.join(a[x] for x in ia[i:j]) == ''.join(b[x] for x in ib[k:l]):
                ok += ia[i:j]  # only the spaces differ
            elif j - i == l - k:
                for x, y in zip(ia[i:j], ib[k:l]):
                    if a[x] == b[y]:
                        ok.append(x)
                    else:
                        R[x] = B[y]
            elif j - i == 1 and l - k == 2:
                R[ia[i]] = B[ib[k]] + ' ' + B[ib[k + 1]]
    return R, ok, ia


def case(old, new):
    return new.upper() if old.isupper() and len(old) > 1 else new[:1].upper() + new[1:] if old[:1].isupper() else new


def settle(old, votes, model, lex, guard):
    """old word, other readings of it, model's reading or None -> (new or None, suggestion or None)"""
    a, c, b = core(old)
    V = [core(v)[1] for v in votes if core(v)[1]]
    M = core(model)[1] if model else None
    n = collections.Counter(v.lower() for v in V + ([M] if M else []))
    if not n:
        return None, None
    # the model decides between equals
    best = max(n, key=lambda v: (n[v], M is not None and v == M.lower()))
    sug = next(v for v in ([M] if M else []) + V if v.lower() == best)
    sug_ = a + sug + b
    if flat(sug) == flat(c) and sug.lower() == c.lower():
        return None, None
    x, y = c.lower(), best
    if bare(x) == bare(y):
        return None, (sug_ if x != y and M else None)  # accents and long s are left alone
    if (
        M
        and M.lower() == y
        and re.search('[æœ]', y)
        and not guard
        and y.replace('æ', 'e').replace('œ', 'e') == re.sub('ze|z', 'e', x)
        and known(y, lex)
        and not b.startswith('-')
    ):
        return a + case(c, y) + b, None
    ok = (
        (n[best] >= 2 or M is not None and best == M.lower() and not V)
        and not guard
        and re.fullmatch(r'[^\W\d_]{3,}', y)
        and re.fullmatch(r"[^\W_]{3,}", x)
        and not OTHER.search(y)
        and not b.startswith('-')
    )
    if M and M.lower() == y and JUNK.get(x) == y and not guard:
        return a + case(c, y) + b, None
    if x[-1:] == 'e' and y[-1:] == 'a' and x[:-1] == y[:-1]:
        ok = False  # -e may stand for -æ
    if ok:
        q = x.replace('æ', 'ae').replace('œ', 'oe')
        z = y.replace('æ', 'ae').replace('œ', 'oe')
        d = min(
            [
                F.dist(x.replace(i, j, 1), y)
                for i, j in (
                    ('li', 'h'),
                    ('rn', 'm'),
                    ('m', 'rn'),
                    ('ii', 'u'),
                    ('ii', 'n'),
                    ('cl', 'd'),
                    ('in', 'm'),
                    ('vv', 'w'),
                )
                if i in x and M
            ]
            + [9],
            default=9,
        )
        d = min(d, F.dist(x, y), F.dist(q, z), F.dist(q.replace('z', 'ae'), z), F.dist(q.replace('ze', 'ae'), z))
        seen = (
            M is not None and M.lower() == y and not listed(x, lex) and F.C(y) >= 20 * max(1, F.C(x))
        )  # recurring misreadings stand in printed collections too
        ok = (
            (strange(x, lex) or seen)
            and known(y, lex)
            and not strange(y, lex)
            and d <= (2 if len(x) > 4 else 1)
            and F.norm(x) != F.norm(y)
            and not re.fullmatch('[ivxlcdm]+', y)
            and y not in ('hune', 'nune', 'tune')
        )
    if ok:
        new = case(c, y)
        if re.search('[A-Z]', sug[1:]) and not c.isupper():
            new = sug
        return a + new + b, None
    return None, sug_


def page(pg, g, langs, guard=True):
    """-> [[block,line,word,new or None,suggestion or None]] for the doubtful words of a page read at 400 dpi"""
    F.load()
    lex = lexicon(langs)
    old = guard and F.oldpage(pg)
    lang = '+'.join(langs)
    O = []
    T = [
        (bi, li, [wi for wi, w in enumerate(l) if doubtful(w, lex)])
        for bi, (t, L) in enumerate(pg)
        for li, (k, l) in enumerate(L)
    ]
    todo = []
    for bi, li, D in T:
        if not D:
            continue
        c = strip(g, pg[bi][1][li][1])
        if min(c.shape) >= 12 and c.shape[0] <= 260:
            todo.append((bi, li, D, c))
    for (bi, li, D, _), again in zip(todo, readings([x[3] for x in todo], lang)):
        l = pg[bi][1][li][1]
        P = pg[bi][1][li - 1][1] if li else []
        R = [align([w[0] for w in l], r) for r in again]
        for wi in D:
            if wi == 0 and P and P[-1][0].endswith('-'):
                continue
            V = [r[0][wi] for r in R if wi in r[0]]
            ok = sum(wi in r[1] for r in R)
            sure = ok >= 2 or ok and not V
            if sure and l[wi][1] >= 45:
                continue  # odd, but every reading says so: the printer's own word
            new, sug = (None, None) if ok else settle(l[wi][0], V, None, lex, old)
            if ok and V:
                sug = max(V, key=V.count)  # the first of equals
            if sure and not sug:
                continue
            O.append([bi, li, wi, new, sug])
    return O
