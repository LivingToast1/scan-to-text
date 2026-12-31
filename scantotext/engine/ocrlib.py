"""Page reading: layout, footnote columns, marginal notes beside the justified text edge, watermark removal."""

import contextlib, os, re, subprocess, tempfile, threading, time
import numpy as np
from .edges import edges
from ..packs import options as pack_options

os.environ['OMP_THREAD_LIMIT'] = '1'  # one core per Tesseract process; workers supply the parallelism
TESS = os.environ.get('SCANTOTEXT_TESSERACT', 'tesseract')
MARK = re.compile(r'igitize|Goog|oogle')


def runs(b):
    d = np.diff(np.concatenate([[0], b.astype(np.int8), [0]]))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def ink(a):
    s = max(1, a.shape[0] // 400)
    bg = np.median(a[::s, ::s])
    return a < min(bg - 55, bg * 0.72)


ROW = 5  # level of a word in Tesseract's table


def _pnm(a):
    return b'P5\n%d %d\n255\n' % (a.shape[1], a.shape[0]) + a.tobytes()


_limit = threading.local()


@contextlib.contextmanager
def within(seconds):
    """readings started inside, on this thread, raise subprocess.TimeoutExpired once the time is up"""
    _limit.end = time.monotonic() + seconds
    try:
        yield
    finally:
        _limit.end = None


def _run(source, data, lang, psm, dpi):
    """start Tesseract once -> {picture number: [(line key,[[word,confidence,x0,y0,x1,y1]])]}"""
    end = getattr(_limit, 'end', None)
    r = subprocess.run(
        [
            TESS,
            source,
            '-',
            *pack_options(TESS, lang),
            '-l',
            lang,
            '--dpi',
            str(dpi),
            '--psm',
            str(psm),
            '-c',
            'thresholding_method=2',
            '-c',
            'tessedit_create_tsv=1',
        ],
        input=data,
        capture_output=True,
        timeout=None if end is None else max(0.01, end - time.monotonic()),
    )
    if r.returncode or b'level' not in r.stdout[:40]:
        raise RuntimeError('tesseract: ' + r.stderr.decode('utf8', 'replace')[-200:])
    pages = {}
    for row in r.stdout.decode('utf8', 'replace').split('\n')[1:]:
        f = row.split('\t')
        if len(f) < 12 or f[0] != str(ROW) or not f[11].strip():
            continue
        x, y, w, h = map(int, f[6:10])
        pages.setdefault(int(f[1]), {}).setdefault((int(f[2]), int(f[3]), int(f[4])), []).append(
            [f[11], round(float(f[10])), x, y, x + w, y + h]
        )
    return {n: list(L.items()) for n, L in pages.items()}


def tess(a, lang, psm, dpi=300):
    """read one greyscale picture -> [(line key, words)]"""
    return _run('-', _pnm(a), lang, psm, dpi).get(1, [])


def tess_many(pictures, lang, psm, dpi=300):
    """read many small pictures with one start of Tesseract, which loads its language data only once; same results as tess() on each"""
    if len(pictures) < 2:
        return [tess(a, lang, psm, dpi) for a in pictures]
    with tempfile.TemporaryDirectory(prefix='stt') as d:
        names = [os.path.join(d, f'{i}.pgm') for i in range(len(pictures))]
        for n, a in zip(names, pictures):
            with open(n, 'wb') as f:
                f.write(_pnm(a))
        r = _run('-', ('\n'.join(names) + '\n').encode(), lang, psm, dpi)
    return [r.get(i + 1, []) for i in range(len(pictures))]


def gutter(I, X0, X1, Y0, Y1, K=1):
    w = int(17 * K)
    J = I[Y0:Y1]
    TW = X1 - X0
    x0 = int(X0 + 0.33 * TW)
    x1 = int(X0 + 0.67 * TW)
    c = np.cumsum(np.pad(J[:, x0 : x1 + w].astype(np.int32), ((0, 0), (1, 0))), 1)
    s = (c[:, w:] - c[:, :-w]) <= 0
    best = (0,)
    for j in range(0, s.shape[1], 3):
        x = x0 + j + w // 2
        col = s[:, j]
        rr = [(a, b) for a, b in runs(col) if b - a >= 75 * K]
        if not rr:
            continue
        both = (J[:, max(0, x - int(160 * K)) : x - 6].sum(1) > 1) & (J[:, x + 6 : x + int(160 * K)].sum(1) > 1)
        cs = np.concatenate([[0], np.cumsum(both)])
        for a, b in rr:
            sc = cs[b] - cs[a]
            if sc <= best[0] or sc < 55 * K:
                continue
            qq = np.where(both[a:b])[0]
            last = a + qq[-1]
            if len(J) - last > 260 * K and last - a - qq[0] < 450 * K:
                continue
            if sc > best[0]:
                best = (sc, a, b, x, both[a:b])
    if best[0] < 55 * K:
        return None
    sc, a, b, x, both = best
    q = np.where(both)[0]
    if both[q[0] : q[-1] + 1].mean() < 0.4:
        return None
    t = a + q[0]
    blank = J[:, X0 : X1 + 1].sum(1) <= 2
    if t > 0 and not blank[t - 1] and a + q[0] - a < 3:
        while t < b and not blank[t]:
            t += 1
    e = b
    return int(t + Y0), int(e + Y0), int(x)


def yc(l):
    return float(np.median([(w[3] + w[5]) / 2 for w in l]))


def _overlaps(centers, distance):
    """Count nearby pairs, keeping the original strict distance cutoff."""
    ordered = sorted(centers)
    start = total = 0
    for end, y in enumerate(ordered):
        while start < end and y - ordered[start] >= distance:
            start += 1
        total += end - start
    return total


def crop(a, hi, y0, y1, x0, x1, pad, lang, dpi):
    """read a region alone, from the sharper image when given; boxes returned in page coordinates"""
    s = 1.0
    src = a
    if hi is not None:
        s = hi.shape[0] / a.shape[0]
        src = hi
    c = np.pad(
        src[int(y0 * s) : int(y1 * s), int(x0 * s) : int(x1 * s)], pad, constant_values=int(np.median(a[::7, ::7]))
    )
    r = tess(c, lang, 6, round(dpi * s))
    for _, l in r:
        for w in l:
            w[2] = (w[2] - pad) / s + x0
            w[4] = (w[4] - pad) / s + x0
            w[3] = (w[3] - pad) / s + y0
            w[5] = (w[5] - pad) / s + y0
    return r


def page(a, lang, dpi=400, hi=None, notes=True, cols=True, mark=True):
    """a: greyscale page -> list of (tag,lines). notes: side notes apart; cols: footnote columns apart; mark: drop library watermarks"""
    K = dpi / 300
    low = 0.9 * a.shape[0]
    if a.std() < 4:
        return []
    full = [
        (k, l)
        for k, l in tess(a, lang, 3, dpi)
        if not (mark and l[0][3] > low and MARK.search(' '.join(w[0] for w in l)))
        and re.search(r'\w', ''.join(w[0] for w in l))
        and not (max(w[1] for w in l) < 35 and sum(len(w[0]) for w in l) < 4)
    ]
    W = [w for _, l in full for w in l]
    if not W:
        return []
    good = [w for w in W if w[1] > 40 and len(w[0]) > 1]
    if len(good) < 12:
        return [('body', full)]
    I = ink(a)
    X0 = min(w[2] for w in good)
    X1 = max(w[4] for w in good)
    Y0 = min(w[3] for w in good)
    Y1 = max(w[5] for w in good if 'oogle' not in w[0]) if any('oogle' not in w[0] for w in good) else a.shape[0]
    # body edges: modal line starts/ends weighted by ink density
    den = I[Y0:Y1, X0 : X1 + 1].mean(0)
    den = np.convolve(den, np.ones(9) / 9, 'same')
    md = np.median(den[len(den) // 5 : -len(den) // 5])
    ok = np.where(den > 0.55 * md)[0]
    if not len(ok):
        return [('body', full)]
    L, R = int(X0 + ok[0]), int(X0 + ok[-1])
    out = []
    g = gutter(I, X0, X1 + 1, Y0, min(Y1 + 6, a.shape[0]), K) if cols else None
    foot = []
    if g:
        t, e, x = g
        ls = [l for _, l in full if (l[0][3] + l[0][5]) / 2 > t and (l[0][3] + l[0][5]) / 2 < e]
        q = edges([('body', full)], dpi)
        if (
            q
            and min(q['L'][0], q['R'][0]) >= 0.42
            and e - t < 170 * K
            and abs(x + q['s'] * (t + e) / 2 - (q['L'][1] + q['R'][1]) / 2) > 0.04 * (q['R'][1] - q['L'][1])
        ):
            ls = []  # short gap off centre: chance alignment of word spaces, not columns
        cross = sum(1 for l in ls if any(w[4] < x + 5 for w in l) and any(w[2] > x - 5 for w in l))
        ls.sort(key=yc)
        ab = sorted(yc(l) for _, l in full if yc(l) < t and l[-1][4] - l[0][2] > 0.6 * (R - L))
        dd = [q - p for p, q in zip(ab, ab[1:]) if q - p > 15 * K]
        bp = float(np.median(dd)) if len(dd) > 3 else 0
        small = False
        if ls and e - t <= 450 * K and bp:
            while len(ls) > 2 and yc(ls[1]) - yc(ls[0]) > 0.89 * bp:
                ls = ls[1:]
                t = int(min(w[3] for w in ls[0]) - 4 * K)
            pi = [yc(q) - yc(p) for p, q in zip(ls, ls[1:]) if yc(q) - yc(p) > 12 * K]
            small = bool(pi) and float(np.median(pi)) < 0.89 * bp and len(ls) > 1
            cross = sum(1 for l in ls if any(w[4] < x + 5 for w in l) and any(w[2] > x - 5 for w in l))
        if ls and cross >= max(2, 0.3 * len(ls)) and (small or e - t > 450 * K):
            for u, v in ((max(0, X0 - int(12 * K)), x), (x, min(a.shape[1], X1 + int(14 * K)))):
                r = crop(a, hi, t, e, u, v, 20, lang, dpi)
                foot.append(r)
            full = [(k, [w for w in l if not t < (w[3] + w[5]) / 2 < e]) for k, l in full]
            full = [(k, l) for k, l in full if l]
    # margins
    M = []
    B = []
    tw = X1 - X0
    top = Y0 + 45 * K
    wideR = X1 - R > 0.04 * tw
    wideL = L - X0 > 0.04 * tw
    ed = edges([('body', full)], dpi) if notes else None
    ER = EL = None
    if ed:
        sl = ed['s']
        for sd in 'RL':
            q, x = ed[sd]
            c = lambda w: sl * (w[3] + w[5]) / 2
            O = [
                w
                for w in W
                if (w[3] + w[5]) / 2 > top
                and w[1] > 20
                and re.search(r'\w', w[0])
                and (w[2] + c(w) > x - 5 * K if sd == 'R' else w[4] + c(w) < x + 5 * K)
            ]
            # side notes are set in smaller type: compare like with like when only short words stand outside
            z = lambda Z, lo: [w[5] - w[3] for w in Z if (len(w[0]) > 3) == lo and re.search(r'\w', w[0])]
            lo = len(z(O, True)) > 1
            o_ = set(map(id, O))
            h = float(np.median(z(O, lo) or [0])) / float(np.median(z([w for w in W if id(w) not in o_], lo) or [1]))
            n = sum(
                1
                for _, l in full
                for p_, q_ in zip(l, l[1:])
                if id(p_) in o_ and id(q_) not in o_ and q_[2] - p_[4] < 13 * K
            )  # words tied to their line: numbers, outdented verse
            if (
                q >= 0.42
                and len(O) < 0.45 * len(W)
                and (
                    h < 0.88
                    or sd == 'R'
                    and (h < 0.93 or q >= 0.6)
                    or sd == 'L'
                    and q >= 0.6
                    and n <= 0.3 * max(1, len(O))
                )
            ):
                if sd == 'R':
                    ER = x
                else:
                    EL = x
    for k, l in full:
        bl = []
        for w in l:
            cy = (w[3] + w[5]) / 2
            if ed:
                v = ed['s'] * cy
                (
                    M
                    if cy > top
                    and (ER is not None and w[2] + v > ER - 5 * K or EL is not None and w[4] + v < EL + 5 * K)
                    else bl
                ).append(w)
            elif not notes:
                bl.append(w)
            elif cy > top and wideR and w[2] > R - 10 * K and w[4] > R + 12 * K:
                M.append(w)
            elif cy > top and wideL and w[4] < L + 10 * K and w[2] < L - 12 * K:
                M.append(w)
            else:
                bl.append(w)
        if bl:
            B.append((k, bl))
    if not ed and M and len(M) > 0.25 * len(W):
        B = full
        M = []
    if B:
        wd = sorted(l[-1][4] - l[0][2] for _, l in B)
        centers = [yc(l) for _, l in B]
        if wd[len(wd) // 2] > 0.55 * (R - L) and _overlaps(centers, 10 * K) <= 0.25 * len(B):
            C = []
            heights = []
            for i in sorted(range(len(B)), key=centers.__getitem__):
                l = B[i][1]
                if C and abs(heights[-1] - centers[i]) < 10 * K:
                    C[-1] = sorted(C[-1] + l, key=lambda w: w[2])
                    heights[-1] = yc(C[-1])
                else:
                    C.append(l)
                    heights.append(centers[i])
            hs = [b - a for a, b in zip(heights, heights[1:])]
            lh = float(np.median(hs)) if hs else 99
            B = []
            p = 0
            for i, l in enumerate(C):
                if i and (
                    hs[i - 1] > 1.45 * lh
                    or l[0][2] > min(L + 24 * K, C[i - 1][0][2] + 20 * K)
                    and l[0][2] > C[i - 1][0][2] + 16 * K
                ):
                    p += 1
                B.append(((1, p, i), l))
    out.append(('body', B))
    if M:
        mid = (L + R) / 2
        Q = M
        M = []
        for side in (1, 0):
            m = [w for w in Q if (w[2] > mid) == bool(side)]
            if not m:
                continue
            u, v = (
                (int(min(w[2] for w in m) - 3 * K), min(a.shape[1], int(X1 + 14 * K)))
                if side
                else (max(0, int(X0 - 14 * K)), int(max(w[4] for w in m) + 3 * K))
            )
            y0, y1 = int(max(0, min(w[3] for w in m) - 25 * K)), int(min(a.shape[0], max(w[5] for w in m) + 70 * K))
            src = a
            E = ER if side else EL
            at = ed and E is not None  # notes can fall on a side with no justified edge
            if at:  # blank the text side of the (sloping) edge, then read the notes alone
                src = a.copy()
                bg = int(np.median(a[::7, ::7]))
                for y in range(y0, y1):
                    x = int(E - ed['s'] * y)
                    if side:
                        src[y, : max(0, x + int(3 * K))] = bg
                    else:
                        src[y, max(0, x - int(3 * K)) :] = bg
                if side:
                    u = min(u, int(E - max(ed['s'] * y0, ed['s'] * y1)))
                else:
                    v = max(v, int(E - min(ed['s'] * y0, ed['s'] * y1)))
            M2 = [
                w
                for _, l in crop(src, None if at else hi, y0, y1, max(0, u), v, int(20 * K), lang, dpi)
                for w in l
                if re.search(r'\w', w[0]) and w[1] > 20
            ]
            sc = lambda Z: sum(len(w[0]) * w[1] for w in Z)
            M += M2 if sc(M2) >= 0.9 * sc(m) else m
        M.sort(key=lambda w: w[3])
        ml = []
        for w in M:
            if (
                ml
                and abs((w[3] + w[5]) / 2 - (ml[-1][0][3] + ml[-1][0][5]) / 2) < (12 if ed else 19) * K
                and abs(w[2] - ml[-1][0][2]) < 0.4 * tw
            ):
                ml[-1].append(w)
            else:
                ml.append([w])
        out.append(('margin', [((0, 0, i), sorted(l, key=lambda w: w[2])) for i, l in enumerate(ml)]))
    for r in foot:
        out.append(('col', r))
    return out


def show(pg):
    s = ''
    for t, L in pg:
        s += '=== ' + t + '\n'
        pk = None
        for k, l in L:
            if pk and k[:2] != pk:
                s += '\n'
            pk = k[:2]
            s += ' '.join(w[0] for w in l) + '\n'
    return s
