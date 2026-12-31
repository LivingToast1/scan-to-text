"""Shape complex runs with the same HarfBuzz API on Linux, Mac and Android."""
import ctypes as C
import os
import re
import sys
import unicodedata as ud
from functools import lru_cache
from itertools import groupby
from pathlib import Path


from fontTools.pens.basePen import BasePen
from .vocab import DATA

SPECIAL = re.compile(r'[\u0590-\u08ff\u1200-\u139f\u2c80-\u2cff\u2de0-\u2dff\ua640-\ua69f\ufb1d-\ufefc\u0460-\u0489\u03e2-\u03ef]')
FONTS = dict(heb='NotoSerifHebrew', ara='NotoNaskhArabic', syr='NotoSansSyriac',
             cop='NotoSansCoptic', eth='NotoSerifEthiopic', cu='Ponomar')


def font_path(name):
    return str(Path(DATA) / (FONTS[name] + '-Regular.ttf'))


def script(c):
    n = ord(c)
    if 0x590 <= n <= 0x5ff or 0xfb1d <= n <= 0xfb4f:
        return 'heb'
    if 0x700 <= n <= 0x74f or 0x860 <= n <= 0x86f:
        return 'syr'
    if 0x600 <= n <= 0x8ff or 0xfb50 <= n <= 0xfefc:
        return 'ara'
    if 0x2c80 <= n <= 0x2cff or 0x3e2 <= n <= 0x3ef:
        return 'cop'
    if 0x1200 <= n <= 0x139f:
        return 'eth'
    if 0x460 <= n <= 0x489 or 0x2de0 <= n <= 0x2dff or 0xa640 <= n <= 0xa69f:
        return 'cu'
    return 's'


def runs(text):
    # Resolve bidi before splitting by font. Shape in logical order, draw in visual order.
    from fpdf.bidi import BidiParagraph

    bidi = BidiParagraph(text)
    fonts = []
    for word in re.findall(r'\s+|\S+', text):
        cu = any(script(c) == 'cu' for c in word)
        for c in word:
            name = script(c)
            if cu and 0x400 <= ord(c) <= 0x52f:
                name = 'cu'
            if ud.category(c).startswith('M') and fonts and name == 's':
                name = fonts[-1]
            if c in '\u200c\u200d' and fonts:
                name = fonts[-1]
            fonts.append(name)
    for i in range(1, len(text)-1):
        if text[i] == ' ' and fonts[i-1] == fonts[i+1]:
            fonts[i] = fonts[i-1]
    for (name, level), items in groupby(bidi.reorder_resolved_levels(),
                                        lambda c: (fonts[c.character_index], c.embedding_level)):
        chars = sorted(items, key=lambda c: c.character_index)
        yield name, ''.join(c.character for c in chars), bool(level % 2)


@lru_cache(maxsize=1)
def library():
    ptr, ui, i = C.c_void_p, C.c_uint, C.c_int
    path = os.environ.get('SCANTOTEXT_HARFBUZZ')
    if not path and sys.platform == 'darwin':
        path = str(Path(sys.prefix) / 'lib/libharfbuzz.0.dylib')
        if not os.path.isfile(path):
            path = 'libharfbuzz.0.dylib'
    try:
        hb = C.CDLL(path or 'libharfbuzz.so.0')
    except OSError as exc:
        raise RuntimeError('HarfBuzz is required for this PDF. Install it or export ODT or TXT.') from exc

    def bind(name, result, *args):
        fn = getattr(hb, 'hb_' + name)
        fn.restype, fn.argtypes = result, args

    bind('blob_create', ptr, C.c_char_p, ui, i, ptr, ptr)
    bind('blob_destroy', None, ptr)
    bind('face_create', ptr, ptr, ui)
    bind('face_destroy', None, ptr)
    bind('font_create', ptr, ptr)
    bind('font_destroy', None, ptr)
    bind('ot_font_set_funcs', None, ptr)
    bind('buffer_create', ptr)
    bind('buffer_destroy', None, ptr)
    bind('buffer_add_utf32', None, ptr, C.POINTER(C.c_uint32), i, ui, i)
    bind('buffer_set_direction', None, ptr, i)
    bind('buffer_guess_segment_properties', None, ptr)
    bind('shape', None, ptr, ptr, ptr, ui)
    bind('buffer_get_glyph_infos', C.POINTER(C.c_uint32 * 5), ptr, C.POINTER(ui))
    bind('buffer_get_glyph_positions', C.POINTER(C.c_int32 * 5), ptr, C.POINTER(ui))
    return hb


@lru_cache(maxsize=len(FONTS))
def font(name):
    hb = library()
    data = Path(font_path(name)).read_bytes()
    blob = hb.hb_blob_create(data, len(data), 0, None, None)  # duplicate
    face = hb.hb_face_create(blob, 0)
    hb.hb_blob_destroy(blob)
    handle = hb.hb_font_create(face)
    hb.hb_face_destroy(face)
    hb.hb_ot_font_set_funcs(handle)
    return handle  # one immutable handle per bundled script for the process lifetime


