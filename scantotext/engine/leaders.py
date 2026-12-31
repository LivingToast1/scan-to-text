"""Locate repeated dot leaders without erasing ink or inferring numbers."""
import numpy as np


def leaders(mask, dpi):
    """Return only isolated, regularly spaced dots, grouped by line."""
    unit = dpi / 400
    h, w = mask.shape
    if w < 160*unit or h < 100*unit:
        return []
    r = max(4, round(8*unit))
    found = []
    for y in range(r, h-r, max(2, r//3)):
        band = mask[y-r:y+r+1]
        edges = np.flatnonzero(np.diff(band.any(0), prepend=False, append=False))
        a, b = edges[::2], edges[1::2]
        if len(a) < 5:
            continue
        width = b-a
        centers = (a+b)//2
        ok = (width >= 2*unit) & (width <= 11*unit) & ~band[0, centers] & ~band[-1, centers]
        gaps = np.diff(centers)
        valid = ok[1:] & ok[:-1] & (gaps >= 9*unit) & (gaps <= 26*unit)
        if valid.sum() < 4:
            continue
        for left,right in np.flatnonzero(np.diff(valid, prepend=False, append=False)).reshape(-1,2):
            if right-left < 4 or np.ptp(gaps[left:right]) > 7*unit:
                continue
            start, end = a[left], b[right]
            ys = np.flatnonzero(band[:,start:end].any(1))
            if not len(ys) or ys.min() == 0 or ys.max() == 2*r:
                continue
            dots = (int(y-r+ys.min()), int(y-r+ys.max()+1), int(start), int(end))
            found.append(dots)
    if not found:
        return []
    groups = []
    for box in sorted(set(found)):
        if not groups or box[0] >= groups[-1][0][0]+2*r:
            groups.append([])
        groups[-1].append(box)
    # Never change an isolated ellipsis or a single decorative separator.
    groups = [g for g in groups if max(b[3] for b in g)-min(b[2] for b in g) > 100*unit]
    return groups if len(groups) >= 4 else []


def mark(lines, mask, dpi):
    """A negative paragraph key reserves one printed row for export."""
    if len(lines) < 4 or not (any('..' in w[0] or '…' in w[0] or ',' in w[0] and w[0][:1].isdigit()
                                 for _, line in lines for w in line) or
                              sum(bool(line and line[-1][0].rstrip('.,;:')[-1:].isdigit())
                                  for _, line in lines) >= 3):
        return lines
    groups = leaders(mask, dpi)
    if not groups:
        return lines
    centers = [np.median([(a+b)/2 for a,b,_,_ in g]) for g in groups]
    result = []
    for i, (key, line) in enumerate(lines):
        if not line:
            result.append((key, line))
            continue
        top, bottom = np.median([(w[3], w[5]) for w in line], axis=0)
        if any(top <= y <= bottom+5*dpi/400 for y in centers):
            key = (key[0], -i-1, key[2])
        result.append((key, line))
    return result
