"""Print on the scan that no recognised word covers."""

import numpy as np


def unc(im, pg, dpi, D=50):
    bg = np.median(im)
    I = im < bg - 70
    h, w = I.shape
    # 6pt cells holding a text-like amount of ink
    c = 4
    H, W = h // c, w // c
    Z = I[: H * c, : W * c].reshape(H, c, W, c).sum((1, 3))
    T = (Z >= 3) & (Z <= 15)
    M = np.zeros((H, W), bool)
    s = D / dpi / c
    for _, L in pg:
        for _, l in L:
            for q in l:
                M[max(0, int(q[3] * s) - 1) : int(q[5] * s) + 2, max(0, int(q[2] * s) - 2) : int(q[4] * s) + 3] = 1
    U = T & ~M
    # keep only dense patches: neighbourhood sum in 7x7 cells
    k = np.pad(U.astype(int), ((4, 3), (4, 3))).cumsum(0).cumsum(1)
    d = k[7:, 7:] - k[:-7, 7:] - k[7:, :-7] + k[:-7, :-7]
    U = U & (d[:H, :W] >= 22)
    return int(U.sum()), int(T.sum())


def missed(im, pg, dpi, D=100):
    """printed lines with no words over them: count of runs at least 70 pt long"""
    bg = np.median(im)
    I = im < bg - 70
    h, w = I.shape
    cy, cx = 3, 8
    # printed rules and edge shadows are not text
    n = 36
    k = np.pad(I.astype(np.int32), ((0, 0), (1, 0))).cumsum(1)
    f = (k[:, n:] - k[:, :-n]) >= n - 2
    g = np.pad(f.astype(np.int32), ((0, 0), (n, n))).cumsum(1)
    I = I & ~((g[:, n : n + w] - g[:, :w]) > 0)
    m_ = int(0.02 * h)
    I[:m_] = 0
    I[-m_:] = 0
    H, W = h // cy, w // cx
    Z = I[: H * cy, : W * cx].reshape(H, cy, W, cx).sum((1, 3))
    T = (Z >= 2) & (Z <= 20)
    M = np.zeros((H, W), bool)
    s = D / dpi
    for _, L in pg:
        for _, l in L:
            for q in l:
                M[
                    max(0, int(q[3] * s / cy)) : int(q[5] * s / cy) + 1,
                    max(0, int(q[2] * s / cx) - 1) : int(q[4] * s / cx) + 2,
                ] = 1
    U = T & ~M
    k = np.pad(U.astype(int), ((0, 0), (1, 0))).cumsum(1)
    n = 12
    if W <= n:
        return 0
    R = (k[:, n:] - k[:, :-n]) >= 10
    r = R.any(1)  # a row counts when 10 of 12 neighbouring cells hold uncovered print
    c = 0
    run = 0
    missed.at = []
    for y, v in enumerate(list(r) + [False]):
        if v:
            run += 1
        else:
            if 2 <= run:
                missed.at.append(((y - run) * cy * 72 / D, y * cy * 72 / D))
            if 2 <= run:
                c += max(1, round(run * cy / (D / 72 * 11)))
            run = 0
    return c
