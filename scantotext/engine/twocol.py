"""Two-column pages: each column read whole, full-width bands apart; and comparison of rival readings."""

import math, re, numpy as np
from PIL import Image
from .ocrlib import ink, runs, crop
from .columns import column, lexscore, noise


def angle(a):
    s = Image.fromarray(a)
    s = s.resize((s.width // 5, s.height // 5), Image.BOX)
    f = lambda t: float(
        np.var(np.diff((np.array(s.rotate(t, fillcolor=255, resample=Image.BILINEAR)) < 140).sum(1).astype(float)))
    )
    c = max([x / 2 for x in range(-18, 19)], key=f)
    t = max([c + x / 10 for x in range(-4, 5)], key=f)
    return t if f(t) > 1.15 * f(0) else 0.0  # turning a page costs sharpness; a small gain is not worth it


def rule(J, X0, X1, K):
    """printed line between columns -> (share of height, x, rows where it is present)"""
    x0, x1 = int(X0 + 0.35 * (X1 - X0)), int(X0 + 0.65 * (X1 - X0))
    w = int(7 * K)
    cs = np.cumsum(np.pad(J[:, x0:x1].astype(np.int32), ((0, 0), (1, 0))), 1)
    r = (cs[:, w:] - cs[:, :-w]) > 0
    n = int(40 * K)
    B = r[: len(r) // n * n].reshape(-1, n, r.shape[1]).mean(1) > 0.97
    s = B.mean(0)
    j = int(np.median(np.where(s == s.max())[0]))
    on = np.zeros(len(r), bool)
    on[: len(B) * n] = np.repeat(B[:, j], n)
    return float(s.max()), x0 + j + w // 2, on


def trace_rule(ink, center, scale):
    """Find sustained, slowly drifting printed separators, not isolated vertical strokes."""
    h, width = ink.shape
    step = max(12, round(30 * scale))
    radius = round(70 * scale)
    lo, hi = max(0, center-radius), min(width, center+radius)
    band = ink[:, lo:hi]
    # Tolerate small holes and the sideways movement within a strip.
    thick = band[:, 2:] | band[:, 1:-1] | band[:, :-2]
    paths = []
    for y in range(0, h-step+1, step):
        scores = thick[y:y+step].mean(0)
        peaks = [lo + (a+b+1)//2 for a,b in runs(scores >= .92) if b-a <= 11*scale]
        for x in peaks:
            near = [p for p in paths if 0 < y-p[-1][0] <= 2*step and abs(p[-1][1]-x) <= 6*scale]
            if near:
                min(near, key=lambda p: abs(p[-1][1]-x)).append((y,x))
            else:
                paths.append([(y,x)])
    mask = np.zeros(h, bool)
    at = np.full(h, center, dtype=int)
    for path in sorted(paths, key=len):
        if len(path) < 5 or len(path)*step < .75*(path[-1][0]-path[0][0]+step):
            continue
        ys, xs = np.array(path).T
        start, end = int(ys[0]), int(ys[-1]+step)
        # Include the line ends up to the next horizontal whitespace.
        for direction, edge in [(-1,start), (1,end)]:
            for offset in range(step):
                pos = edge + direction*offset
                if not 0 <= pos < h:
                    break
                if not band[pos].any():
                    break
                if direction < 0:
                    start = pos
                else:
                    end = pos+1
        mask[start:end] = True
        at[start:end] = np.rint(np.interp(np.arange(start,end), ys+step/2, xs))
    return mask, at


def flow(old, new):
    """share of the old reading's line joins that survive: mixed columns break them"""
    W = lambda l: [x for w in l for x in re.findall(r'[^\W\d_]+', w[0].lower())]
    t = [x for _, L in new for _, l in L for x in W(l)]
    T = set(zip(t, t[1:]))
    n = k = 0
    for _, L in old:
        for (_, a), (_, b) in zip(L, L[1:]):
            a, b = W(a), W(b)
            if len(a) > 2 and len(b) > 2 and len(a[-1]) > 1 and len(b[0]) > 1:
                n += 1
                k += (a[-1], b[0]) in T
    return k / n if n >= 8 else -1


def split(J, X0, X1, at=None):
    """share of the printed rows that leave the same strip near the middle empty, with print on both sides"""
    a, b = (int(X0 + 0.38 * (X1 - X0)), int(X0 + 0.62 * (X1 - X0))) if at is None else (max(0, at - 12), at + 12)
    w = 12
    cs = np.cumsum(np.pad(J[:, a:b].astype(np.int32), ((0, 0), (1, 0))), 1)
    f = (cs[:, w:] - cs[:, :-w]) == 0
    if not f.shape[1]:
        return 0
    n = 250
    row = J[:, X0:X1].sum(1) > 4
    best = 0
    for k in np.argsort(-f.mean(0))[:12]:
        x = a + int(k)
        both = (J[:, max(0, x - n) : x].sum(1) > 1) & (J[:, x + w : x + w + n].sum(1) > 1)
        best = max(best, float((both & f[:, k]).sum() / max(1, row.sum())))
    return best


def cols(a, l, dpi, old=(), strict=False):
    """whole-block reading of each column; full-width bands above and below the column rule read separately"""
    I = ink(a)
    H, W = I.shape
    K = dpi / 300
    I[: int(12 * K)] = 0
    I[-int(12 * K) :] = 0
    z = I.sum(0)
    xs = np.where(z > H * 0.012)[0]
    rs = np.where(I.sum(1) > 6 * K)[0]
    if len(xs) < 100:
        return []
    X0, X1, Y0, Y1 = int(xs[0]), int(xs[-1]) + 1, int(rs[0]), int(rs[-1]) + 1
    g = None
    # narrow empty strip, or printed rule, near the middle
    J = I[Y0:Y1]
    x0, x1 = int(X0 + 0.3 * (X1 - X0)), int(X0 + 0.7 * (X1 - X0))
    w = int(9 * K)
    c = J[:, x0:x1].astype(np.int32)
    cs = np.cumsum(np.pad(c, ((0, 0), (1, 0))), 1)
    e = ((cs[:, w:] - cs[:, :-w]) == 0).mean(0)
    x = int(0.06 * (X1 - X0))
    x += int(np.argmax(e[x : int(0.3 * (X1 - X0))]))
    rs_, rx, RU = rule(J, X0, X1, K)
    tracked = positions = None
    if rs_ >= .12:
        tracked, positions = trace_rule(J, rx, K)
        if tracked.mean() > .50:
            rs_ = max(rs_, tracked.mean())
    if rs_ > 0.35:  # a printed rule between the columns decides the place; take the clearest strip beside it
        lo, hi = max(0, rx - x0 - w - int(16 * K)), min(len(e), rx - x0 + int(16 * K))
        if hi > lo:
            x = lo + int(np.argmax(e[lo:hi]))
            g = rx
    if g is None and e[x] > 0.55:
        g = x0 + x + w // 2
    if strict and (g is None or rs_ <= 0.35 and split(J, X0, X1, g) < 0.4):
        return None
    if g is None:
        return [('body', crop(a, None, Y0, Y1, X0, X1, 20, l, dpi))]
    fr = ((cs[:, x + w] - cs[:, x]) == 0) | (RU if g == rx and rs_ > 0.35 else False)
    q = np.convolve(fr, np.ones(int(60 * K)) / int(60 * K), 'same') > 0.8
    body = []
    n = 0
    trace = None
    if g == rx and rs_ > 0.35:  # two columns wherever the printed rule runs, even if letters touch it
        near = (cs[:, min(cs.shape[1] - 1, rx - x0 + int(9 * K))] - cs[:, max(0, rx - x0 - int(9 * K))]) > 0
        q = np.zeros(len(J), bool)
        R_ = []
        n_ = int(20 * K)
        bl = [near[k : k + n_].mean() > 0.9 for k in range(0, len(J), n_)]
        for u, v in runs(np.array(bl)):
            u, v = u * n_, min(len(J), v * n_)
            if R_ and u - R_[-1][1] < 150 * K:
                R_[-1][1] = v
            else:
                R_.append([u, v])
        for u, v in R_:
            if v - u >= 100 * K:
                full = np.where(J[v : v + int(45 * K)].sum(1) > 0)[0]
                q[max(0, u - int(6 * K)) : min(len(J), v + (int(full[-1]) + 3 if len(full) else 0))] = 1
        if tracked is not None and tracked.sum() >= max(.35 * len(J), .80 * q.sum()) and (
            len(runs(tracked)) == 1 or tracked.sum() >= q.sum() - 60*K
        ):
            q, trace = tracked, positions
    segs = []
    p = 0
    for u, v in runs(q):
        if v - u < 120 * K:
            continue
        if u - p > 18 * K:
            segs.append((p, u, 0))
        segs.append((u, v, 1))
        p = v
    if len(J) - p > 18 * K:
        segs.append((p, len(J), 0))
    if not any(s[2] for s in segs):
        return None if strict else []
    for u, v, t in segs:
        for xa, xb in ([(X0, g), (g, X1)] if t else [(X0, X1)]):
            n += 1
            if not t and old:  # running heads: keep the first reading when it is as good
                o = [L for _, Q in old for _, L in Q if u + Y0 - 10 < (L[0][3] + L[0][5]) / 2 < v + Y0 + 10]
                new = crop(a, None, Y0 + u, Y0 + v, max(0, xa - 8), min(W, xb + 8), 20, l, dpi)
                ok = lambda L: not noise(L) and np.mean([w[1] for w in L]) >= 55
                o = [L for L in o if ok(L)]
                new = [(k, L) for k, L in new if ok(L)]
                if o and sum(map(lexscore, o)) >= sum(lexscore(L) for _, L in new):
                    body += [((n, 0, i), [list(w) for w in L]) for i, L in enumerate(o)]
                    continue
            if not t:
                if not old:
                    new = [
                        (k, L)
                        for k, L in crop(a, None, Y0 + u, Y0 + v, max(0, xa - 8), min(W, xb + 8), 20, l, dpi)
                        if not noise(L)
                    ]
                body += [((n, k[1], k[2]), L) for k, L in new]
                continue
            top, bottom = max(0, Y0 + u - 6), min(H, Y0 + v + 6)
            if trace is None:
                xa, xb = max(0, xa - (8 if xa == X0 else -int(2 * K))), min(W, xb + (8 if xb == X1 else -int(2 * K)))
                c = a[top:bottom, xa:xb]
            else:
                divider = trace[np.clip(np.arange(top,bottom)-Y0, u, v-1)]
                left = xa == X0
                xa = max(0,X0-8) if left else int(divider.min())
                xb = int(divider.max())+1 if left else min(W,X1+8)
                c = a[top:bottom, xa:xb].copy()
                for row, x in zip(c, divider-xa):
                    if left:
                        row[max(0,x-round(2*K)):] = 255
                    else:
                        row[:x+round(2*K)+1] = 255
            ta = angle(c) if v - u > 600 * K else 0
            bg = int(np.median(c[::5, ::5]))
            r = np.array(Image.fromarray(c).rotate(ta, resample=Image.BICUBIC, fillcolor=bg)) if abs(ta) >= 0.15 else c
            pg = [('x', [(k, [list(w) for w in L]) for k, L in column(r, l, dpi)])]
            if r is not c:
                back(pg, ta, c.shape[1], c.shape[0], r.shape[1], r.shape[0], 1)
            for k, L in pg[0][1]:
                for w in L:
                    w[2] += xa
                    w[4] += xa
                    w[3] += max(0, Y0 + u - 6)
                    w[5] += max(0, Y0 + u - 6)
                # marks read from the rule itself
                L = [
                    w
                    for w in L
                    if re.search(r'\w', w[0])
                    or not re.fullmatch(r'[|!_—–\-,.\[\]{}()]+', w[0])
                    or abs((w[2] + w[4]) / 2 - g) > 15 * K
                ]
                if L:
                    body.append(((n, k[1], k[2]), L))
    return [('body', body)]


def score(pg):
    return 100 * max(0, sum(lexscore(l) for _, L in pg for _, l in L))


def back(pg, t, w, h, W, H, s):
    """boxes from the straightened page back to the scan"""
    r = math.radians(t)
    C, S = math.cos(r), math.sin(r)
    for _, L in pg:
        for _, l in L:
            for q in l:
                x, y = (q[2] + q[4]) / 2 - W / 2, (q[3] + q[5]) / 2 - H / 2
                bx, by = C * x - S * y + w / 2, S * x + C * y + h / 2
                a, b = (q[4] - q[2]) / 2, (q[5] - q[3]) / 2
                q[2:6] = [(bx - a) * s, (by - b) * s, (bx + a) * s, (by + b) * s]
    return pg


def toks(pg):
    return [w[0] for _, L in pg for _, l in L for w in l]


def count(pg, V):
    """known words, junk; numbers and one- or two-letter Latin words count as neither"""
    k = j = 0
    for t in toks(pg):
        s = re.sub(r'^\W+|\W+$', '', t).lower()
        if s in V:
            k += 1
        elif re.fullmatch(r"[\d.,:;\-–]+|[a-z]{1,2}", s):
            pass
        else:
            j += 1
    return k, j


def worse(old, new, V):
    """V holds only words this job uses: with a full dictionary, garble on title pages passed as words"""
    a, b = count(old, V), count(new, V)
    return b[1] - a[1] > 0.5 * max(0, b[0] - a[0])  # ordinary dense pages stay under .36
