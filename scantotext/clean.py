"""A clean picture-only copy of a scan, as PDF or as pictures in a .zip: no text recognition, no Tesseract."""

import io, os, shutil, tempfile, zipfile
import numpy as np
from PIL import Image
from .source import ScanError

TITLE = 'Clean copy without text'
ABOUT = 'Saves the pages as pictures: levelled, with shadows taken out of photographs. No text is read, so nothing in the file can be searched or copied.'
COLOURS = [
    ('gray', 'Grey', 'Right for most books. Keeps faint print and stains.'),
    ('color', 'Colour', 'For maps, plates and coloured print. The largest files.'),
    ('bw', 'Black and white', 'The smallest files. For clean print; spoils photographs and shading.'),
]
ENDS = ('.pdf', '.zip')


def check(dst, colour='gray', dpi=300, quality=85):
    if os.path.splitext(dst)[1].lower() not in ENDS:
        raise ScanError(f'A copy without text must end in .pdf or .zip: {dst}')
    if colour not in [c[0] for c in COLOURS]:
        raise ScanError(f'Unknown colour mode: {colour}')
    if not 72 <= dpi <= 1200:
        raise ScanError('The resolution must lie between 72 and 1200 dots per inch.')
    if not 20 <= quality <= 95:
        raise ScanError('The quality must lie between 20 and 95.')


