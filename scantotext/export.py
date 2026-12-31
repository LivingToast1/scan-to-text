"""Results as PDF, OpenDocument text or plain text."""

import os, re, tempfile, zipfile, unicodedata
from xml.sax.saxutils import escape
from . import NAME, __version__
from .engine.mkpdf import paras, make


def write_review(stream, rows):
    stream.write('page\ttext\tother reading\tsource\n')
    for row in rows:
        values = (row['page'], row['old'], row['suggest'] or '', row['why'])
        stream.write('\t'.join(' '.join(str(value).split()) for value in values) + '\n')


def blocks(pg, join):
    B = [(t, p) for t, P in paras(pg, join) for p in P if p.strip()]
    return [b for b in B if b[0] != 'margin'], [p for t, p in B if t == 'margin']


def odt(r, dst, join=True):
    def style(text, name):
        for c in text:
            direction = unicodedata.bidirectional(c)
            if direction in ('R', 'AL'):
                return name + '_RTL'
            if direction == 'L':
                break
        return name

    st = '''<style:style style:name="Pg" style:family="paragraph" style:parent-style-name="Scan_20_page"><style:paragraph-properties fo:break-before="page"/></style:style>'''
    x = []
    bad = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
    e = lambda s: escape(bad.sub('', s))
    x.append(f'<text:h text:style-name="{style(r.title,"Title")}" text:outline-level="1">{e(r.title)}</text:h>')
    for i, (n, pg) in enumerate(zip(r.numbers, r.pages)):
        x.append(f'<text:p text:style-name="{"Pg" if i else "Scan_20_page"}">Scan page {n}</text:p>')
        B, M = blocks(pg, join)
        if not B and not M:
            x.append('<text:p text:style-name="Scan_20_page">[No text recognised on this page of the scan]</text:p>')
        for t, p in B:
            name = style(p, 'Notes' if t == 'col' else 'Text_20_body')
            x.append(f'<text:p text:style-name="{name}">{e(p)}</text:p>')
        if M:
            x.append(f'<text:p text:style-name="Margin_20_note">Margin: {e(" | ".join(M))}</text:p>')
    ns = 'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" xmlns:dc="http://purl.org/dc/elements/1.1/" office:version="1.3"'
    H = '<?xml version="1.0" encoding="UTF-8"?>\n'
    P = (
        lambda n, d, par, tx, parent='Standard': f'<style:style style:name="{n}" style:display-name="{d}" style:family="paragraph" style:parent-style-name="{parent}"><style:paragraph-properties {par}/><style:text-properties {tx}/></style:style>'
    )
    styles = (
        H
        + f'<office:document-styles {ns}><office:font-face-decls><style:font-face style:name="Serif" svg:font-family="\'DejaVu Serif\', \'Liberation Serif\', serif" style:font-family-generic="roman"/></office:font-face-decls><office:styles><style:default-style style:family="paragraph"><style:text-properties style:font-name="Serif" fo:font-size="11pt" fo:language="zxx" fo:country="none"/></style:default-style><style:style style:name="Standard" style:family="paragraph" style:class="text"/>'
        + P('Text_20_body', 'Text body', 'fo:margin-bottom="0.2cm" fo:line-height="120%"', 'fo:font-size="11pt"')
        + P('Notes', 'Notes', 'fo:margin-bottom="0.1cm"', 'fo:font-size="9pt"')
        + P(
            'Margin_20_note',
            'Margin note',
            'fo:margin-top="0.2cm" fo:margin-bottom="0.1cm"',
            'fo:font-size="9pt" fo:color="#444444"',
        )
        + P(
            'Scan_20_page',
            'Scan page',
            'fo:margin-bottom="0.3cm" fo:keep-with-next="always"',
            'fo:font-size="8pt" fo:color="#666666"',
        )
        + P('Title', 'Title', 'fo:margin-bottom="0.4cm"', 'fo:font-size="16pt" fo:font-weight="bold"')
        + ''.join(P(n + '_RTL', n + ' RTL', 'style:writing-mode="rl-tb" fo:text-align="start"', '', n)
                  for n in ('Title', 'Notes', 'Text_20_body'))
        + '</office:styles><office:automatic-styles><style:page-layout style:name="L"><style:page-layout-properties fo:page-width="21.59cm" fo:page-height="27.94cm" fo:margin="2.2cm"/></style:page-layout></office:automatic-styles><office:master-styles><style:master-page style:name="Standard" style:page-layout-name="L"/></office:master-styles></office:document-styles>'
    )
    content = (
        H
        + f'<office:document-content {ns}><office:automatic-styles>{st}</office:automatic-styles><office:body><office:text>'
        + '\n'.join(x)
        + '</office:text></office:body></office:document-content>'
    )
    meta = (
        H
        + f'<office:document-meta {ns}><office:meta><meta:generator>{NAME} {__version__}</meta:generator><dc:title>{e(r.title)}</dc:title></office:meta></office:document-meta>'
    )
    man = (
        H
        + '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3"><manifest:file-entry manifest:full-path="/" manifest:version="1.3" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
        + ''.join(
            f'<manifest:file-entry manifest:full-path="{n}.xml" manifest:media-type="text/xml"/>'
            for n in ('content', 'styles', 'meta')
        )
        + '</manifest:manifest>'
    )
    with zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo('mimetype'), 'application/vnd.oasis.opendocument.text', zipfile.ZIP_STORED)
        for n, s in (
            ('content.xml', content),
            ('styles.xml', styles),
            ('meta.xml', meta),
            ('META-INF/manifest.xml', man),
        ):
            z.writestr(n, s)


def txt(r, dst, join=True):
    with open(dst, 'w', encoding='utf8') as f:
        for n, pg in zip(r.numbers, r.pages):
            B, M = blocks(pg, join)
            f.write(
                f'[Scan page {n}]\n\n'
                + ''.join(p + '\n\n' for _, p in B)
                + ('Margin: ' + ' | '.join(M) + '\n\n' if M else '')
            )


def pdf(r, dst, join=True):
    notices = []
    make(r.pages, r.title, dst, r.title, r.numbers, join, r.notes.get('blank', ()), notices)
    r.notes['pdf_warnings'] = notices
    if any(pg and pg[0][0] == 'layer' for pg in r.pages):
        from .layer import verify

        verify(r, dst)


FORMATS = {'.pdf': pdf, '.odt': odt, '.txt': txt}


def page_text(pg, join=True):
    B, M = blocks(pg, join)
    return '\n\n'.join([p for _, p in B] + (['Margin: ' + ' | '.join(M)] if M else []))


def export(r, dst, join=True, protect=()):
    """write by file ending; a finished file replaces an older one only when complete, and never a scan"""
    e = os.path.splitext(dst)[1].lower()
    if e not in FORMATS:
        raise ValueError('Export needs a file name ending in .pdf, .odt or .txt')
    if os.path.exists(dst) and any(os.path.exists(p) and os.path.samefile(p, dst) for p in protect):
        raise ValueError('The scan itself cannot be overwritten. Choose another name.')
    h, t = tempfile.mkstemp(suffix=e)
    os.close(h)
    try:
        FORMATS[e](r, t, join)
        with open(t, 'rb') as a, open(dst, 'wb') as b:  # written in place: file portals do not allow renaming
            while c := a.read(1 << 20):
                b.write(c)
    finally:
        os.unlink(t)
