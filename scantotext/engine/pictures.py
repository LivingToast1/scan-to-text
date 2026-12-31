"""Pictures on the page, painted over before a whole-block reading: Tesseract spends half a minute on an engraving."""

import numpy as np
from .ocrlib import runs


def find(im, dpi=50):
    """connected ink at least an inch wide and high -> boxes; ruled frames and tables, mostly empty, are left out"""
    I = im < np.median(im) - 60
    root, box = [], []

    def top(k):
        while root[k] != k:
            root[k] = root[root[k]]
            k = root[k]
        return k

    last = []
    for y, row in enumerate(I):
        now = []
        j = 0
        for a, b in runs(row):
            a, b = int(a), int(b)
            me = None
            while j < len(last) and last[j][1] < a:
                j += 1
            i = j
            while i < len(last) and last[i][0] <= b:
                k = top(last[i][2])
                if me is None:
                    me = k
                elif k != me:
                    p, q = box[me], box[k]
                    box[me] = [min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3]), p[4] + q[4]]
                    root[k] = me
                i += 1
            if me is None:
                me = len(root)
                root.append(me)
                box.append([a, y, b, y + 1, b - a])
            else:
                p = box[me]
                box[me] = [min(p[0], a), p[1], max(p[2], b), y + 1, p[4] + b - a]
            now.append((a, b, me))
        last = now
    out = []
    for k, (x0, y0, x1, y1, n) in enumerate(box):
        if root[k] == k and x1 - x0 >= dpi and y1 - y0 >= dpi and n >= 0.2 * (x1 - x0) * (y1 - y0):
            out.append((x0, y0, x1, y1))
    return out
