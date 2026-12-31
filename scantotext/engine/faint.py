"""Secondary reading for faint print. Never discard a scan or a nonempty first reading."""

import difflib
import numpy as np
from PIL import Image, ImageFilter, ImageChops
from . import recheck as K, letterfix as F


def profile(g):
    h, w = g.shape
    im = Image.fromarray(g).resize((max(1, w // 2), max(1, h // 2)), Image.BOX)
    bg = (
        im.resize((max(1, w // 52), max(1, h // 52)), Image.BOX)
        .filter(ImageFilter.GaussianBlur(1))
        .resize(im.size, Image.BILINEAR)
    )
    contrast = ImageChops.subtract(bg, im)
    m = np.asarray(contrast)
    h, w = m.shape
    body = m[h // 16 : h - h // 16, w // 16 : w - w // 16]
    hist = np.bincount(body.ravel(), minlength=256)
    peak = int(np.searchsorted(hist.cumsum(), body.size * 0.999))
    quiet = peak < 16 and hist[26:].sum() < body.size * 0.00009 and np.median(np.asarray(im)[::12, ::12]) > 140
    # Reject localized marks (e.g. isolated page numbers), not just dense print.
    if quiet:
        y, x = body.shape
        if min(y, x) >= 32:
            blocks = body[: y // 32 * 32, : x // 32 * 32].reshape(y // 32, 32, x // 32, 32)
            quiet = bool(((blocks > 20).sum(axis=(1, 3)) < 60).all())
    return quiet, peak, contrast


def reconcile(pg, rows, lang):
    """Use only close, well-supported substitutions between matching neighbours."""
    a = [q for _, lines in pg for _, line in lines for q in line]
    b = [q for _, line in rows for q in line]
    if len(a) < 10 or not 0.9 * len(a) <= len(b) <= 1.1 * len(a) or len(a) > 2400 or F.oldpage(pg):
        return []
    F.load()
    lex = K.lexicon(lang.split('+'))
    left, right = ([K.flat(w[0]) for w in line] for line in (a, b))
    match = difflib.SequenceMatcher(None, left, right, autojunk=False)
    if match.ratio() < 0.78:
        return []
    changes = []
    for op, i, j, k, l in match.get_opcodes():
        if op != 'replace' or j - i != 1 or l - k != 1 or not i or not k or j >= len(a) or l >= len(b):
            continue
        if left[i - 1] != right[k - 1] or left[j] != right[l]:
            continue
        x, y = a[i], b[k]
        word = K.core(x[0])[1]
        if (
            not word.islower()
            or not word.isascii()
            or not word.isalpha()
            or not 4 <= len(word) <= 30
            or K.known(word, lex)
        ):
            continue
        if y[1] < 88 or y[1] < x[1] + 4 or not K.core(y[0])[1].islower() or len(y[0]) > 35:
            continue
        new, _ = K.settle(x[0], [], y[0], lex, False)
        if new and F.dist(word, K.core(new)[1]) == 1:
            changes.append([x[0], new])
            x[0] = new
    return changes


def inspect(g, pg, note, tools, lang):
    if pg and 'letters' not in tools:
        return
    if pg:
        # Thin black strokes can look faint after downsampling. Check native contrast first.
        h, w = g.shape
        interior = g[h // 16 : h - h // 16 : 3, w // 16 : w - w // 16 : 5]
        if np.median(interior) - np.percentile(interior, 0.1) > 155:
            return
    quiet, peak, contrast = profile(g)
    if not pg and quiet:
        note['likely_blank'] = True
        return
    if not pg:
        note['unread_lines'] = max(1, note.get('unread_lines', 0))
    if 'letters' not in tools or not 18 <= peak <= 115 or note.get('picture') or note.get('layout'):
        return
    from .ocrlib import tess, within
    import subprocess

    lut = [round(255 * (1 - min(1, max(0, (i - 3) / max(16, peak))) ** 0.65)) for i in range(256)]
    try:
        with within(15):
            rows = tess(np.asarray(contrast.point(lut)), lang, 3, 200)
    except (subprocess.TimeoutExpired, RuntimeError, OSError):
        note['contrast_timeout'] = True
        return
    note['contrast'] = True
    if pg:
        note['contrast_fixes'] = reconcile(pg, rows, lang)
    elif sum(w[1] >= 85 and w[0].isalpha() for _, line in rows for w in line) >= 8 and len(rows) >= 2:
        pg.append(
            ('body', [(key, [[word, conf, *[v * 2 for v in box]] for word, conf, *box in line]) for key, line in rows])
        )
        note['repaired'] = 'contrast recovery; check against scan'
