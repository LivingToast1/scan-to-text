"""Private run records and a separate, minimal public issue draft."""

import os, shutil, tempfile
from urllib.parse import urlencode
from . import __version__
from .tools import BY, level


def ranges(numbers):
    groups = []
    for n in numbers:
        if groups and n == groups[-1][1] + 1:
            groups[-1][1] = n
        else:
            groups.append([n, n])
    return ', '.join(str(a) if a == b else f'{a}-{b}' for a, b in groups) or 'None'


def review_reasons(notes):
    pages = notes.get('pages', {})
    reasons = {'low_confidence': [], 'unread_lines': [], 'retake_single_page': []}
    for p in sorted(notes.get('check', [])):
        info = pages.get(p, pages.get(str(p), {}))
        low = info.get('low_confidence')
        if low:
            reasons['low_confidence'].append(p)
            if info.get('retake_single_page'):
                reasons['retake_single_page'].append(p)
        if not low or info.get('unread_lines'):
            reasons['unread_lines'].append(p)
    return reasons


def warnings_for(notes):
    labels = {'low_confidence': 'Low OCR confidence. Compare with the scan',
              'unread_lines': 'Check for missed lines',
              'retake_single_page': 'Two pages may be visible. Retake one page at a time'}
    return [labels[key] + ': ' + ranges(pages) for key, pages in review_reasons(notes).items() if pages]


def status(notes, key):
    item = notes.get(key)
    if item is None:
        return 'Not run'
    return 'Stopped early' if item.get('stopped') else 'Completed'


def used(notes, key='model'):
    """which model read, whether it is a verified listed one, and what ran it"""
    m = notes.get(key) or {}
    if not m.get('name'):
        return ''
    out = f'; {m["name"]}'
    if m.get('listed') is not None:
        out += ' (verified)' if m['listed'] else ' (untested model)'
    if m.get('backend'):
        out += ', on the ' + ('graphics card' if m['backend'] == 'gpu' else 'processor')
        if m.get('backend_note') and m['backend'] == 'cpu':
            out += ' (' + m['backend_note'].rstrip('.') + ')'
    if m.get('choice'):
        out += ', chosen ' + m['choice']
    return out


def markdown(r, o):
    n = r.notes
    empty = [p for p, pg in zip(r.numbers, r.pages) if not pg and p not in r.errors and p not in n.get('blank', [])]
    ctx = n.get('context', {})
    layer = n.get('extracted', [])
    raw = [p for p in r.numbers if p not in layer and p not in r.errors]
    lines = [
        '# Scan to Text conversion record',
        '',
        f'- Version: {__version__}',
        f'- Scan pages: {ranges(r.numbers)}',
        f'- Speed and accuracy: {level(o.tools) or "Custom"}',
        '- Languages: ' + ', '.join(o.langs),
        '',
        '## Processing history',
        '',
        '- Step 0: ' + (n.get('lookup') or 'Not run'),
        '- Embedded text retained: ' + ranges(layer),
        '- OCR pages: ' + ranges(raw),
        *['- PDF warning: ' + warning for warning in n.get('pdf_warnings', ())],
        '- Adaptive contrast: ' + ranges(n.get('contrast', [])),
        f'- Contrast corrections: {len(n.get("contrast_fixes",[]))}',
        '- Likely blank (preserved): ' + ranges(n.get('blank', [])),
        '- Title lookup model: ' + (n.get('lookup_model') or {}).get('state', 'Not run') + used(n, 'lookup_model'),
        '- Contextual review: ' + ctx.get('state', 'Not run') + used(n, 'context'),
        f'- Context candidates checked: {ctx.get("checked",0)}; proposed: {ctx.get("proposed",0)}; image agreement: {ctx.get("agreed",0)}; applied: {ctx.get("corrected",0)}',
        '- Double-check: ' + status(n, 'recheck'),
        '- Local image model: ' + status(n, 'model') + used(n),
        f'- Comparison texts used: {n.get("stats",{}).get("texts_used",0)}',
        f'- Letters corrected: {n.get("letters",0)}',
        '- Pages repaired: ' + ranges(n.get('repaired', [])),
        '',
        '## Tools enabled for conversion',
        '',
    ]
    lines.extend('- ' + BY[t].name for t in o.tools if t in BY)
    if not o.tools:
        lines.append('- Basic reading only')
    lines.extend(
        [
            '',
            'Conditional tools may skip pages that do not need them.',
            '',
            '## Review',
            '',
            '- No text recognized: ' + ranges(empty),
            '- Failed: ' + ranges(sorted(r.errors)),
            *['- ' + message for message in warnings_for(n)],
            f'- Words awaiting review: {len(n.get("review",[]))}',
            '',
        ]
    )
    return '\n'.join(lines)


def issue(bad_scan=False, r=None, o=None):
    kind = 'Bad scan' if bad_scan else 'Bug'
    body = f'Version: {__version__}\n'
    if r is not None and o is not None:
        body += f'Pages selected: {len(r.numbers)}; failed: {len(r.errors)}\nLevel: {level(o.tools) or "Custom"}\n'
        body += 'Tools: ' + ', '.join(t for t in o.tools if t in BY) + '\n'
        body += 'Local image model: ' + status(r.notes, 'model') + used(r.notes) + '\n'
    body += '\nDevice and OS:\nSteps to reproduce:\nExpected result:\nActual result:\n'
    if bad_scan:
        body += 'Affected pages and print quality:\n'
    body += '\nPublic issue: remove private information before submitting.'
    return 'https://github.com/LivingToast1/scan-to-text/issues/new?' + urlencode(
        dict(title=f'[{kind}] Describe the problem', body=body)
    )


def save(r, src, o, dst):
    result = _save(r, src, o, dst)
    if os.path.splitext(dst)[1].lower() != '.md':
        _release(r)
    return result


def _release(r):
    cache = getattr(r, '_resume_dir', None)
    if cache:
        for page in r.numbers:
            try:
                (cache / str(page)).unlink(missing_ok=True)
            except OSError:
                pass
        try:
            cache.rmdir()
        except OSError:
            pass
        del r._resume_dir


def _save(r, src, o, dst):
    from .export import export
    from .perplexity import scan, packed

    suffix = os.path.splitext(dst)[1].lower()
    if suffix not in ('.md', '.zip'):
        return export(r, dst, 'hyphens' in o.tools, src.paths)
    if os.path.exists(dst) and any(os.path.samefile(dst, p) for p in src.paths):
        raise ValueError('The scan itself cannot be overwritten.')
    with tempfile.TemporaryDirectory() as d:
        path = lambda name: os.path.join(d, name)
        result = path('Tools.md')
        if suffix == '.zip':
            scan(src, r.numbers, path('Scan.pdf'))
            export(r, path('Text.pdf'), 'hyphens' in o.tools)
        with open(result, 'w', encoding='utf8') as f:
            f.write(markdown(r, o))
        if suffix == '.zip':
            packed([path('Scan.pdf'), path('Text.pdf'), result], path('Review.zip'))
            result = path('Review.zip')
        shutil.copyfile(result, dst)