@lru_cache(maxsize=512)
def shape(name, text, rtl):
    hb = library()
    buf = hb.hb_buffer_create()
    try:
        chars = (C.c_uint32 * len(text))(*map(ord, text))
        hb.hb_buffer_add_utf32(buf, chars, len(text), 0, len(text))
        hb.hb_buffer_set_direction(buf, 5 if rtl else 4)
        hb.hb_buffer_guess_segment_properties(buf)
        hb.hb_shape(font(name), buf, None, 0)
        length = C.c_uint()
        infos = hb.hb_buffer_get_glyph_infos(buf, C.byref(length))
        pos = hb.hb_buffer_get_glyph_positions(buf, C.byref(length))
        starts = sorted({infos[j][2] for j in range(length.value)} | {len(text)})
        clusters = {a: text[a:b] for a, b in zip(starts, starts[1:])}
        out = []
        for j in range(length.value):
            gid, _, cluster, _, _ = infos[j]
            dx, _, ox, oy, _ = pos[j]
            if not gid:
                raise ValueError(f'Font {name} cannot represent {text[cluster]!r}. Export ODT or TXT.')
            original = clusters.pop(cluster, '') if dx or j + 1 == length.value or infos[j+1][2] != cluster else ''
            out.append((gid, original[::-1] if rtl else original, dx, ox, oy))
        return tuple(out)
    finally:
        hb.hb_buffer_destroy(buf)


class Accent(BasePen):
    """Draw a combining glyph whose Unicode is already attached to the base."""
    def __init__(self, face, pdf, x, y, size):
        super().__init__(face.ttfont.getGlyphSet())
        self.pdf, self.x, self.y = pdf, x, y
        self.scale = size / face.ttfont['head'].unitsPerEm

    def point(self, p):
        return f'{self.x + p[0]*self.scale:.4f} {self.y + p[1]*self.scale:.4f}'

    def _moveTo(self, p):
        self.pdf._out(self.point(p) + ' m')

    def _lineTo(self, p):
        self.pdf._out(self.point(p) + ' l')

    def _curveToOne(self, a, b, c):
        self.pdf._out(' '.join(map(self.point, (a,b,c))) + ' c')

    def _closePath(self):
        self.pdf._out('h')


def line(pdf, text, size, x=None, y=None, width=492):
    """Measure or draw one logical line. Keep the original Unicode for selection."""
    if not text:
        return 0
    pieces = []
    advance = 0
    for name, run, rtl in runs(text):
        if name not in pdf.fonts:
            pdf.add_font(name, '', font_path(name))
        face = pdf.fonts[name]
        scale = size / face.ttfont['head'].unitsPerEm
        if name == 's':
            run = run[::-1] if rtl else run
            pieces.append((name, run, advance, 0))
            advance += sum(face.cw.get(ord(c), 600) for c in run) * size / 1000
        else:
            for gid, original, dx, ox, oy in shape(name, run, rtl):
                if x is not None:
                    key = face.ttfont.getGlyphName(gid)
                    if not original:
                        pieces.append((name, (key,), advance + ox * scale, oy * scale))
                        advance += dx * scale
                        continue
                    glyph = face.subset.get_glyph(glyph=gid, unicode=tuple(map(ord, original)),
                        glyph_name=key, glyph_width=round(face.scale * face.ttfont['hmtx'][key][0]))
                    pieces.append((name, (face.subset.pick_glyph(glyph), glyph.glyph_width), advance + ox * scale, oy * scale))
                advance += dx * scale
    if x is None:
        return advance
    from fpdf.bidi import BidiParagraph
    from fpdf.enums import TextDirection

    if BidiParagraph(text).base_direction == TextDirection.RTL:
        x += max(0, width - advance)
    # A mixed line may reorder numbers or whole runs. Supply its logical reading
    # to readers that support ActualText, not a second invisible OCR layer.
    directions = {ud.bidirectional(c) for c in text}
    mixed = bool(directions & {'R', 'AL'} and (any(map(ud.mirrored, text)) or directions & {'L', 'EN', 'AN'} or
                 ud.bidirectional(text[-1]) in ('ON', 'CS', 'ES', 'ET')))
    if mixed:
        # Prevent a second mirroring of logical parentheses in PDFium.
        logical = ''.join(('\u200e' if ud.mirrored(c) else '') + c for c in text)
        pdf._out('/Span << /ActualText <FEFF' + logical.encode('utf-16-be').hex() + '> >> BDC')
        # Set direction before any visible glyph, even for a leading number.
        pdf._out('BT 3 Tr ET')
        pdf.text(x - 1, y, '.')
        pdf._out('BT 0 Tr ET')
    def emit(seq):
        if not seq:
            return
        pdf.set_font(seq[0][0], '', size)
        if not pdf.current_font_is_set_on_page:
            pdf._out(pdf._set_font_for_page(pdf.current_font, size))
        first = pos = seq[0][2]
        tokens = []
        for _, (cid, width_units), offset, _ in seq:
            correction = (pos-offset)*1000/size
            if abs(correction) > 0.01:
                tokens.append(f'{correction:.3f}')
            tokens.append(f'<{cid:04X}>')
            pos = offset + width_units*size/1000
        pdf._out(f'BT {x+first:.4f} {pdf.h-y+seq[0][3]:.4f} Td [{" ".join(tokens)}] TJ ET')

    seq = []
    for name, value, ox, oy in pieces:
        if isinstance(value, tuple) and len(value) == 2:
            if seq and (name != seq[0][0] or oy != seq[0][3]):
                emit(seq)
                seq = []
            seq.append((name, value, ox, oy))
            continue
        if isinstance(value, str):
            emit(seq)
            seq = []
        pdf.set_font(name, '', size)
        if isinstance(value, str):
            pdf.text(x + ox, y, value)
        elif isinstance(value, tuple):
            pen = Accent(pdf.current_font, pdf, x+ox, pdf.h-y+oy, size)
            pen.glyphSet[value[0]].draw(pen)
            pdf._out('f')
    emit(seq)
    if mixed:
        pdf._out('EMC')
    pdf.set_font('S', '', size)
    return advance
