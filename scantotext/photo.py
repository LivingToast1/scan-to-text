"""Photographs of pages: find the page, take out the perspective, even out the light. Works on a copy; NumPy and Pillow only."""

import json, os
import numpy as np
from . import __version__
from PIL import Image, ImageFilter


def taken(im, path):
    """was this image made by a camera? (the photographs taken in the program itself are named photo_...)"""
    if os.path.basename(path).startswith('photo_'):
        return True
    try:
        e = im.getexif()
    except Exception:
        return False
    x = e.get_ifd(0x8769) if e else {}
    return bool(
        e and (e.get(271) or e.get(272)) and (x.get(0x829A) or x.get(0x920A) or x.get(0x829D))
    )  # exposure time, focal length or aperture


def sideways(im):
    """Return a supported quarter-turn, not a guess from the aspect ratio."""
    if im.width <= im.height or im.height < 900:
        return 0
    from .engine.ocrlib import tess
    import subprocess

    sample = im.copy()
    sample.thumbnail((2400, 2400))
    x, y = sample.width // 2, sample.height // 2
    r = min(500, x, y)
    crop = np.asarray(even(sample.crop((x - r, y - r, x + r, y + r))))

    def score(turn):
        rows = tess(np.rot90(crop, turn), 'eng', 6, 300)
        return sum(w[1] >= 75 and sum(c.isalpha() for c in w[0]) >= 3 for _, line in rows for w in line)

    try:
        current = score(0)
        if current >= 15:
            return 0
        left, right = score(1), score(3)
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return 0
    if max(left, right) < max(20, 4 * current, 2 * min(left, right)):
        return 0
    return 90 if left > right else 270


