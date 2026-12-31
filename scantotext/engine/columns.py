"""read a text column several ways, keep the best version of each printed line, re-read lines nobody caught"""

import re, numpy as np
from PIL import Image
from .ocrlib import tess, tess_many, ink, runs
from .correct import inlex


def lexscore(l):
    s = 0
    for w in l:
        for m in re.findall(r'[^\W\d_]+', w[0]):
            if len(m) > 1:
                s += len(m) if inlex(m) else -0.5 * len(m)
        s += 0.6 * len(re.findall(r'\d', w[0])) if w[1] > 60 else 0
        if not re.search(r'\w', w[0]):
            s -= 0.5 * len(w[0])
    return s


def noise(l):
    a = sum(len(m) for w in l for m in re.findall(r'[^\W\d_]+', w[0]))
    k = sum(len(m) for w in l for m in re.findall(r'[^\W\d_]+', w[0]) if len(m) > 2 and inlex(m))
    t = ''.join(w[0] for w in l)
    return k < 0.4 * a if a else not re.fullmatch(r'\W*\d{1,4}\W*', t)


def baselines(I, K):
    """rows where print ends sharply: one per printed line, even when lines touch"""
    p = np.convolve(I.sum(1).astype(float), np.ones(3) / 3, 'same')
    g = int(3 * K)
    d = np.zeros(len(p))
    d[g:-g] = p[: -2 * g] - p[2 * g :]
    if d.max() <= 0:
        return []
    th = 0.22 * np.percentile(
        [d[k : k + int(27 * K)].max() for k in range(0, max(1, len(d) - int(27 * K)), int(27 * K))], 70
    )
    o = []
    for y in np.argsort(-d):
        if d[y] < th:
            break
        if all(abs(y - q) >= 14.5 * K for q in o):
            o.append(int(y))
    return sorted(o)


def small(BL, K):
    """blocks of small print -> [(y0,y1)]"""
    if len(BL) < 4:
        return []
    P = np.diff(BL)
    m = float(np.median(P))
    m = m if m > 23 * K else 27 * K
    out = []
    for a, b in runs((P < 0.84 * m) & (P > 0.5 * m)):
        if b - a >= 1:
            q = float(np.median(P[a:b]))
            y0, y1 = int(BL[a] - 0.86 * q), int(BL[b] + 0.36 * q)
            if out and y0 < out[-1][1] + 0.5 * q:
                out[-1][1] = y1
            else:
                out.append([y0, y1])
    return out


def yc(l):
    return float(np.median([(w[3] + w[5]) / 2 for w in l]))


