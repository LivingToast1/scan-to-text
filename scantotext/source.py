"""Scans: a PDF, one or more images, or a multi-page TIFF. Files are only ever opened for reading."""

import os, re, threading
import numpy as np
from PIL import Image, ImageOps
from . import photo

Image.MAX_IMAGE_PIXELS = 600_000_000
IMAGES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.webp', '.bmp', '.jp2', '.pnm', '.pgm', '.ppm')


class ScanError(Exception):
    pass


def natural(p):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r'(\d+)', os.path.basename(p))]


class Source:
    def __init__(s, paths, password=None, ordered=False):
        paths = [paths] if isinstance(paths, (str, os.PathLike)) else list(paths)
        paths = [os.path.abspath(p) for p in paths]
        if not paths:
            raise ScanError('No file was chosen.')
        for p in paths:
            if not os.path.isfile(p):
                raise ScanError(f'File not found: {p}')
        s.paths = paths
        s.ordered = ordered
        s.password = password
        s.pdf = None
        s.kept = {}
        s.pages = []
        s.store = False
        s.lock = threading.RLock()
        ext = [os.path.splitext(p)[1].lower() for p in paths]
        if '.pdf' in ext:
            if len(paths) > 1:
                raise ScanError('Choose one PDF, or one or more images, but not both.')
            import pypdfium2 as P

            try:
                s.pdf = P.PdfDocument(paths[0], password=password)
            except P.PdfiumError as e:
                raise ScanError(
                    'This PDF is protected by a password.'
                    if 'assword' in str(e)
                    else 'This PDF could not be opened. It may be damaged.'
                ) from e
            s.n = len(s.pdf)
            s.kind = 'pdf'
        else:
            bad = [p for p, e in zip(paths, ext) if e not in IMAGES]
            if bad:
                raise ScanError('This kind of file cannot be read: ' + os.path.basename(bad[0]))
            s.kind = 'images'
            for p in paths if ordered else sorted(paths, key=natural):
                try:
                    with Image.open(p) as im:
                        s.pages += [(p, i) for i in range(getattr(im, 'n_frames', 1))]
                except Exception as e:
                    raise ScanError('This image could not be opened: ' + os.path.basename(p)) from e
            s.n = len(s.pages)
        if not s.n:
            raise ScanError('This file has no pages.')
        s.name = os.path.splitext(os.path.basename(paths[0]))[0]

    def _load(s, f, i, mode):
        """-> picture on white, dots per inch it claims, whether a camera made it"""
        with Image.open(f) as im:
            im.seek(i)
            cam = photo.taken(im, f)
            d = im.info.get('dpi', (0, 0))
            d = float(d[0] or 0) if isinstance(d, tuple) else 0
            # Shared phone JPEGs may retain rotation but lose exposure and device tags.
            rotated = not cam and d < 100 and im.format == 'JPEG' and im.getexif().get(274) in (6, 8)
            im = ImageOps.exif_transpose(im)
            if im.mode in ('RGBA', 'LA', 'P'):
                im = im.convert('RGBA')
                b = Image.new('RGBA', im.size, 'white')
                b.alpha_composite(im)
                im = b
            im = im.convert(mode)
            im.load()
            if rotated and mode == 'L' and min(im.size) >= 900:
                cam = photo.looks(im, rotated=True)
        return im, d, cam

    def _colour(s, p):
        g, d = s._image(p)  # also decides whether this is a photograph
        im, _, _ = s._load(*s.pages[p - 1], 'RGB')
        if p in s.kept and s.kept[p][2].get('rotation'):
            im = im.rotate(s.kept[p][2]['rotation'], expand=True)
        return photo.colour(im, d, g) if p in s.kept else (im, d)

    def _image(s, p):
        if p in s.kept:
            return s.kept[p][:2]
        f, i = s.pages[p - 1]
        if s.store:  # on a phone preparing a photograph takes long: do it once
            q = photo.load(f)
            if q:
                s.kept = {p: q}
                return q[:2]
        im, d, cam = s._load(f, i, 'L')
        turn = 0
        if im.width > im.height and (cam or (d < 100 and f.lower().endswith(('.jpg', '.jpeg')) and not photo.flat(im))):
            turn = photo.sideways(im)
            if turn:
                im = im.rotate(turn, expand=True)
                cam = True
        if not cam and d < 100 and os.path.splitext(f)[1].lower() not in ('.tif', '.tiff'):
            cam = photo.looks(im)  # pictures sent by a messenger have lost their camera data
        if cam:
            if max(im.size) > 5200:
                im.thumbnail((5200, 5200), Image.LANCZOS)
            # a photograph: page found, perspective and shadows taken out
            im, d, note = photo.page(im)
            if turn:
                note['rotation'] = turn
            s.kept = {p: (im, d, note)}
            if s.store:
                photo.save(f, im, d, note)
            return im, d
        if not 100 <= d <= 1300 or not 3 < im.height / d < 25:
            d = im.height / 9.5  # no usable size recorded: assume an ordinary book page
        return im, d

    def native(s, p):
        with s.lock:
            return s._native(p)

    def _native(s, p):
        """dots per inch of the scan itself, 0 when unknown"""
        if not s.pdf:
            return round(s._image(p)[1])
        pg = s.pdf[p - 1]
        best = 0
        import pypdfium2.raw as R

        for o in pg.get_objects(filter=(R.FPDF_PAGEOBJ_IMAGE,), max_depth=3):
            try:
                w, h = o.get_px_size()
                l, b, r, t = o.get_bounds()
                if r - l > 0.5 * pg.get_width():
                    best = max(best, w / (r - l) * 72)
            except Exception:
                pass
        pg.close()
        return int(round(best))

    def words(s, p):
        with s.lock:
            return s._words(p)

    def _words(s, p):
        """number of words already stored as text in a PDF page"""
        if not s.pdf:
            return 0
        pg = s.pdf[p - 1]
        t = pg.get_textpage()
        n = len(t.get_text_range().split())
        t.close()
        pg.close()
        return n

    def render(s, p, dpi=400, gray=True, colour=False):
        """colour: pictures and photographs too keep their colours; otherwise only a PDF does"""
        with s.lock:
            return s._render(p, dpi, gray, colour)

    def render_for_ocr(s, p, dpi):
        """Snapshot the photo flag before another reader replaces the one-page cache."""
        with s.lock:
            image = s.render(p, dpi)
            photo = s.kept.get(p)
            return image, bool(photo and photo[2].get('two'))

    def _render(s, p, dpi, gray, colour=False):
        if not 1 <= p <= s.n:
            raise ScanError(f'There is no page {p}.')
        if s.pdf:
            pg = s.pdf[p - 1]
            w, h = pg.get_size()
            z = dpi / 72
            z = min(z, (120_000_000 / max(1, w * h)) ** 0.5)  # very large sheets are kept within memory
            b = pg.render(scale=z, grayscale=gray)
            im = b.to_pil().copy()
            b.close()
            pg.close()
        else:
            im, d = s._colour(p) if colour else s._image(p)
            z = dpi / d
            im = (
                im.resize((max(1, round(im.width * z)), max(1, round(im.height * z))), Image.LANCZOS)
                if abs(z - 1) > 0.01
                else im
            )
        return np.array(im.convert('L')) if gray else im.convert('RGB')

    def close(s):
        if s.pdf:
            s.pdf.close()
            s.pdf = None


def parse_pages(t, n):
    """'1-5,8,12-' -> [1,2,3,4,5,8,12,...]"""
    if not t or not t.strip() or t.strip().lower() == 'all':
        return list(range(1, n + 1))
    o = []
    for x in t.replace(' ', '').replace('–', '-').split(','):
        if not x:
            continue
        m = re.fullmatch(r'(\d*)(-?)(\d*)', x)
        if not m or not (m[1] or m[3]):
            raise ScanError(f'Page range not understood: {x}')
        a = int(m[1] or 1)
        b = int(m[3] or n) if m[2] else a
        if a < 1 or a > n or b < a:
            raise ScanError(f'Pages {x} are outside this scan, which has {n} pages.')
        o += range(a, min(b, n) + 1)
    return sorted(set(o))