def uneven(im, rotated=False):
    """does this grey image without camera data look like a photograph of a page? Uneven light on the paper, or a page seen at an angle on a darker table; scans have neither"""
    if min(im.size) < 600:
        return False
    k = max(im.size) / 300
    s = (
        im.resize((max(1, round(im.width / k)), max(1, round(im.height / k))), Image.BOX)
        .filter(ImageFilter.MaxFilter(9))
        .filter(ImageFilter.MedianFilter(9))
    )
    a = np.asarray(s, float)
    h, w = a.shape
    c = a[h // 8 : -(h // 8), w // 8 : -(w // 8)]
    lo, hi = np.percentile(c, [8, 92])
    step = float(
        np.percentile(
            np.abs(
                np.diff(
                    np.asarray(s.filter(ImageFilter.GaussianBlur(4)), float)[h // 8 : -(h // 8), w // 8 : -(w // 8)],
                    axis=1,
                )
            ),
            90,
        )
    )
    if lo < 0.8 * hi and lo > 0.15 * hi and step > 0.15 and (np.abs(c - np.median(c)) > 0.06 * hi).mean() > 0.3:
        return True
    Q = corners(im)
    if Q is None:
        return False
    P = Q * [im.width, im.height]
    e = np.roll(P, -1, 0) - P
    t = np.degrees(np.arctan2(e[:, 1], e[:, 0]))
    t = (t + 45) % 90 - 45
    ins = np.minimum(Q, 1 - Q)
    if rotated and np.ptp(t) > 3 and (ins > 0.04).any():
        return True
    return bool(np.ptp(t) > 1.5 and (ins > 0.015).sum() >= 4)


def flat(im):
    """a drawn page, such as a flyer made on a computer, has one exact shade over much of it; paper before a camera never does"""
    im = im.copy()
    im.thumbnail((1200, 1200))
    a = np.asarray(im)
    return bool(np.convolve(np.bincount(a.ravel(), minlength=256), np.ones(5)).max() > 0.4 * a.size)


def looks(im, rotated=False):
    if flat(im):
        return False
    return uneven(im, rotated) and (rotated or pitch(even(im)) > 0)


def otsu(a):
    h = np.bincount(a.ravel(), minlength=256).astype(float)
    w = h.cumsum()
    m = (h * np.arange(256)).cumsum()
    W = w[-1]
    M = m[-1]
    with np.errstate(all='ignore'):
        v = np.nan_to_num((M * w - W * m) ** 2 / (w * (W - w)))
    return int(v.argmax())


def blob(B):
    """the connected part of B that holds most of the middle of the picture"""
    h, w = B.shape
    s = np.zeros_like(B)
    s[h * 2 // 5 : h * 3 // 5, w * 2 // 5 : w * 3 // 5] = B[h * 2 // 5 : h * 3 // 5, w * 2 // 5 : w * 3 // 5]
    while 1:
        n = s.copy()
        for ax in (0, 1):  # spread along whole runs, first down the columns, then along the rows
            b = B if ax else B.T
            q = n if ax else n.T
            st = b & ~np.pad(b, ((0, 0), (1, 0)))[:, :-1]
            idx = np.where(b, st.cumsum(1), 0) + np.arange(b.shape[0])[:, None] * (b.shape[1] + 1)
            hit = np.zeros(b.shape[0] * (b.shape[1] + 1) + 1, bool)
            hit[idx[q & b]] = True
            f = hit[idx] & b
            n = f if ax else f.T
        if (n == s).all():
            return s
        s = n


def line(t, v):
    """robust straight line v=a*t+b"""
    best = None
    R = np.random.default_rng(1)
    for _ in range(200):
        i, j = R.integers(0, len(t), 2)
        if abs(t[i] - t[j]) < len(t) * 0.2:
            continue
        a = (v[j] - v[i]) / (t[j] - t[i])
        g = np.abs(v - a * t - (v[i] - a * t[i])) < 2.5
        if best is None or g.sum() > best.sum():
            best = g
    if best is None or best.sum() < 8:
        return None
    a, b = np.polyfit(t[best], v[best], 1)
    return a, b, best.mean()


def corners(im):
    """the four corners of the page (top left, top right, bottom right, bottom left) as shares of width and height, or None when it is not clear"""
    k = 480 / max(im.size)
    s = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BOX)
    s = s.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.MinFilter(7)).filter(ImageFilter.GaussianBlur(1.5))
    a = np.array(s)
    h, w = a.shape
    t = otsu(a)
    C = [t]
    d = a[a <= t]
    u = a[a > t]  # a shadow across the page needs a lower limit, a pale table a higher one
    if len(d) > 0.1 * a.size:
        C.append(otsu(d))
    if len(u) > 0.1 * a.size:
        C.append(otsu(u))
    C += [(C[0] + c) // 2 for c in C[1:]]
    best = None
    for t in C:
        q = frame(blob(a > t), w, h)
        if q and (best is None or q[0] > best[0]):
            best = q
    return (best[1] + 0.5) / [w, h] if best else None


def frame(m, w, h):
    """-> (quality, four corners) of the page-shaped area m, or None"""
    if not 0.2 < m.mean() < 0.985:
        return None
    c = np.where(m.sum(0) > 0.25 * m.sum(0).max())[0]
    r = np.where(m.sum(1) > 0.25 * m.sum(1).max())[0]
    ry = r[(r > r[0] + 0.06 * len(r)) & (r < r[-1] - 0.06 * len(r))]
    cx = c[(c > c[0] + 0.06 * len(c)) & (c < c[-1] - 0.06 * len(c))]
    if len(ry) < 40 or len(cx) < 40:
        return None
    L = line(ry, m[ry].argmax(1))
    R = line(ry, w - 1 - m[ry][:, ::-1].argmax(1))
    T = line(cx, m[:, cx].argmax(0))
    D = line(cx, h - 1 - m[::-1][:, cx].argmax(0))
    if any(q is None or q[2] < 0.45 for q in (L, R, T, D)):
        return None
    X = lambda V, H: ((lambda yy: (V[0] * yy + V[1], yy))((H[0] * V[1] + H[1]) / (1 - H[0] * V[0])))
    Q = np.array([X(L, T), X(R, T), X(R, D), X(L, D)])
    e = np.roll(Q, -1, 0) - Q
    n = np.hypot(*e.T)
    ar = abs(np.dot(Q[:, 0], np.roll(Q[:, 1], -1)) - np.dot(Q[:, 1], np.roll(Q[:, 0], -1))) / 2
    ang = [np.degrees(np.arccos(np.clip(np.dot(-e[i - 1], e[i]) / (n[i - 1] * n[i]), -1, 1))) for i in range(4)]
    if (
        ar < 0.2 * w * h
        or min(ang) < 62
        or max(ang) > 118
        or min(n[0], n[2]) / max(n[0], n[2]) < 0.6
        or min(n[1], n[3]) / max(n[1], n[3]) < 0.6
        or (Q < -0.08 * max(w, h)).any()
        or (Q[:, 0] > 1.08 * w).any()
        or (Q[:, 1] > 1.08 * h).any()
    ):
        return None
    im2 = Image.new('1', (w, h))
    from PIL import ImageDraw

    ImageDraw.Draw(im2).polygon([tuple(p) for p in Q], fill=1)
    P = np.array(im2)
    if (m & P).sum() < 0.8 * P.sum() or (m & P).sum() < 0.8 * m.sum():
        return None
    return min(q[2] for q in (L, R, T, D)) + (m & P).sum() / (m | P).sum() + 0.3 * ar / (w * h), Q


def warp(im, Q):
    """the four corners become a rectangle"""
    Q = Q * [im.width, im.height]
    n = np.hypot(*(np.roll(Q, -1, 0) - Q).T)
    W, H = round(max(n[0], n[2])), round(max(n[1], n[3]))
    A = []
    b = []
    for (X, Y), (x, y) in zip([(0, 0), (W, 0), (W, H), (0, H)], Q):
        A += [[X, Y, 1, 0, 0, 0, -x * X, -x * Y], [0, 0, 0, X, Y, 1, -y * X, -y * Y]]
        b += [x, y]
    return im.transform(
        (W, H),
        Image.PERSPECTIVE,
        tuple(np.linalg.solve(np.array(A, float), np.array(b, float))),
        Image.BICUBIC,
        fillcolor=255,
    )


def paper(im):
    """the light on the paper at each spot"""
    k = max(im.size) / 600
    s = (
        im.resize((max(1, round(im.width / k)), max(1, round(im.height / k))), Image.BOX)
        .filter(ImageFilter.MaxFilter(9))
        .filter(ImageFilter.MedianFilter(9))
        .filter(ImageFilter.GaussianBlur(6))
    )
    L = np.asarray(s.resize(im.size, Image.BICUBIC), np.float32)
    return np.maximum(L, max(16, 0.3 * float(np.percentile(L[::8, ::8], 90))))


def even(im):
    """divide by the light on the paper, so that shadows go and the paper is white"""
    g = np.asarray(im, np.float32) / paper(im)
    d = float(np.percentile(g[::4, ::4], 1))
    d = min(d, 0.6)
    g -= d
    g /= 0.93 - d
    g *= 255
    return Image.fromarray(np.clip(g, 0, 255, out=g).astype(np.uint8))


def _fold_maxima(q, f):
    """Cyclic maxima 3 through f-1 pixels away, without a stack of shifted images."""
    w = q.shape[1]
    padded = np.pad(q, ((0, 0), (f - 1, f - 1)), mode='wrap')
    windows = np.lib.stride_tricks.sliding_window_view(padded, f - 3, axis=1)
    return windows[:, :w].max(-1), windows[:, -w:].max(-1)


def binding(im):
    """the fold beside a facing page -> (side of the facing page, place of the fold for each row as a share of the width), or None.
    The fold is an unbroken dark line from top to bottom, with shade or a step in the light beside it; a printed rule has neither
    """
    k = im.height / 800
    W = max(1, round(im.width / k))
    a = np.asarray(im.resize((W, 800), Image.BOX), np.float32)
    h, w = a.shape
    n = 10
    if w < 200:
        return None
    y = np.arange(int(0.1 * h), int(0.92 * h))
    y = y[: len(y) // n * n]
    T = (y - y[0]) / (y[-1] - y[0]) - 0.5
    f = max(6, round(0.05 * w))
    r = np.arange(w) / w
    best = None
    for d in range(-int(0.16 * w), int(0.16 * w) + 1, 2):
        X = np.arange(w)[None] + np.round(T * d).astype(int)[:, None]
        ok = ((X >= 3) & (X < w - 3)).all(0) & (r > 0.025) & (r < 0.975)
        q = np.percentile(
            a[y[:, None], X.clip(0, w - 1)].reshape(n, -1, w), 85, axis=1
        )  # the paper between the lines of print
        L, R = _fold_maxima(q, f)
        t = np.minimum(np.minimum(np.roll(q, 1, 1), q), np.roll(q, -1, 1))
        D = 1 - t / np.maximum(np.minimum(L, R), 1)
        z = np.where(ok, np.median(D, 0) + np.sort(D, 0)[2], -1)
        i = int(z.argmax())
        if best is None or z[i] > best[0]:
            best = (z[i], i, d, np.median(q, 0), D[:, i])
    z, i, d, A, D = best
    if z < 0.5 or (D > 0.15).sum() < 8:
        return None
    g = lambda c: float(A[max(0, c - 1) : min(w, c + 2)].max())
    s = max(1, round(0.012 * w)) + 2
    far = f - 1
    l1, l2, r1, r2 = g(max(0, i - s)), g(max(0, i - far)), g(min(w - 1, i + s)), g(min(w - 1, i + far))
    if max(abs(l1 - r1) / max(l1, r1, 1), 1 - l1 / max(l2, 1), 1 - r1 / max(r2, 1)) < 0.04:
        return None
    b = max(2, round(0.015 * w))
    P = []  # the fold may be slightly bowed: its darkest place in each stretch
    for q in np.array_split(y, n * 2):
        c = i + int(round(((q.mean() - y[0]) / (y[-1] - y[0]) - 0.5) * d))
        x0 = max(0, c - b)
        P.append((q.mean(), x0 + int(np.percentile(a[q, x0 : c + b + 1], 70, axis=0).argmin())))
    P = np.array(P)
    e = P[:, 1] - np.polyval(np.polyfit(P[:, 0], P[:, 1], 1), P[:, 0])
    P = P[np.abs(e) <= np.abs(e).mean() * 2 + 1]
    F = np.polyfit(P[:, 0] / h, P[:, 1] / w, 2 if len(P) > 12 else 1)
    return ('left' if i < w / 2 else 'right'), np.polyval(F, (np.arange(im.height) + 0.5) / im.height)


def cut(im, B):
    """the facing page beyond the fold is cut off; every row is stretched to the same width, so that the fold stands upright"""
    side, x = B
    w, h = im.size
    m = 0.004
    X = np.interp(np.linspace(0, 1, 33), (np.arange(h) + 0.5) / h, x)
    X = X - m if side == 'right' else X + m
    X = X.clip(0, 1) * w
    W = round(float(X.max() if side == 'right' else w - X.min()))
    gy = np.linspace(0, h, 33).round().astype(int)
    M = []
    for t, b, u, v in zip(gy, gy[1:], X, X[1:]):
        l = (0, 0, u, v) if side == 'right' else (u, v, w, w)
        M.append(
            (
                (0, int(t), W, int(b)),
                (float(l[0]), float(t), float(l[1]), float(b), float(l[3]), float(b), float(l[2]), float(t)),
            )
        )
    return im.transform((W, h), Image.MESH, M, Image.BICUBIC, fillcolor=255)


def pitch(im):
    """distance of the text lines in pixels, or 0; looked for in many small fields, so that pictures and columns do not hide it"""
    k = max(1, im.height / 1600)
    a = 255 - np.asarray(im.resize((max(1, round(im.width / k)), max(1, round(im.height / k))), Image.BOX), np.float32)
    h, w = a.shape
    V = []
    if h < 120:
        return 0
    H = max(110, h // 5)
    N = max(8, min(24, w // 50))
    for t in range(0, h - H + 1, max(1, H // 2)):
        for i in range(N):
            r = a[t : t + H, w * i // N : w * (i + 1) // N].mean(1)
            r = r - np.convolve(np.pad(r, 30, 'edge'), np.ones(61) / 61, 'valid')
            n = len(r)
            f = np.fft.rfft(r, 2 * n)
            c = np.fft.irfft(f * np.conj(f))[: n // 2] / (np.arange(n, n - n // 2, -1) / n)
            if c[0] < 60 * n:
                continue  # blank paper
            c = c / c[0]
            P = [j for j in range(8, len(c) - 1) if c[j] > c[j - 1] and c[j] >= c[j + 1] and c[j] > 0.3]
            if P:
                q = max(c[j] for j in P)
                V.append(next(j for j in P if c[j] > 0.6 * q))
    if len(V) < 6:
        return 0
    V = np.array(V, float)
    n = [(np.abs(V - v) < 0.12 * v).sum() for v in V]
    m = V[int(np.argmax(n))]
    g = V[np.abs(V - m) < 0.12 * m]
    return float(np.median(g)) * k if len(g) >= max(6, 0.35 * len(V)) else 0


def widen(im, side, a=0.8, c=0.04):
    """print that runs down into the binding is seen from the side and looks narrow: the last strip is drawn out again"""
    w, h = im.size
    x = np.linspace(0, 1, 400)
    f = 1 + a * np.exp((x - 1) / c)
    X = np.concatenate([[0], np.cumsum((f[1:] + f[:-1]) / 2 * np.diff(x))])
    W = round(w * X[-1])
    g = np.linspace(0, W, 81).round().astype(int)
    s = np.interp(g / w, X, x) * w
    if side == 'left':
        g = W - g[::-1]
        s = w - s[::-1]
    return im.transform(
        (W, h),
        Image.MESH,
        [((int(p), 0, int(q), h), (u, 0, u, h, v, h, v, 0)) for p, q, u, v in zip(g, g[1:], s, s[1:])],
        Image.BICUBIC,
    )


def edge(a):
    r = a.mean(1)
    return float(np.square(np.diff(r)).sum())


def flatten(im, p, side=None):
    """follow the text lines from strip to strip and pull them level; p: distance of the lines; side: where the page bends into the binding"""
    k = max(1, im.height / 1600)
    a = (np.asarray(im.resize((max(1, round(im.width / k)), max(1, round(im.height / k))), Image.BOX)) < 140).astype(
        np.float32
    )
    h, w = a.shape
    N = max(16, min(40, w // 28))
    xs = np.linspace(0, w, N + 1).astype(int)
    S = max(3, int(0.4 * p / k))
    H = int(max(6 * p / k, h / 6))
    ys = np.arange(H // 2, h - H // 2 + 1, max(1, H // 2))
    D = []
    c = np.stack([a[:, xs[i] : xs[i + 1]].mean(1) for i in range(N)])
    c[c > 0.75] = 0
    c = (np.pad(c, ((0, 0), (1, 1)), 'edge')[:, :-2] + c + np.pad(c, ((0, 0), (1, 1)), 'edge')[:, 2:]) / 3
    for y in ys:
        t = y - H // 2
        b = c[:, max(0, t) : t + H]
        n = b.shape[1]
        for i in range(N - 1):
            u = b[i] - b[i].mean()
            v = b[i + 1] - b[i + 1].mean()
            q = np.sqrt((u @ u) * (v @ v))
            if b[i].mean() < 0.03 or b[i + 1].mean() < 0.03 or q <= 0:
                continue
            C = [(u[max(0, -z) : n - max(0, z)] @ v[max(0, z) : n - max(0, -z)]) / q for z in range(-S, S + 1)]
            j = int(np.argmax(C))
            if C[j] < 0.45 or j in (0, 2 * S):
                continue
            z = j - S + 0.5 * (C[j - 1] - C[j + 1]) / (C[j - 1] - 2 * C[j] + C[j + 1] - 1e-9)
            D.append((xs[i + 1] / w * 2 - 1, y / h * 2 - 1, z / ((xs[min(N, i + 2)] - xs[i]) / 2) * w / 2, C[j]))
    if len(D) < 40:
        return im, False
    x, y, z, q = np.array(D).T
    x0, x1 = np.percentile(x, [1, 99])
    y0, y1 = y.min(), y.max()
    E = [(i, j) for i in range(6) for j in range(3) if i + j < 6]
    u = dict(left=-1, right=1).get(side)
    F = lambda x, y: np.stack(
        [x**i * y**j for i, j in E]
        + ([np.exp((x * u - 1) / c) * y**j for c in (0.08, 0.2) for j in range(3)] if u else []),
        -1,
    )
    A = F(x, y)
    W = q.copy()
    R = np.diag(
        [0.02 * len(D) * 0.02 * (1 + i + j) ** 2 if i + j else 0 for i, j in E] + [0.0004 * len(D)] * (6 if u else 0)
    )
    for _ in range(12):
        g = np.linalg.solve(A.T @ (A * W[:, None]) + R, A.T @ (W * z))
        e = np.abs(z - A @ g)
        W = q / (1 + (e / (1.5 * np.median(e) + 1e-6)) ** 2)
    X = np.linspace(-1, 1, 65)
    Y = np.linspace(-1, 1, 25)
    G = F(*np.meshgrid(X.clip(x0, x1), Y.clip(y0, y1))) @ g
    V = np.concatenate([np.zeros((25, 1)), np.cumsum((G[:, 1:] + G[:, :-1]) / 2 * (X[1] - X[0]), 1)], 1)
    V -= V[:, 32:33]
    V *= k
    V -= np.median(V, 1, keepdims=True)
    if np.abs(V).max() > 0.2 * im.height or np.abs(V).max() < 0.1 * p:
        return im, False
    gx = np.linspace(0, im.width, 65).round().astype(int)
    gy = np.linspace(0, im.height, 25).round().astype(int)
    M = []
    for j in range(24):
        for i in range(64):
            M.append(
                (
                    (gx[i], gy[j], gx[i + 1], gy[j + 1]),
                    (
                        gx[i],
                        gy[j] + V[j, i],
                        gx[i],
                        gy[j + 1] + V[j + 1, i],
                        gx[i + 1],
                        gy[j + 1] + V[j + 1, i + 1],
                        gx[i + 1],
                        gy[j] + V[j, i + 1],
                    ),
                )
            )
    o = im.transform(im.size, Image.MESH, [(b, tuple(map(float, q))) for b, q in M], Image.BICUBIC, fillcolor=255)
    o2 = (np.asarray(o.resize((w, h), Image.BOX)) < 140).astype(np.float32)
    return (o, True) if edge(o2) > 1.05 * edge(a) else (im, False)


def page(im):
    """grey photograph -> (page, dots per inch as if printed at ordinary size, notes)"""
    Q = corners(im)
    raw = im
    im = warp(im, Q) if Q is not None else im
    B = binding(im)
    im = even(im)
    side = None
    two = False
    if B:
        two = abs(float(np.median(B[1])) - 0.5) < 0.1  # a fold in the middle: two whole pages
        if not two:
            im = cut(im, B)
            side = B[0]
    elif Q is not None:  # the outline of the page may have left the facing page out already
        B = binding(raw)
        if B:
            x = float(np.median(B[1]))
            side = (
                B[0] if (Q[1:3, 0].mean() < x + 0.03 if B[0] == 'right' else Q[[0, 3], 0].mean() > x - 0.03) else None
            )
    p = pitch(im)
    flat = False
    # Tables and mixed type sizes may have no dominant line spacing.
    # Use a trial search radius only. flatten rejects sparse matches and
    # requires stronger horizontal edges; never infer DPI from this guess.
    if not p and not two and Q is not None and min(im.size) >= 900:
        for _ in range(2):
            im, changed = flatten(im, im.height / 60)
            if not changed:
                break
            flat = True
            p = pitch(im)
            if p:
                break
    for t in [side] * 4 if side else (None, None, 'left', 'right'):  # each round takes what the last left over
        if p:
            im, f = flatten(im, p, t)
            flat |= f
            p = pitch(im) or p
    if side and p:
        im = widen(im, side)
    d = im.height / 9.5
    if p:
        d = min(max(p * 6, im.height / 14), im.height / 1.5)  # lines of a book stand about a sixth of an inch apart
    return (
        im,
        d,
        dict(found=Q is not None, lines=bool(p), flat=flat, facing=side is not None, two=two, sharp=sharp(im, d)),
    )


def colour(im, d, g):
    """colour photograph -> the page in colour, at the size of its grey page g with d dots per inch: perspective, facing page and
    shadows are taken out as there, but lines that curve towards the binding stay as they are"""
    if max(im.size) > 5200:
        im.thumbnail((5200, 5200), Image.LANCZOS)
    k = im.convert('L')
    Q = corners(k)
    if Q is not None:
        k, im = warp(k, Q), warp(im, Q)
    B = binding(k)
    a = np.asarray(im, np.float32) * np.minimum(250 / paper(k), 2.2)[..., None]  # ink and colours keep their depth
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if B and abs(float(np.median(B[1])) - 0.5) >= 0.1:
        im = cut(im, B)
    return im, d * im.height / g.height


def sharp(im, d):
    """steepness of the letter edges at reading size; below about 60 the print is blurred"""
    z = 300 / d
    a = np.asarray(im.resize((max(1, round(im.width * z)), max(1, round(im.height * z))), Image.LANCZOS), np.int16)
    g = np.abs(np.diff(a, axis=1))
    return float(np.percentile(g, 99))


def save(f, im, d, note):
    """the prepared page beside the photograph; the notes come last, so that they vouch for a complete picture"""
    try:
        im.save(f + '.page~', 'JPEG', quality=95)
        os.replace(f + '.page~', f + '.page')
        with open(f + '.note~', 'w') as o:
            json.dump([__version__, float(d), note], o)
        os.replace(f + '.note~', f + '.note')
    except OSError:
        pass  # no space: it is prepared again when needed


def load(f):
    try:
        with open(f + '.note') as i:
            v, d, note = json.load(i)
        if v != __version__:
            return None
        with Image.open(f + '.page') as im:
            return im.convert('L'), d, note
    except (OSError, ValueError):
        return None
