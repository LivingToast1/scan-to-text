"""Justified edges of the main text, found from word boxes. Words beyond them are side notes, however close they are set."""

import re
import numpy as np


def edges(p, D):
    K = D / 300
    BL = [l for t, X in p if t == 'body' for _, l in X]
    sl = [
        ((l[-1][3] + l[-1][5]) - (l[0][3] + l[0][5])) / 2 / (l[-1][2] - l[0][2])
        for l in BL
        if len(l) > 4 and l[-1][2] - l[0][2] > 300 * K
    ]
    if len(sl) < 6:
        return None
    s = float(np.median(sl))
    W = [
        (i, w)
        for i, (t, X) in enumerate(p)
        if t in ('body', 'margin')
        for _, l in X
        for w in l
        if re.search(r'\w', w[0]) and w[1] > 25
    ]
    if len(W) < 60:
        return None
    A = np.array([[w[2], w[4], (w[3] + w[5]) / 2, w[5] - w[3], len(w[0]), p[i][0] == 'margin'] for i, w in W], float)
    y = A[:, 2] - s * A[:, 0]
    xs = s * A[:, 2]
    A[:, 0] += xs
    A[:, 1] += xs
    keep = A[:, 2] > A[:, 2].min() + 45 * K
    o = np.argsort(y)
    rows = np.zeros(len(A), int)
    r = 0
    ly = y[o[0]]
    for k in o:
        if y[k] - ly > 13 * K:
            r += 1
            ly = y[k]
        else:
            ly = 0.6 * ly + 0.4 * y[k]
        rows[k] = r
    X0, X1 = A[:, 0].min(), A[:, 1].max()
    tw = X1 - X0
    n = len(set(rows[keep]))
    L = A[:, 4] > 3
    O = {'s': s}

    def spike(col, lo, hi):
        best = (0, 0)
        for x in np.arange(lo, hi, 2 * K):
            m = keep & (abs(A[:, col] - x) < 7 * K)
            c = len(set(rows[m]))
            if c > best[0]:
                best = (c, x)
        m = keep & (abs(A[:, col] - best[1]) < 7 * K)
        return best[0] / max(n, 1), float(np.median(A[m, col])) if m.any() else 0

    fr, xr = spike(1, X0 + 0.6 * tw, X1 + 1)
    fl, xl = spike(0, X0 - 1, X0 + 0.4 * tw)
    hb = float(np.median(A[L & keep, 3])) if (L & keep).any() else 0
    O.update(R=(round(fr, 2), xr), L=(round(fl, 2), xl), n=n)
    mr = keep & (A[:, 0] > xr - 5 * K)
    ml = keep & (A[:, 1] < xl + 5 * K)
    isM = A[:, 5] > 0
    hm = float(np.median(A[isM & L, 3])) if (isM & L).sum() > 1 else 0
    O.update(
        small=round(hm / hb, 2) if hb else 0,
        nm=int(isM.sum()),
        R_in_body=int((mr & ~isM).sum()),
        L_in_body=int((ml & ~isM).sum()),
        body_in_M=int((isM & ~mr & ~ml).sum()),
        X=(X0, X1),
    )
    return O
