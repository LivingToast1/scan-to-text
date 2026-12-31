"""Writes one text page per scan page."""

import re, os, warnings

from fontTools.ttLib import TTFont
from .vocab import DATA

from .scripts import SPECIAL, line, script
from .recovery import bands

F = os.path.join(DATA, 'DejaVuSerif.ttf')
_c = TTFont(F)
_m = _c.getBestCmap()
_h = _c['hmtx']
_u = _c['head'].unitsPerEm
AV = {k: _h[v][0] / _u for k, v in _m.items()}


def W(s, z):
    return sum(AV.get(ord(c), 0.6) for c in s) * z


def clean(s):
    return ''.join(c if ord(c) in AV or script(c) != 's' or c in '\u200c\u200d' else ('' if ord(c) < 32 or 0xD800 <= ord(c) < 0xE000 else '\u25a1') for c in s)


def paras(pg, join=True):
    """-> [(tag,[paragraph])] with line-end hyphens closed"""
    out = []
    for tag, L in bands(pg):
        if tag in ('layer', 'row'):
            out.append((tag, [' '.join(w[0] for w in line) for _, line in L]))
            continue
        P = []
        pk = None
        cur = ''
        for k, l in L:
            t = ' '.join(w[0] for w in l if w[0]).strip()
            if not t:
                continue
            key = tuple(k[:2])
            if tag == 'margin':
                P.append(t)
                continue
            if pk is not None and key != pk and not cur.endswith('-'):
                P.append(cur)
                cur = ''
            if cur:
                m = re.search(r"([^\W\d_]+)-$", cur)
                n = re.match(r"([^\W\d_]+)", t)
                if m and n and n[1][0].islower() and join:
                    a, b = m[1], n[1]
                    from .correct import inlex, D

                    keep = not inlex(a + b) and a.lower() in D and b.lower() in D and len(a) > 2 and len(b) > 2
                    cur = cur + t if keep else cur[:-1] + t
                else:
                    cur += ' ' + t
            else:
                cur = t
            pk = key
        if cur:
            P.append(cur)
        if tag != 'margin':
            Q = []
            for p in P:
                if len(re.findall(r'[^\W_]', p)) < 4 and re.search(r"[\"'᾿`^~=]", p):
                    continue
                if len(Q) > 1 and re.search(r'[a-zà-ÿ,\-]$', Q[-1]) and p[0].islower():
                    Q[-1] = Q[-1][:-1] + p if Q[-1].endswith('-') and join else Q[-1] + ' ' + p
                else:
                    Q.append(p)
            P = Q
        out.append((tag, P))
    # columns belong together
    return out


def wrap(t, z, w, pdf=None):
    ls = []
    cur = ''
    cw = 0
    sp = AV[32] * z
    for x in t.split():
        xw = line(pdf, x, z) if pdf and SPECIAL.search(x) else W(x, z)
        if cur and cw + sp + xw > w:
            ls.append(cur)
            cur = x
            cw = xw
        else:
            cw += xw + (sp if cur else 0)
            cur = cur + ' ' + x if cur else x
    if cur:
        ls.append(cur)
    return ls


def make(pages, title, dst, source, numbers=None, join=True, blank=(), notices=None):
    def warn(message):
        if notices is not None:
            notices.append(message)
        warnings.warn(message, UserWarning, stacklevel=2)

    from fpdf import FPDF

    pdf = FPDF(unit='pt', format='letter')
    pdf.set_auto_page_break(False)
    pdf.set_margin(0)
    pdf.add_font('S', '', F)
    pdf.set_title(title)
    pdf.set_subject('Text transcription of ' + source)
    pdf.set_creator('OCR transcription, uncorrected by hand')
    X, Y, WD, HT = 60, 64, 492, 690
    for i, pg in enumerate(pages):
        pdf.add_page()
        pdf.set_font('S', '', 7)
        pdf.set_text_color(110)
        header = clean(title)[:95]
        if SPECIAL.search(header):
            line(pdf, header, 7, X, 36, 420)
        else:
            pdf.text(X, 36, header)
        s = f'Scan page {numbers[i] if numbers else i+1}'
        pdf.text(X + WD - W(s, 7), 36, s)
        B = []
        for tag, P in paras(pg, join):
            if tag == 'margin' and P:
                B.append(('m', 'Margin: ' + ' | '.join(P)))
            elif tag == 'col':
                B += [('f', p) for p in P]
            else:
                B += [('b', p) for p in P]
        # margin notes after body and notes
        B = [b for b in B if b[0] != 'm'] + [b for b in B if b[0] == 'm']
        pdf.set_text_color(0)
        if not B:
            pdf.set_font('S', '', 9)
            pdf.set_text_color(110)
            label = (
                'Likely blank page'
                if (numbers[i] if numbers else i + 1) in blank
                else 'No text recognised on this page of the scan'
            )
            pdf.text(X, Y + 10, '[' + label + ']')
            continue
        prepared = [(tag, clean(p)) for tag, p in B]
        if prepared != B:
            if any(tag == 'layer' for tag, _ in pg):
                raise ValueError(f'Unsupported text-layer character on page {i+1}. Export ODT or TXT.')
            warn(f'Page {i+1}: unsupported OCR characters replaced or removed. See ODT or TXT for the reading.')
        z = 11
        while True:
            L = []
            pt = None
            for t, cleaned in prepared:
                q = z if t == 'b' else z * 0.86
                if pt and t != pt:
                    L.append((None, q * 0.6, ''))
                L += [(q, q * (1.65 if SPECIAL.search(l) else 1.32), l) for l in wrap(cleaned, q, WD, pdf)]
                L.append((None, q * (0.35 if len(B) < 60 else 0.05), ''))
                pt = t
            if sum(l[1] for l in L) <= HT or z <= 4.5:
                break
            z -= 0.5
        # Keep the scan-to-page mapping even for large tables and unbroken URLs.
        height = sum(h for _, h, _ in L)
        factor = min(1, HT / max(1, height))
        if factor < 1:
            warn(f'Page {i+1}: dense text reduced to fit. Use ODT for larger type.')
        y = Y
        f = None
        for q, h, l in L:
            y += h * factor
            if q:
                width = line(pdf, l, q) if SPECIAL.search(l) else W(l, q)
                q *= min(factor, WD / max(1, width))
                if q != f:
                    pdf.set_font('S', '', q)
                    f = q
                if SPECIAL.search(l):
                    line(pdf, l, q, X, y, WD)
                else:
                    pdf.text(X, y, l)
    pdf.output(dst)
