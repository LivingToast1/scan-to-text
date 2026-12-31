"""Flyers, posters and pictures: light print on dark ground, bulleted lists, and pictures without text."""

import re
import numpy as np
from PIL import Image, ImageFilter
from .vocab import common, words

MARKS = set('•■▪●◦○□◆◇►▶➢✓✔·*°>@¥©®¢+~£€¤-–—')
KEEP = set('*-–—>')  # written as read when the mark is not a round or square dot
SHORT = set('a i am an as at be by do go he if in is it me my no of oh on or so to up us we'.split())
SAY = set(
    'am will have was had do did would can could shall should may might must want need think know hope believe look '
    'love like wish also just never often always cannot said saw went came went found felt thought knew took made'.split()
)


# ---- light print on dark ground
def dark(g):
    """mask of the areas set in light print on dark ground, or None. Costs little on an ordinary page."""
    h, w = g.shape
    k = 8
    if min(h, w) < 40 * k:
        return None
    s = np.array(Image.fromarray(np.ascontiguousarray(g[::2, ::2])).resize((w // k, h // k), Image.BOX))
    m = float(np.median(s))
    if m < 175 and (s > m + 30).mean() > max(0.008, 4 * (s < m - 30).mean()):
        return np.ones(g.shape, bool)
    ground = Image.fromarray(s).filter(ImageFilter.MedianFilter(13))
    b = Image.fromarray(((np.asarray(ground) < 135) * 255).astype(np.uint8))
    b = b.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MinFilter(9))  # large letters are part of their ground
    d = np.asarray(b) > 0
    if d.mean() < 0.01 or not ((s > 150) & d).mean() > 0.0005:
        return None
    return np.asarray(b.resize((w, h), Image.NEAREST)) > 0


def flip(g, mask):
    return np.where(mask, 255 - g, g).astype(np.uint8)


def sure(L):
    """letters in words that were read with confidence and exist"""
    voc = common()
    return sum(
        len(c)
        for _, l in L
        for w in l
        if w[1] >= 60 and len(c := re.sub(r'\W', '', w[0]).lower()) > 2 and (c in voc or c.isdigit())
    )


def light(g, lang):
    """the page with its dark areas turned over, when more can be read that way; otherwise the page itself"""
    from .ocrlib import tess

    m = dark(g)
    if m is None:
        return g
    f = flip(g, m)
    small = lambda a: np.array(Image.fromarray(a).resize((a.shape[1] * 3 // 4, a.shape[0] * 3 // 4), Image.LANCZOS))
    read = lambda a: sure(tess(small(a), lang, 3, 300))
    if not m.all() and read(np.where(m, f, 255).astype(np.uint8)) < 6:
        return g  # an engraving or the shadow at the edge of a scan
    a, b = read(g), read(f)
    return f if b >= (0.95 * a + 3 if m.all() else 1.1 * a + 6) else g


def more(pg, pictures, lang):
    """a second look at a page with little text: large lettering is read better when made smaller, in both polarities.
    Only confident, existing words in places where nothing was read are added. Returns their number."""
    from .ocrlib import tess

    W = [w for _, L in pg for _, l in L for w in l]
    if len(W) > 60:
        return 0
    has = [w for w in W if real(w, 30)]
    hit = lambda a, b: min(a[4], b[4]) - max(a[2], b[2]) > 0 and min(a[5], b[5]) - max(a[3], b[3]) > 0
    new = []
    for z, psm in ((0.5, 11), (0.3, 11), (0.18, 11)):
        for g in pictures:
            a = np.array(
                Image.fromarray(g).resize((max(1, int(g.shape[1] * z)), max(1, int(g.shape[0] * z))), Image.LANCZOS)
            )
            for _, l in tess(a, lang, psm, max(70, round(400 * z))):
                l = [[w[0], w[1], *(v / z for v in w[2:6])] for w in l if re.search(r'\w', w[0])]
                if not l or not all(real(w, 80) or len(w[0]) < 3 and w[1] >= 80 for w in l):
                    l = [w for w in l if real(w, 88)]
                if not any(real(w, 80) and re.search(r'[^\W\d]{3}|\d{4}', w[0]) for w in l) or any(
                    hit(w, q) for w in l for q in has
                ):
                    continue
                has += l
                new.append(l)
    long = lambda l: sum(len(re.sub(r'[\W\d]', '', w[0])) > 3 for w in l)
    if not new or not W and sum(map(long, new)) < 2:
        return 0
    for _, L in pg:  # what was misread in the same places goes
        for _, l in L:
            l[:] = [w for w in l if real(w, 30) or not any(hit(w, q) for n in new for q in n)]
        L[:] = [x for x in L if x[1]]
    pg[:] = [b for b in pg if b[1]]
    body = next((L for t, L in pg if t == 'body'), None)
    if body is None:
        body = []
        pg.insert(0, ('body', body))
    for j, l in enumerate(sorted(new, key=lambda l: l[0][3])):
        y = (l[0][3] + l[0][5]) / 2
        at = next((i for i, (_, q) in enumerate(body) if (q[0][3] + q[0][5]) / 2 > y), len(body))
        body.insert(at, [[-1, -1 - j, 0], l])
    return sum(map(len, new))


def real(w, c=60):
    t = re.sub(r'\W', '', w[0]).lower()
    return w[1] >= c and (len(t) > 2 and t in known() or t.isdigit()) or w[1] >= 93 and len(t) > 3 and t.isalpha()


# ---- pictures without text
def nonsense(pg):
    """True when a page with little on it consists of misread picture, not of words in any known language"""
    W = [(re.sub(r'\W|_', '', w[0]), w[1]) for _, L in pg for _, l in L for w in l]
    W = [(t, c) for t, c in W if t]
    if not W or len(W) > 400:
        return False
    voc = known()
    all_ = sum(len(t) for t, _ in W)
    good = sum(
        len(t)
        for t, c in W
        if len(t) > 2
        and (c >= 50 and t.lower() in voc or c >= 88 or c >= 70 and (len(t) > 3 or not t.isascii()))
        or len(t) == 2
        and c >= 80
        and t.lower() in voc
        or t.isdigit()
        and c >= 80
    )
    return good < (0.35 if len(W) <= 60 else 0.2) * all_


def rest(pg):
    """the few certain words on a page that is otherwise misread picture"""
    for _, L in pg:
        L[:] = [(k, q) for k, l in L if (q := [w for w in l if real(w, 85)])]
    pg[:] = [b for b in pg if b[1]]
    if sum(len(re.sub(r'\W', '', w[0])) > 3 for _, L in pg for _, l in L for w in l) < 2:
        pg.clear()


_known = None


def known():
    global _known
    if _known is None:
        import glob, os
        from .vocab import DATA

        s = set(common())
        for f in glob.glob(os.path.join(DATA, '*.words.gz')):
            s.update(w.lower() for w in words(os.path.basename(f)[:-9]) if len(w) > 2)
        _known = s
    return _known


# ---- lists
def blob(g, x0, y0, x1, y1):
    """the single mark printed inside this box -> (x0,y0,x1,y1,share of the box that is inked) or None"""
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    a = g[y0 : int(y1), x0 : int(x1)]
    if a.size < 30:
        return None
    bg = float(np.percentile(a, 90))
    I = a < bg - max(45, 0.25 * bg)
    xs = np.where(I.any(0))[0]
    if not len(xs):
        return None
    ys = np.where(I.any(1))[0]
    if (np.diff(xs) > 1).any() or (np.diff(ys) > 1).any():
        return None
    J = I[ys[0] : ys[-1] + 1, xs[0] : xs[-1] + 1]
    return x0 + xs[0], y0 + ys[0], x0 + xs[-1] + 1, y0 + ys[-1] + 1, float(J.mean())


def left(g, l, h):
    """a mark standing alone to the left of the line"""
    w = l[0]
    x = int(w[2]) - 3
    y0, y1 = int(w[3] - 0.1 * h), int(w[5] + 0.1 * h)
    u = max(0, int(x - 3.2 * h))
    a = g[max(0, y0) : y1, u:x]
    if a.size < 30:
        return None
    bg = float(np.percentile(a, 90))
    c = np.where((a < bg - max(45, 0.25 * bg)).any(0))[0]
    if not len(c):
        return None
    e = c[-1] + 1
    q = np.where(np.diff(c) > 2)[0]
    s = c[q[-1] + 1] if len(q) else c[0]
    if a.shape[1] - e < 0.3 * h or s < 3 or len(q) and s - c[q[-1]] < 0.5 * h:
        return None
    return blob(g, u + s - 1, max(0, y0), u + e + 1, y1)


def dot(b, h):
    """round or square, filled, and smaller than a letter"""
    if not b:
        return False
    w, t = b[2] - b[0], b[3] - b[1]
    return 0.12 * h < t < 0.95 * h and 0.6 < w / t < 1.7 and b[4] >= 0.7


def loose(L):
    """marks read apart from their lines, as a column of their own, are put back in front of them"""
    sign = lambda w: re.fullmatch(r'\(?\d{1,2}[.)]', w[0]) or w[0] in MARKS
    text = [l for _, l in L if not all(map(sign, l))]
    for k, l in L:
        if not all(map(sign, l)):
            continue
        for w in list(l):
            y, h = (w[3] + w[5]) / 2, w[5] - w[3]
            t = [q for q in text if q[0][3] < y < q[0][5] and 0 < q[0][2] - w[4] < 4 * max(h, q[0][5] - q[0][3])]
            if len(t) == 1:
                t[0].insert(0, w)
                l.remove(w)
    return [x for x in L if x[1]]


def full(L):
    """for every line, whether its end is where the next word no longer fitted"""
    E = np.array([[l[0][2], l[-1][4], l[-1][5] - l[-1][3]] for _, l in L], float)
    out = []
    for i, (x, e, h) in enumerate(E[:-1]):
        side = E[np.abs(E[:, 0] - x) < 6 * h, 1]
        n = L[i + 1][1][0]
        out.append(bool(e + (n[4] - n[2]) + 0.8 * h > np.percentile(side, 85)))
    return out + [False]


def lists(pg, g):
    """every item of a list becomes a paragraph of its own; its mark, often misread as a letter, is written as a bullet.
    Only marks that stand one below another count. pg is edited in place; returns the number of items."""
    n = 0
    for tag, L in pg:
        if tag == 'margin' or len(L) < 2:
            continue
        H = [w[5] - w[3] for _, l in L for w in l if len(w[0]) > 2]
        if not H:
            continue
        L[:] = loose(L)
        C = []  # (line, x of mark, x of text, sign, word to replace)
        for i, (k, l) in enumerate(L):
            h = float(np.median([w[5] - w[3] for w in l if len(w[0]) > 2] or [np.median(H)]))
            t = l[0][0]
            if len(l) > 1 and re.fullmatch(r'\(?\d{1,2}[.)]', t):
                C.append((i, l[0][2], l[1][2], int(re.sub(r'\D', '', t)), False))
                continue
            if len(l) > 1 and len(t) < 3 and t.lower() not in SHORT and l[1][2] - l[0][4] > 0.15 * h:
                b = blob(g, l[0][2] - 3, l[0][3] - 3, l[0][4] + 3, l[0][5] + 3)
                if dot(b, h):
                    C.append((i, b[0], l[1][2], '•', True))
                    continue
                if t[0] in MARKS or t[-1] in '@¥©®•' or t in ('v', 'V', 'Y'):
                    C.append((i, l[0][2], l[1][2], t if t in KEEP else '•', True))
                    continue
            b = left(g, l, h)
            if dot(b, h) and 0.25 * h < (b[1] + b[3]) / 2 - l[0][3] < 1.1 * h:
                C.append((i, b[0], l[0][2], '•', False))
        # marks one below another, with the text beside them also aligned
        tol = 0.6 * float(np.median(H))
        item = {}
        for c in C:
            num = isinstance(c[3], int)
            same = [
                d
                for d in C
                if d is not c
                and isinstance(d[3], int) == num
                and abs(d[1] - c[1]) < tol
                and abs(d[2] - c[2]) < tol
                and (not num or abs(d[3] - c[3]) == 1 and (d[0] > c[0]) == (d[3] > c[3]))
            ]
            if same:
                item[c[0]] = c
        if not item:
            continue
        wrap = full(L)
        for i in [i for i in item if isinstance(item[i][3], int) and i and wrap[i - 1] and i - 1 not in item]:
            if L[i - 1][1][-1][0][-1] not in '.:;,?!—-”"’)':
                del item[i]  # a number that happens to begin a line of running text
        for i in [i for i in item if not isinstance(item[i][3], int) and i and wrap[i - 1] and i - 1 not in item]:
            q = L[i - 1][1]
            if q[-1][0][-1] not in '.:;?!' and abs(q[0][2] - item[i][1]) < tol:
                del item[i]  # the first word of a line of running text, or a speck in front of it
        if sum(not isinstance(c[3], int) for c in item.values()) == 1:
            item = {i: c for i, c in item.items() if isinstance(c[3], int)}
        if not item:
            continue
        for i, (_, l) in enumerate(L):  # a mark of the same list read as a letter
            if i not in item and len(l) > 1 and len(l[0][0]) == 1 and l[0][0] in 'eoOcCsS':
                for c in item.values():
                    if not isinstance(c[3], int) and abs(l[0][2] - c[1]) < tol / 2 and abs(l[1][2] - c[2]) < tol / 2:
                        item[i] = (i, c[1], c[2], c[3], True)
                        break
        y = [(l[0][3] + l[0][5]) / 2 for _, l in L]
        gap = [b - a for a, b in zip(y, y[1:]) if b > a]
        lh = float(np.median(gap)) if gap else 0
        p = 0
        cur = None
        old = None
        for i, (k, l) in enumerate(L):
            key = tuple(k[:2])
            if i in item:
                cur = item[i]
                p += 1
                if not isinstance(cur[3], int):
                    if cur[4]:
                        l[0][0] = cur[3]
                    else:
                        b = l[0]
                        l.insert(0, [cur[3], 90, cur[1], b[3], cur[1] + 0.4 * (b[5] - b[3]), b[5]])
                n += 1
            elif (
                cur
                and 0 < y[i] - y[i - 1] < 1.45 * lh
                and (
                    abs(l[0][2] - cur[2]) < tol
                    and (wrap[i - 1] or key == old)
                    or isinstance(cur[3], int)
                    and l[0][2] < cur[2] + tol
                    and wrap[i - 1]
                )
            ):
                pass  # the item goes on; that of a numbered paragraph may return to the margin
            elif cur or key != old:
                p += 1
                cur = None
            old = key
            L[i] = type(L[i])((list(k)[:1] + [p, i], l))
    return n


def pronoun(pg):
    """English "I" read as a bar or run into the next word"""
    for _, L in pg:
        for _, l in L:
            for i, w in enumerate(l):
                nxt = l[i + 1] if i + 1 < len(l) else None
                if w[0] == '|' and nxt and re.sub(r'\W', '', nxt[0]) in SAY and w[5] - w[3] < 1.5 * (nxt[5] - nxt[3]):
                    w[0] = 'I'
                elif w[0] == 'lam':
                    w[0] = 'I am'