def _patch_rows(rows, out, lang, dpi, pad):
    """Read disjoint row neighborhoods together, preserving mode and tie order."""
    if not rows:
        return 0
    pictures = [row[-1] for row in rows]
    best = [None] * len(rows)
    for psm, z in dict.fromkeys(((7, dpi), (7, 300), (13, 300))):
        if z != dpi and psm == 7:
            pictures = [
                np.array(Image.fromarray(q).resize((q.shape[1] * z // dpi, q.shape[0] * z // dpi), Image.LANCZOS))
                for q in pictures
            ]
        if len(pictures) == 1:
            readings = [tess(pictures[0], lang, psm, z)]
        else:
            readings = tess_many(pictures, lang, psm, z)
        scale = dpi / z
        for i, reading in enumerate(readings):
            top = rows[i][3]
            words = [
                [t, c, x * scale - pad, y * scale - pad + top, r * scale - pad, b * scale - pad + top]
                for _, line in reading for t, c, x, y, r, b in line
            ]
            if words and (best[i] is None or lexscore(words) > lexscore(best[i])):
                best[i] = words
    count = 0
    for (y, near, good, _, _), words in zip(rows, best):
        if words and lexscore(words) > good + 2:
            out[:] = [o for o in out if not any(o is t for t in near)]
            out.append([y, lexscore(words), words])
            count += 1
    return count


def column(img, lang, D=400, modes=((6, 400), (6, 300))):
    """img: straight greyscale column at D dpi -> [((block,par,line),words)] in img pixels"""
    K = D / 300
    bg = int(np.median(img[::5, ::5]))
    pad = 20
    H, W = img.shape
    I = ink(img)
    BL = baselines(I, K)
    P = np.diff(BL) if len(BL) > 1 else [27 * K]
    med = float(np.median(P))
    B = []
    for i, y in enumerate(BL):
        q = min([x for x in (P[i - 1] if i else 0, P[i] if i < len(P) else 0) if x > 0] + [1.1 * med])
        B.append((max(0, int(y - 0.74 * q)), int(y + 0.24 * q)))
    SM = small(BL, K)
    C = []
    for psm, z in modes:
        m = img if z == D else np.array(Image.fromarray(img).resize((W * z // D, H * z // D), Image.LANCZOS))
        r = tess(np.pad(m, pad, constant_values=bg), lang, psm, z)
        s = D / z
        for k, l in r:
            l = [[w[0], w[1], (w[2] - pad) * s, (w[3] - pad) * s, (w[4] - pad) * s, (w[5] - pad) * s] for w in l]
            C.append((yc(l), psm, z, k, l))
    # Small-print blocks at the same resolution can share one Tesseract start.
    for start in range(0, len(SM), 4):
        blocks = SM[start : start + 4]
        base = [np.pad(img[max(0, a) : b], pad, constant_values=bg) for a, b in blocks]
        for z in (D * 3 // 2, D):
            pictures = base if z == D else [
                np.array(Image.fromarray(c).resize((c.shape[1] * z // D, c.shape[0] * z // D), Image.LANCZOS))
                for c in base
            ]
            s = D / z
            for (a, _), lines in zip(blocks, tess_many(pictures, lang, 6, z)):
                offset = max(0, a) - pad
                for k, l in lines:
                    l = [
                        [w[0], w[1], w[2] * s - pad, w[3] * s + offset, w[4] * s - pad, w[5] * s + offset]
                        for w in l
                    ]
                    C.append((yc(l), 's', z, k, l))
    if not C:
        return []
    # inside small print only the separate readings count, unless they found nothing
    for a, b in SM:
        if sum(1 for c in C if c[1] == 's' and a <= c[0] <= b) >= 2:
            C = [c for c in C if c[1] == 's' or not a + 3 * K < c[0] < b - 3 * K]
    ys = sorted(c[0] for c in C if c[1:3] == modes[0][:2])
    d = [b - a for a, b in zip(ys, ys[1:]) if b - a > 14 * K]
    lh = float(np.median(d)) if d else 40 * K
    # same mode, same height: one line split in blocks
    M = {}
    for y, psm, z, k, l in sorted(C, key=lambda c: c[0]):
        for q in M.setdefault((psm, z), []):
            if abs(q[0] - y) < 0.25 * lh and (
                min(w[2] for w in l) >= max(w[4] for w in q[2]) - 6 * K
                or max(w[4] for w in l) <= min(w[2] for w in q[2]) + 6 * K
            ):
                q[2] = sorted(q[2] + l, key=lambda w: w[2])
                break
        else:
            M[(psm, z)].append([y, k, l])
    G = []  # groups of rival versions
    for md in [(p, z) for p, z in modes] + [('s', D * 3 // 2), ('s', D)]:
        for y, k, l in M.get(md, []):
            g = min(G, key=lambda g: abs(g['y'] - y), default=None)
            if g and abs(g['y'] - y) < 0.28 * lh:
                g['v'].append((lexscore(l), md, k, l))
            else:
                G.append({'y': y, 'v': [(lexscore(l), md, k, l)]})
    G.sort(key=lambda g: g['y'])
    out = []
    for g in G:
        s = max(g['v'], key=lambda v: v[0] + (0.5 if v[1] == modes[0] else 0))
        out.append([g['y'], s[0], s[3]])
    # printed rows that no reading covers well
    n = 0
    pending = []
    for a, b in B:
        if b - a > 1.7 * lh:
            continue
        y = (a + b) / 2
        x = np.where(I[a:b].sum(0) > 0)[0]
        if len(x) < 60 * K or x[-1] - x[0] < 60 * K:
            continue
        # A preceding patch can remove or add a neighbor. Flush before scoring
        # any row whose search window intersects a pending one.
        if len(pending) >= 12 or any(abs(row[0] - y) <= 0.56 * lh for row in pending):
            n += _patch_rows(pending, out, lang, D, pad)
            pending.clear()
        near = [o for o in out if abs(o[0] - y) < 0.28 * lh]
        cov = np.zeros(W, bool)
        for o in near:
            for w in o[2]:
                cov[max(0, int(w[2] - 4 * K)) : int(w[4] + 4 * K)] = 1
        inkx = I[a:b].sum(0) > 0
        c = (inkx & cov).sum() / max(1, inkx.sum())
        chars = sum(len(w[0]) for o in near for w in o[2])
        good = sum(o[1] for o in near)
        if c > 0.9 and good > 0.55 * chars:
            continue
        p = int(0.14 * lh)
        top = max(0, a - p)
        q = np.pad(img[top : b + p], pad, constant_values=bg)
        pending.append((y, near, good, top, q))
    n += _patch_rows(pending, out, lang, D, pad)
    out = [
        o
        for o in out
        if re.search(r'\w', ''.join(w[0] for w in o[2])) and not (o[1] < 0 and np.mean([w[1] for w in o[2]]) < 45)
    ]

    def junk(o):
        t = ''.join(w[0] for w in o[2])
        a = len(re.findall(r'[^\W_]', t))
        return (
            a <= 7
            and o[1] <= 1.5
            and not re.search(r'\d', t)
            and (np.mean([w[1] for w in o[2]]) < 75 or len(set(t.lower())) <= 2)
        )

    out = [o for o in out if not junk(o)]
    out.sort(key=lambda o: o[0])
    # one printed line caught twice at slightly different heights
    import difflib

    i = 1
    t = lambda o: ' '.join(w[0] for w in o[2]).lower()
    while i < len(out):
        a, b = out[i - 1], out[i]
        if b[0] - a[0] < 0.8 * lh and difflib.SequenceMatcher(None, t(a), t(b), autojunk=False).ratio() > 0.6:
            out.pop(i if b[1] <= a[1] else i - 1)
        else:
            i += 1
    sh = lambda o: len(re.sub(r'\W', '', t(o))) < 4 and len(o[2]) < 3
    while len(out) > 5 and sh(out[-1]) and (out[-1][1] < 2 or out[-1][0] - out[-2][0] > 1.8 * lh):
        out.pop()
    L = [((0, 0, i), o[2]) for i, o in enumerate(out)]
    sm = lambda y: any(a <= y <= b for a, b in SM)
    # paragraphs from indents
    x0 = np.array([min(w[2] for w in l) for _, l in L]) if L else []
    R = []
    p = 0
    for i, (k, l) in enumerate(L):
        if i:
            lo = np.median(x0[max(0, i - 6) : i + 7])
            if (
                12 * K < x0[i] - lo < 45 * K
                and x0[i] - x0[i - 1] > 10 * K
                or out[i][0] - out[i - 1][0] > 1.6 * lh
                or sm(out[i][0]) != sm(out[i - 1][0])
            ):
                p += 1
        R.append(((0, p, i), l))
    column.patched = n
    from .leaders import mark
    return mark(R, I, D)
