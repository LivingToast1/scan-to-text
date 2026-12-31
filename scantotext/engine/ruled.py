"""Index pages with three or more columns divided by printed lines."""

import numpy as np
from PIL import Image
from .ocrlib import tess, ink
from .columns import column


def rules(im, D, want):
    """the evenly spaced set of want-1 vertical lines that carries most printed rule"""
    h, w = im.shape
    k = im < min(165, float(np.median(im)) - 45)
    k = k | np.roll(k, 1, 1) | np.roll(k, -1, 1)
    n = int(D * 0.3)
    c = np.vstack([np.zeros((1, w), int), k.cumsum(0)])
    r = (c[n:] - c[:-n]) >= 0.95 * n
    s = np.minimum(r.mean(0), 0.6)
    X = np.where(ink(im).mean(0) > 0.02)[0]
    X = X if len(X) > 99 else np.arange(w)
    q_ = (X[-1] - X[0]) / want
    lo, hi = int(0.9 * q_), int(1.05 * q_) + 1  # spacing follows the width of the print
    M = np.array([s[max(0, x - 5) : x + 6].max() for x in range(w)])
    best = (0,)
    for d in range(lo, hi):
        for x in range(int(0.2 * w), int(0.8 * w) - (want - 2) * d):
            v = [M[x + q * d] for q in range(want - 1)]
            z = sum(v) + min(v)
            if z > best[0]:
                best = (z, x, d, v)
    if not best[0]:
        return [], None, []
    G = []
    for q in range(want - 1):
        x = best[1] + q * best[2]
        u = s[x - 5 : x + 6]
        G.append(x - 5 + int(np.average(np.arange(11), weights=u + 1e-6)))
    ys = [np.where(r[:, x - 3 : x + 4].any(1))[0] for x in G]
    ys = [y for y in ys if len(y)]
    return G, (min(y[0] for y in ys), max(y[-1] for y in ys) + n), [round(float(v), 2) for v in best[3]]


def read(m, lang, want, G, Y):
    """m: straightened page at 400 dpi; G,Y: rules found on the same page at 100 dpi"""
    bg = int(np.median(m[::5, ::5]))
    lo = np.array(Image.fromarray(m).resize((m.shape[1] // 4, m.shape[0] // 4), Image.BOX))
    y0, y1 = Y
    d = float(np.mean(np.diff(G)))
    L = max(0, int(G[0] - 1.12 * d))
    R = min(lo.shape[1], int(G[-1] + 1.12 * d))
    y0 = max(0, y0 - 4)
    xs = [L] + G + [R]
    body = []
    top = int(0.03 * lo.shape[0])
    H = m[top * 4 : y0 * 4, L * 4 : R * 4]
    if H.shape[0] > 40:
        for kk, l in tess(np.pad(H, 20, constant_values=bg), lang, 6, 400):
            body.append(
                (
                    (0,) + tuple(kk)[1:],
                    [
                        [q[0], q[1], q[2] - 20 + L * 4, q[3] - 20 + top * 4, q[4] - 20 + L * 4, q[5] - 20 + top * 4]
                        for q in l
                    ],
                )
            )
    e = min(lo.shape[0], y1 + 25)
    for n, (u, v) in enumerate(zip(xs, xs[1:]), 1):
        u2 = u * 4 + (8 if n > 1 else 0)
        v2 = v * 4 - (8 if n < want else 0)
        for kk, l in column(m[y0 * 4 : e * 4, u2:v2], lang, 400):
            l = [q for q in l if any(c.isalnum() for c in q[0]) or (u2 + 25 < (q[2] + u2 + q[4] + u2) / 2 < v2 - 25)]
            if l:
                body.append(
                    (
                        (n,) + tuple(kk)[1:],
                        [[q[0], q[1], q[2] + u2, q[3] + y0 * 4, q[4] + u2, q[5] + y0 * 4] for q in l],
                    )
                )
    return [('body', body)]


def find(m):
    """m: straightened page at 400 dpi -> (columns,rule places,rows) or None"""
    lo = np.array(Image.fromarray(m).resize((m.shape[1] // 4, m.shape[0] // 4), Image.BOX))
    best = None
    for want in (3, 4, 5):
        G, Y, V = rules(lo, 100, want)
        if G and Y and min(V) >= 0.25 and Y[1] - Y[0] > 0.35 * lo.shape[0]:
            best = (want, G, Y)
    return best
