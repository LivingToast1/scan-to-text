"""Rare words re-read from the scan at three sizes. A word changes only when readings agree on a well-attested form."""

import collections, os, re
import numpy as np
from PIL import Image
from .ocrlib import tess_many
from .vocab import words, counts

RX = re.compile(r"^([^\w]*)([a-zæœ]{3,})([^\w]*)$")
OLD = re.compile(
    r'^(haue|vpon|vnto|vs|vp|loue|euer|neuer|ouer|giue|selfe|owne|goe|doe|bee|hee|shee|mee|wee|onely|euen|himselfe|themselues|vnder|heauen|sonne|sinne|soule|worde|kyng|kynge|hys|hym|whiche|suche|muche|yf|wyth|wyll|theyr|sayth|nowe|howe|lorde|reade|beleue|trueth|doeth|shal|wil|vntill|vertue|iudge|iesus|iust)$'
)
EN = re.compile(r'^(the|and|of|that|which|with|for|this|not|have)$')
LA = re.compile(r'^(et|in|non|est|ad|cum|quod|qui|ut|sed|esse|autem|enim|quam|sunt)$')
SM = set(
    'of to in is it be he we as at by or on no so us my me if do am an et ut ad de ex ab si se te tu ne id ac'.split()
)
SW = ['ce', 'eo', 'nu', 'ft', 'fs', 'lt', 'il', 'co', 'hb', 'rt', 'gq', 'vr', 'ao', 'ij', 'uv']
plain = lambda pg: [w[0].strip('.,;:()[]"\'').lower() for t, L in pg for k, l in L for w in l]


def oldpage(pg):
    return sum(bool(OLD.match(w)) for w in plain(pg)) >= 3


def language(pg):
    P = plain(pg)
    e = sum(bool(EN.match(w)) for w in P) + 0.01
    l = sum(bool(LA.match(w)) for w in P)
    return ('lat' if l > e else 'eng') if max(l, e) >= 0.04 * len(P) else None


def dist(a, b):
    p = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        q = [i]
        for j, y in enumerate(b, 1):
            q.append(min(p[j] + 1, q[-1] + 1, p[j - 1] + (x != y)))
        p = q
    return p[-1]


def norm(s):
    # spellings that differ only this way may be the printer's own: never changed
    s = (
        s.replace('æ', 'e')
        .replace('œ', 'e')
        .replace('ae', 'e')
        .replace('oe', 'e')
        .replace('j', 'i')
        .replace('y', 'i')
        .replace('v', 'u')
    )
    s = re.sub(r'(.)\1', r'\1', s)
    return re.sub('e(?=s?$)', '', s)


N = {}
EXTRA = set()
US = set()
LAT = set()


def load():
    global N
    if not N:
        US.update(words('english2'))
        LAT.update(words('lat'))
        EXTRA.update(words('deu'), words('fra'))
        N = counts()  # read-only shared vocabulary; publish after the sets are ready


C = lambda w: N.get(w, [0])[0]


def known(w):
    return C(w) >= 60 and N[w][1] >= 8


def rare(w):
    return w not in US and w not in LAT and w not in EXTRA and (
        C(w) <= 6 and N.get(w, [0, 0])[1] <= 3 or misread(w)
    )


def ligature(old, new):
    # one sign for ae or oe is re-read as plain e: use the usual form, or leave the word
    if ' ' in new:
        return new
    p = len(os.path.commonprefix([old, new]))
    q = len(new) - len(os.path.commonprefix([old[::-1], new[::-1]]))
    for i, x in enumerate(new):
        if x != 'e' or not p - 1 <= i <= q or len(old) == len(new) and old[i] == 'e':
            continue
        for a in 'æœ':
            v = new[:i] + a + new[i + 1 :]
            if C(v) >= 5:
                return v if C(v) >= C(new) else None
    return new


def misread(w):
    # a near-identical form is far commoner: this one is probably an error that recurs in printed collections
    for i, x in enumerate(w):
        for s in SW:
            if x in s:
                v = w[:i] + s[1 - s.index(x)] + w[i + 1 :]
                if C(v) >= (8 if w in LAT else 3) * C(w) and C(v) >= 100:
                    return True
    return False


