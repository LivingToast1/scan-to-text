"""What was measured for each listed model, for the "Test results" window and for the automatic choice.

Only recorded measurements stand here, each with its date, its test and the computer it ran on. Where nothing was
measured the window says "Not yet tested". Source: review14/model-trials/results-20261231.md.

`better` says whether a model may be chosen automatically in place of the base model. It is True only when the
accuracy trials on hand-checked text and on whole books have passed. None have yet, so every value is False."""

MACHINE = '12-thread processor (boost off); Radeon RX 7600 8 GB, Vulkan'
DAY = '2026-12-31'
CEILING = 1.5  # Automatic accepts a model no slower than 1.5 x the base model on the processor. Set after the
#                timings were seen: a cautious rule, not a finding. It never limits what the user may pick by hand.
UNTESTED = 'Not yet tested'

TEXT_TEST = '246 misreads put into real sentences (82 items, 3 runs)'
VISION_TEST = '295 printed lines, compared with the finished text of the same books (not hand-checked)'

R = {
    'qwen3-1.7b': dict(
        better=False,
        cpu_s=1.70,
        gpu_s=0.21,
        unit='seconds per correction request',
        scores=[(TEXT_TEST, 'corrected 153, changed wrongly 24, other words altered 37')],
        cautions=[],
    ),
    'qwen3.5-4b': dict(
        better=False,
        cpu_s=3.69,
        gpu_s=0.47,
        unit='seconds per correction request',
        scores=[
            (TEXT_TEST, 'corrected 204, changed wrongly 17, other words altered 26'),
            ('24 book titles looked up', 'right 10, poor 10, fell back to the catalogue 4'),
        ],
        cautions=[
            'About twice as slow as the base model.',
            'Results differed between runs, and it did no less harm than the base model.',
        ],
    ),
    'glm-ocr': dict(
        better=False,
        cpu_s=1.98,
        gpu_s=0.33,
        unit='seconds per line',
        scores=[(VISION_TEST, 'words agreeing: all 96.9 %, Latin 91.9 %, Greek 56.2 %')],
        cautions=['Weak on Greek.'],
    ),
    'paddleocr-vl-1.8': dict(
        better=False,
        cpu_s=4.01,
        gpu_s=0.39,
        unit='seconds per line',
        scores=[
            (VISION_TEST, 'words agreeing: all 97.7 %, Latin 93.2 %, Greek 82.1 %'),
            ('Line by line against GLM-OCR', 'better on 39 lines, worse on 12; Greek lines 19 to 1'),
        ],
        cautions=['Twice as slow as the base model on the processor.'],
    ),
    'minicpm-ocr-1.0': dict(
        better=False,
        cpu_s=6.26,
        gpu_s=0.63,
        unit='seconds per line',
        scores=[(VISION_TEST, 'words agreeing: all 97.4 %, Latin 92.8 %, Greek 66.4 %')],
        cautions=['Three times as slow as the base model on the processor.'],
    ),
}
NOT_YET = ['Hand-checked text', 'Whole books from start to finish', 'Hebrew']


def get(id, data=None):
    return (R if data is None else data).get(id)


def seconds(id, backend, data=None):
    r = get(id, data)
    return r and r.get('gpu_s' if backend == 'gpu' else 'cpu_s')


def report(entry, data=None):
    """the text of the "Test results" window for one model"""
    r = get(entry['id'], data)
    L = [entry['label'], f'Licence: {entry["licence"]}. Needs about {entry["ram_gb"]} GB of memory.', '']
    if not r:
        return '\n'.join(L + [UNTESTED + '. This model is not in the tested list.'])
    L.append(f'Measured {DAY} on: {MACHINE}. Other computers will differ.')
    L.append('')
    L.append('Accuracy')
    L += [f'  {test}: {score}' for test, score in r['scores']] or ['  ' + UNTESTED]
    L += [f'  {x}: {UNTESTED}' for x in NOT_YET]
    L.append('')
    L.append('Speed')
    for name, key in (('Processor only', 'cpu_s'), ('Graphics card', 'gpu_s')):
        L.append(f'  {name}: ' + (f'{r[key]:.2f} {r["unit"]}' if r.get(key) else UNTESTED))
    if r['cautions']:
        L += ['', 'Known weaknesses'] + ['  ' + c for c in r['cautions']]
    L += ['', 'Automatic selection: ' + ('default' if entry['default'] else 'eligible where it fits' if r['better'] else 'awaiting accuracy trials')]
    return '\n'.join(L)
