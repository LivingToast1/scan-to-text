"""Main text that the margin reading picked up a second time."""

import collections


def clean(pg, keep=True):
    """drop margin words that repeat body words in the same place -> count dropped.
    Where the margin reading is mostly genuine, short notes stay even if the main reading also caught them."""
    import re
    from difflib import SequenceMatcher as SM

    B = collections.defaultdict(list)
    n = 0
    for t, L in pg:
        if t == 'body':
            for _, l in L:
                for w in l:
                    for c in range(int(w[3] // 50), int(w[5] // 50) + 1):
                        B[c].append(w)
    hit = lambda w: any(
        q[2] - 3 <= (w[2] + w[4]) / 2 <= q[4] + 3 and q[3] - 6 <= (w[3] + w[5]) / 2 <= q[5] + 6
        for q in B[int((w[3] + w[5]) / 2 // 50)]
    )
    M = [w for t, L in pg if t != 'body' for _, l in L for w in l]
    real = keep and sum(map(hit, M)) <= 0.65 * len(M)
    for i, (t, L) in enumerate(pg):
        if t == 'body':
            continue
        N = []
        for k, l in L:
            if real and len(l) <= 5:
                N.append([k, l])
                continue
            H = []
            for w in l:
                x, y = (w[2] + w[4]) / 2, (w[3] + w[5]) / 2
                H.append([q for q in B[int(y // 50)] if q[2] - 3 <= x <= q[4] + 3 and q[3] - 6 <= y <= q[5] + 6])
            z = sum(len(w[0]) for w in l)
            d = sum(len(w[0]) for w, h in zip(l, H) if h) / max(1, z)
            m = [
                w
                for w, h in zip(l, H)
                if not (
                    h
                    and (
                        d >= 0.6 and len(l) >= 3 or any(SM(None, w[0].lower(), q[0].lower()).ratio() >= 0.6 for q in h)
                    )
                )
            ]
            if len(m) < len(l) and not any(re.search(r'\w', w[0]) for w in m):
                m = []
            n += len(l) - len(m)
            if m:
                N.append([k, m])
        pg[i] = (t, N)
    pg[:] = [x for x in pg if x[1]]
    return n