def black(g, dpi):
    """grey page -> black and white, by the shade around each spot, so that yellowed corners do not turn black"""
    k = 8
    a = g.astype(np.float32)
    h, w = a.shape
    size = (max(1, w // k), max(1, h // k))
    n = max(1, round(dpi / 9 / k))

    def soft(x):
        x = np.pad(np.asarray(Image.fromarray(x).resize(size, Image.BOX), np.float64), n, mode='edge')
        c = np.pad(x, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        d = 2 * n + 1
        x = (c[d:, d:] - c[:-d, d:] - c[d:, :-d] + c[:-d, :-d]) / d**2
        return Image.fromarray(x.astype(np.float32))

    mean = soft(a)
    np.square(a, out=a)
    second = soft(a)
    # Only split on an exact 8:1 vertical grid. A row of overlap on each
    # side keeps the bilinear samples at each seam identical to a full resize.
    step = 256 if h % k == 0 else h
    result = np.empty((h, w), dtype=bool) if step < h else None
    for start in range(0, h, step):
        end = min(start + step, h)
        lo, hi = max(0, start - k), min(h, end + k)

        def band(im):
            if hi - lo < h:
                im = im.crop((0, lo // k, size[0], hi // k))
            return np.asarray(im.resize((w, hi - lo), Image.BILINEAR))[start - lo:end - lo]

        m = band(mean)
        d = a[start:end]
        np.subtract(band(second), m * m, out=d)
        np.maximum(d, 0, out=d)
        np.sqrt(d, out=d)
        d /= 128
        d -= 1
        d *= 0.18
        d += 1
        d *= m
        if result is None:
            return g > d
        np.greater(g[start:end], d, out=result[start:end])
    return result


def one(src, p, colour, straighten, dpi):
    """-> (picture, dots per inch): grey and colour are never enlarged beyond what the scan holds"""
    from .engine.twocol import angle

    n = src.native(p)
    z = min(dpi, n) if n >= 72 and colour != 'bw' else dpi  # black and white needs the finer grid for smooth letters
    im = src.render(p, z, gray=False, colour=colour == 'color')
    if colour != 'color':
        im = im.convert('L')
    if straighten:
        g = np.asarray(src.render(p, 400))
        t = angle(g) if g.std() >= 4 else 0
        if abs(t) >= 0.2:
            q = np.asarray(im)[::5, ::5]
            f = tuple(int(x) for x in np.median(q, (0, 1))) if q.ndim == 3 else int(np.median(q))
            im = im.rotate(t, resample=Image.BICUBIC, expand=True, fillcolor=f)
    return im, z


def packed(im, colour, dpi, quality, target='both'):
    """-> (file bytes, ending, entries of the PDF picture, bytes of the PDF picture)"""
    b = io.BytesIO()
    if colour != 'bw':
        im.save(b, 'JPEG', quality=quality, optimize=True, dpi=(dpi, dpi))
        space = '/DeviceRGB' if im.mode == 'RGB' else '/DeviceGray'
        return b.getvalue(), '.jpg', f'/ColorSpace {space} /BitsPerComponent 8 /Filter /DCTDecode', None
    import zlib

    B = black(np.asarray(im), dpi)
    im = Image.fromarray(B)
    if target != 'pdf':
        im.save(b, 'PNG', optimize=True, dpi=(dpi, dpi))
    if target == 'zip':
        return b.getvalue(), '.png', None, None
    png = None if target == 'pdf' else b.getvalue()
    head = '/ColorSpace /DeviceGray /BitsPerComponent 1 '
    try:  # as fax machines do it: smallest for print
        t = io.BytesIO()
        im.save(t, 'TIFF', compression='group4', tiffinfo={278: im.height, 262: 0})
        with Image.open(t) as q:
            x, y = q.tag_v2[273], q.tag_v2[279]
            if len(x) == 1 and q.tag_v2.get(266, 1) == 1:
                return (
                    png,
                    '.png',
                    head
                    + f'/Filter /CCITTFaxDecode /DecodeParms << /K -1 /Columns {im.width} /Rows {im.height} /BlackIs1 {"false" if q.tag_v2[262] == 0 else "true"} >>',
                    t.getvalue()[x[0] : x[0] + y[0]],
                )
    except (OSError, KeyError, ValueError):
        pass  # Pillow without libtiff
    return png, '.png', head + '/Filter /FlateDecode', zlib.compress(np.packbits(B, 1).tobytes(), 9)


class Pdf:
    """written page by page, so that a long book does not fill the memory"""

    def __init__(s, f, title):
        s.f = f
        s.at = {}
        s.kids = []
        s.n = 3
        f.write(b'%PDF-1.5\n%\xe2\xe3\xcf\xd3\n')
        s.title = title

    def obj(s, n, head, data=None):
        s.at[n] = s.f.tell()
        s.f.write(f'{n} 0 obj\n'.encode())
        if data is None:
            s.f.write(head.encode())
        else:
            s.f.write(f'<< {head} /Length {len(data)} >>\nstream\n'.encode() + data + b'\nendstream')
        s.f.write(b'\nendobj\n')

    def page(s, size, dpi, head, data):
        w, h = (x * 72 / dpi for x in size)
        i = s.n + 1
        s.n += 3
        s.obj(i, f'/Type /XObject /Subtype /Image /Width {size[0]} /Height {size[1]} {head}', data)
        s.obj(i + 1, '', f'{w:.3f} 0 0 {h:.3f} 0 0 cm /I Do'.encode())
        s.obj(
            i + 2,
            f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w:.3f} {h:.3f}] /Resources << /XObject << /I {i} 0 R >> >> /Contents {i + 1} 0 R >>',
        )
        s.kids.append(i + 2)

    def end(s):
        s.obj(1, '<< /Type /Catalog /Pages 2 0 R >>')
        s.obj(2, f'<< /Type /Pages /Count {len(s.kids)} /Kids [{" ".join(f"{k} 0 R" for k in s.kids)}] >>')
        t = '<feff' + s.title.encode('utf-16-be').hex() + '>'
        s.obj(3, f'<< /Title {t} /Producer (Scan to Text) >>')
        x = s.f.tell()
        s.f.write(f'xref\n0 {s.n + 1}\n0000000000 65535 f \n'.encode())
        for n in range(1, s.n + 1):
            s.f.write(f'{s.at[n]:010} 00000 n \n'.encode())
        s.f.write(f'trailer\n<< /Size {s.n + 1} /Root 1 0 R /Info 3 0 R >>\nstartxref\n{x}\n%%EOF\n'.encode())


def save(
    src,
    dst,
    pages=(),
    colour='gray',
    straighten=True,
    dpi=300,
    quality=85,
    progress=None,
    cancel=None,
    workers=0,
    maxtemp=77,
    title='',
):
    """-> {page: what went wrong}; an unreadable page is left out, and dst appears only when it is complete"""
    from . import pipeline as L

    check(dst, colour, dpi, quality)
    progress = progress or (lambda d, n, t: None)
    P = list(pages) or list(range(1, src.n + 1))
    from . import resume
    target = 'pdf' if dst.lower().endswith('.pdf') else 'zip'
    L.cool(maxtemp, cancel, lambda t: progress(0, len(P), t))
    tmp = resume.folder(src, ['image', colour, straighten, dpi, quality, target, P])
    suffix = ('.raw' if target == 'pdf' else '.png') if colour == 'bw' else '.jpg'
    part = dst + '~'
    err = {}
    pool = None
    try:
        got = {}
        for p in P:
            saved = resume.load(tmp, p)
            if saved:
                try:
                    if resume.digest(tmp / f'{p}{suffix}') == saved[1]:
                        got[p] = saved[0]
                except OSError:
                    pass
        progress(len(got), len(P), 'Starting')
        pool = L.Pool(src, L.Options(maxtemp=maxtemp), min(L.workers(workers), len(P)))
        pool.notify = lambda t: progress(len(got), len(P), t)
        jobs = [(p, colour, straighten, dpi, quality, tmp, target) for p in P if p not in got]
        for p, q, e in pool.run(L.tidy, jobs, cancel):
            got[p] = q
            if e:
                err[p] = e
            else:
                resume.store(tmp, p, [q, resume.digest(tmp / f'{p}{suffix}')])
            progress(len(got), len(P), f'Page {p} cleaned')
        pool = None
        if len(err) == len(P):
            raise ScanError('No page could be cleaned: ' + next(iter(err.values())))
        pdf = target == 'pdf'
        with open(part, 'wb') as f:
            z = Pdf(f, title or src.name.replace('_', ' ')) if pdf else zipfile.ZipFile(f, 'w', zipfile.ZIP_STORED)
            for p in P:
                L.cool(maxtemp, cancel, lambda t: progress(len(P), len(P), t))
                if p in err:
                    continue
                size, d, end, head = got[p]
                n = os.path.join(tmp, f'{p}')
                if pdf:
                    with open(n + ('.raw' if os.path.exists(n + '.raw') else end), 'rb') as i:
                        z.page(size, d, head, i.read())
                else:
                    z.write(n + end, f'page_{p:05}{end}')
            z.end() if pdf else z.close()
        os.replace(part, dst)
        if not err:
            shutil.rmtree(tmp, ignore_errors=True)
        return err
    except BaseException:
        if pool:
            pool.stop()
        if os.path.exists(part):
            os.remove(part)
        raise
