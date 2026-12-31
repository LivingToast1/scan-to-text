"""Optional OCR probe: python -m tests.language_probes.

Uses generated pages only. Requires DejaVu, MathJax Fraktur, Pillow with
right-to-left support, Noto Sans Syriac, and all twenty Tesseract models.
"""

import time
from unittest.mock import Mock, patch
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from scantotext import auto, pipeline

E = 'These are the words of a story written in the hills of the north.'
F = 'Das Buch ist auf dem Tisch und die Kinder lesen mit der Mutter.'
G = 'Ο άνθρωπος που ζει στην πόλη έχει ένα βιβλίο για τα παιδιά.'
A = 'ὁ λόγος ἦν πρὸς τὸν θεόν καὶ θεὸς ἦν ὁ λόγος.'
L = 'Quoniam autem veritas ipsa nobis in scripturis ostenditur.'
CASES = [
    ('fraktur', [E] + [F]*4, 'eng+frk'),
    ('fraktur note', [E]*4 + [F], 'eng+frk'),
    ('roman type', [E]*3 + [F]*2, 'eng+deu'),
    ('modern', [G]*5, 'ell'),
    ('ancient', [A]*5, 'grc'),
    ('modern note', [E]*4 + [G], 'eng+ell'),
    ('ancient note', [E]*4 + [A], 'eng+grc'),
    ('short Greek', [A], 'grc'),
    ('short Latin', [L], 'lat'),
    ('Latin', [L]*6, 'lat'),
    ('Latin note', [E]*4 + ['Gloria Patri et Filio et Spiritui Sancto.'], 'eng+lat'),
    ('Latin phrase', [E]*5 + ['Sola fide, sola gratia, sola scriptura.'], 'eng+lat'),
    ('English', [E]*4, 'eng'),
    ('abbreviation', ['The story in the book was written in AD 400 by Smith et al.']*5, 'eng'),
    ('French', ['Le livre est sur la table et les enfants sont dans la cour.']*5, 'fra'),
    ('Italian', ['Il libro della scuola che sono tornato per una visita con gli studenti.']*4, 'ita'),
    ('Spanish', ['El libro de la escuela que los niños leen en casa con una amiga.']*5, 'spa'),
    ('Middle English', ['Whan the knyght hadde seyde that he wolde han hir book.']*5, 'enm'),
    ('Middle French', ['Le roy estoit en la ville et il avoit faict venir nostre ami.']*5, 'frm'),
    ('Hebrew', ['הספר החדש מונח על השולחן בבית של המורה בעיר הגדולה']*5, 'heb'),
    ('Italian prose', ['Le persone che lavorano nella città si incontrano ogni giorno in piazza.']*5, 'ita'),
    ('Latin caption', [E]*4 + ['Ad fontes.'], 'eng+lat'),
    ('Dutch', ['Het boek van de kinderen ligt op de tafel en is voor het gezin.']*5, 'nld'),
    ('Portuguese', ['As crianças estão na escola e não sabem que o livro é para elas.']*5, 'por'),
    ('Russian', ['На столе лежит новая книга о природе и жизни людей в городе.']*5, 'rus'),
    ('Armenian', ['Այս գրքում գրված են բազմաթիվ հետաքրքիր պատմություններ։']*5, 'hye'),
    ('Arabic', ['قرأ التلاميذ في المدرسة قصة جميلة عن المدينة القديمة']*5, 'ara'),
    ('Syriac', ['ܒܪܫܝܬ ܐܝܬܘܗܝ ܗܘܐ ܡܠܬܐ ܘܗܘ ܡܠܬܐ ܐܝܬܘܗܝ ܗܘܐ ܠܘܬ ܐܠܗܐ']*5, 'syr'),
    # A single period spelling should not force an early model.
    ('Old Italian', ['Il libro che egli haveva nella casa della madre era assai bello.']*5, 'ita'),
    ('Old Spanish', ['El libro de los niños que estava en la casa y en la calle.']*5, 'spa'),
]


def render(name, lines):
    im = Image.new('L', (1600, 82*len(lines)+90), 255)
    for j, line in enumerate(lines):
        fraktur = line == F and name.startswith('fraktur')
        font = 'DejaVuSans.ttf' if name in ('Hebrew', 'Armenian', 'Arabic') else 'DejaVuSerif.ttf'
        if name == 'Syriac':
            font = 'NotoSansSyriac-Regular.ttf'
        if fraktur:
            font = '/usr/share/fonts/opentype/mathjax/MathJax_Fraktur-Regular.otf'
        ImageDraw.Draw(im).text((65, 25 + j*82), line, font=ImageFont.truetype(font, 45 if fraktur else 39), fill=0)
    return np.asarray(im)


def run(module=auto):
    available = pipeline.languages()
    from scantotext.packs import PACKS
    missing = set(auto.LNAME) - available - PACKS.keys()
    if missing:
        raise RuntimeError('Missing models: ' + ', '.join(sorted(missing)))
    options = pipeline.Options(langs=tuple(code for code in auto.LNAME if code in available), maxtemp=78)
    src = Mock()
    src.native.return_value = 400
    src.words.return_value = 0
    matches = 0
    with patch.object(pipeline, 'O', options), patch.object(pipeline, 'S', src):
        cases = [c for c in CASES if set(c[2].split('+')) <= available]
        for name, lines, expected in cases:
            pipeline.cool(options.maxtemp)
            src.render.return_value = render(name, lines)
            start = time.monotonic()
            report = module.sample(1)
            choice = module.decide([report], installed=options.langs)
            matches += set(expected.split('+')) == set(choice['langs'])
            print(name, expected, '+'.join(choice['langs']), round(time.monotonic() - start, 2), flush=True)
    print(f'{matches}/{len(cases)} exact language sets; {len(CASES)-len(cases)} unavailable')


if __name__ == '__main__':
    run()