def screen(old, new):
    if ' ' in new:
        return new
    if new in ('hune', 'nune', 'tune'):
        return None  # nearly always hunc, nunc, tunc
    if new in US and C(new) >= 3000:
        return new
    if new not in US and misread(new):
        return None
    if new in US and C(new) >= 300 and new not in LAT:
        return new
    p = len(os.path.commonprefix([old, new]))
    q = len(new) - len(os.path.commonprefix([old[::-1], new[::-1]]))
    for i, x in enumerate(new):
        if x != 'e' or not p - 1 <= i <= q or len(old) == len(new) and old[i] == 'e':
            continue
        for a, b in (('ae', 'æ'), ('oe', 'œ')):
            if new[:i] + a + new[i + 1 :] in LAT or C(new[:i] + b + new[i + 1 :]) >= 5:
                return None if new in LAT or new in US else new[:i] + b + new[i + 1 :]
    return new


def fix(pg, g, s, guard=True):
    """pg: page reading, changed in place; g: page at 400 dpi; s: factor from its boxes to g -> [[old,new]]"""
    lang = language(pg)
    if not lang or guard and oldpage(pg):
        return []
    load()
    T = []
    for t, L in pg:
        for li, (k, l) in enumerate(L):
            for wi, w in enumerate(l):
                m = RX.match(w[0])
                if (
                    not m
                    or not rare(m[2])
                    or '-' in m[3]
                    or wi == 0
                    and li
                    and L[li - 1][1]
                    and L[li - 1][1][-1][0].endswith('-')
                ):
                    continue
                if wi + 1 < len(l) and re.match(r'[\[(]?sic\b', l[wi + 1][0]):
                    continue
                T.append((w, m))
    if not T or len(T) > 80:
        return []  # another language, or a page read badly throughout
    out = []
    todo = []
    bg = int(np.median(g[::9, ::9]))
    for w, m in T:
        x0, y0, x1, y1 = [int(v * s) for v in w[2:6]]
        q = 10
        c = g[max(0, y0 - q) : y1 + q, max(0, x0 - q) : x1 + q]
        if c.size >= 200 and c.shape[0] <= 200:
            todo.append((w, m, np.pad(c, 30, constant_values=bg), []))
    for lg, z in ((lang, 1.0), (lang, 1.6), ('eng+lat', 1.3)):
        if not todo:
            break
        P = [
            np.array(Image.fromarray(c).resize((int(c.shape[1] * z), int(c.shape[0] * z)), Image.LANCZOS))
            for _, _, c, _ in todo
        ]
        for (_, _, _, R), r in zip(todo, tess_many(P, lg, 7, int(400 * z))):
            u = [re.sub(r"^[^\w]+|[^\w]+$", '', v[0]) for _, l in r for v in l]
            R.append(' '.join(v for v in u if v))
        todo = [x for x in todo if x[3][-1] != x[1][2]]  # any reading that supports the text settles it
    for w, m, _, R in todo:
        old = m[2]
        new, n = collections.Counter(R).most_common(1)[0]
        P = new.split(' ')
        if (
            n < 2
            or not re.fullmatch('[a-zæœ ]+', new)
            or not all(known(v) for v in P)
            or dist(old, new.replace(' ', '')) > (2 if len(old) > 4 else 1)
        ):
            continue
        if len(P) > 1 and not (
            len(P) == 2 and all((len(v) > 2 or v in SM) and C(v) >= 1000 for v in P) and dist(old, ''.join(P)) <= 1
        ):
            continue
        if len(P) == 1 and norm(old) == norm(new):
            continue
        new = ligature(old, new)
        if not new or re.fullmatch('[ivxlcdm]+', new) or len(old) < 7 and dist(old, new) == 2 and len(old) == len(new):
            continue
        if n == 2 and (len(old) <= 3 or not all(dist(v, new) <= 2 for v in R)):
            continue
        new = screen(old, new)
        if new:
            w[0] = m[1] + new + m[3]
            out.append([old, new])
    return out
