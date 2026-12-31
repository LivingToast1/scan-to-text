"""Command line. Exit codes: 0 done; 1 some pages failed; 2 wrong use or unreadable file; 3 stopped."""

import argparse, json, os, sys, threading
from . import __version__
from .report import review_reasons, warnings_for
from .tools import TOOLS, LANGS, DEFAULT, BY, LEVELS, paced


def main(argv=None):
    a = argparse.ArgumentParser(
        prog='scan-to-text',
        description='Turn a scanned book or article into text. The scan is never changed.',
        epilog='Example: scan-to-text convert book.pdf --auto -o book.odt -o book_text.pdf',
    )
    a.add_argument('--version', action='version', version=__version__)
    s = a.add_subparsers(dest='cmd', required=True, metavar='convert | suggest | tools | language')
    from .packs import PACKS, install
    add = s.add_parser('language', help='download and verify an optional OCR language')
    add.add_argument('code', choices=PACKS)

    def common(p):
        p.add_argument('scan', nargs='+', help='one PDF, or one or more images')
        p.add_argument('--pages', default='', help='for example 1-20,35')
        p.add_argument('--json', action='store_true', help='print the report as JSON')
        p.add_argument('--quiet', action='store_true')
        p.add_argument('--password')
        p.add_argument('--workers', type=int, default=0,
                       help='0 selects automatically; 1-32 sets a limit, capped at available threads')
        p.add_argument('--max-temp', type=int, default=77, help='pause above this processor temperature, 0 disables Linux CPU polling')

    c = s.add_parser('convert', help='convert a scan')
    common(c)
    c.add_argument(
        '-o',
        '--output',
        action='append',
        required=True,
        help='.pdf, .odt, .txt, .md or .zip (--mode image: .pdf or .zip); may be given more than once',
    )
    c.add_argument(
        '--mode',
        choices=('ocr', 'image'),
        default='ocr',
        help='image: a cleaned copy of the pages, no text recognition',
    )
    c.add_argument('--color-mode', choices=('gray', 'color', 'bw'), default='gray', help='with --mode image')
    c.add_argument('--dpi', type=int, default=300, help='with --mode image: highest resolution')
    c.add_argument('--quality', type=int, default=85, help='with --mode image: of the JPEG pictures, 20 to 95')
    c.add_argument('--auto', action='store_true', help='choose tools and languages from sample pages')
    c.add_argument('--force-ocr', action='store_true', help='ignore any embedded PDF text')
    c.add_argument('--lookup', action='store_true', help='allow public library lookup before PDF conversion')
    c.add_argument('--book', default='', help='local title override for --lookup')
    c.add_argument('--tools', help='comma-separated tool names; see "tools"')
    c.add_argument(
        '--level',
        type=int,
        choices=range(1, len(LEVELS) + 1),
        help='1 (fastest) to 5 (most accurate): sets the tools that decide speed',
    )
    c.add_argument('--with', dest='plus', default='', help='tools to add')
    c.add_argument('--without', default='', help='tools to leave out')
    c.add_argument('--lang', help='languages, for example eng+lat')
    c.add_argument('--compare', action='append', default=[], metavar='TEXT', help='plain text of the same work')
    c.add_argument('--title')
    c.add_argument('--model', metavar='FOLDER', help='folder of a local reading model; switches "confirm" on')
    c.add_argument(
        '--confirm-lines',
        type=int,
        default=60,
        metavar='N',
        help='lines the model reads as a random sample; 0 for every line',
    )
    c.add_argument('--review', metavar='FILE', help='write the words that are still open as a list (.tsv)')
    c.add_argument('--work', help='folder for finished pages, so a stopped run can go on')
    c.add_argument('--force', action='store_true', help='replace existing output files')
    g = s.add_parser('suggest', help='only say which tools fit a scan, and why')
    common(g)
    t = s.add_parser('tools', help='list tools and languages')
    t.add_argument('--json', action='store_true')
    o = a.parse_args(argv)
    if o.cmd == 'language':
        try:
            print('Installed:', install(o.code))
            return 0
        except (ValueError, OSError) as exc:
            print('Language installation failed:', exc, file=sys.stderr)
            return 1
    say = lambda *x: None if getattr(o, 'quiet', False) else print(*x, file=sys.stderr, flush=True)
    if o.cmd == 'tools':
        if o.json:
            print(
                json.dumps(
                    dict(
                        tools=[t._asdict() for t in TOOLS],
                        default=DEFAULT,
                        levels=[l._asdict() for l in LEVELS],
                        languages=dict(LANGS),
                    ),
                    ensure_ascii=False,
                    indent=1,
                )
            )
        else:
            for t in TOOLS:
                print(f'{t.id:12} {t.name}. {t.summary}\n{"":13}Best for: {t.best}')
            print('\nLevels, for --level:')
            for i, l in enumerate(LEVELS, 1):
                print(f'{i} {l.name}. {l.summary} ({",".join(l.tools)})')
            print('\nLanguages: ' + ', '.join(f'{k} ({v})' for k, v in LANGS))
        return 0
    from .source import Source, ScanError, parse_pages
    from .pipeline import Options, convert, Cancelled

    last = [-1]

    def prog(d, n, x):
        q = int(20 * d / max(1, n))
        if q != last[0] or d == n or x.startswith(('Cooling', 'Cooled')):
            last[0] = q
            say(f'{d}/{n} {x}')

    try:
        ls = lambda x: [i.strip() for i in x.split(',') if i.strip()]
        if o.cmd == 'convert':
            for f in o.output:
                if o.mode == 'image':
                    from .clean import check

                    check(f, o.color_mode, o.dpi, o.quality)
                elif os.path.splitext(f)[1].lower() not in ('.pdf', '.odt', '.txt', '.zip', '.md'):
                    raise ScanError(f'Output must end in .pdf, .odt, .txt, .zip or .md: {f}')
                if os.path.exists(f) and not o.force:
                    raise ScanError(f'{f} exists already. Use --force to replace it.')
                if any(os.path.abspath(f) == os.path.abspath(p) for p in o.scan):
                    raise ScanError('The scan itself cannot be overwritten.')
                if not os.path.isdir(os.path.dirname(os.path.abspath(f))):
                    raise ScanError(f'Folder not found for {f}')
            bad = [x for v in (o.tools or '', o.plus, o.without) for x in ls(v) if x not in BY]
            if bad:
                raise ScanError('Unknown tool: ' + ', '.join(bad))
            texts = []
            for f in o.compare:
                if not os.path.isfile(f):
                    raise ScanError(f'File not found: {f}')
                with open(f, encoding='utf8', errors='replace') as h:
                    texts.append(h.read())
        src = Source(o.scan, o.password)
        P = parse_pages(o.pages, src.n)
        if o.cmd == 'convert' and o.mode == 'image':
            return image(o, src, P, ls, prog, say)
        ch = None
        if o.cmd == 'suggest' or o.auto or not o.tools and not o.level:
            from .auto import choose

            ch = choose(
                src, P, prog, compare=o.cmd == 'convert' and bool(texts), model=o.cmd == 'convert' and bool(o.model),
                worker_limit=o.workers, maxtemp=o.max_temp,
            )
            ch['reasons'] = {k: list(v) for k, v in ch['reasons'].items()}
            last[0] = -1
        if o.cmd == 'suggest':
            if o.json:
                print(json.dumps(ch, ensure_ascii=False, indent=1))
            else:
                print('Languages: ' + '+'.join(ch['langs']))
                for t in TOOLS:
                    print(f'{"on " if ch["reasons"][t.id][0] else "off"} {t.id:12} {ch["reasons"][t.id][1]}')
                for x in ch['notes']:
                    print('Note: ' + x)
            return 0
        if ch and ch.get('language_warning') and not o.lang:
            if ch['needs_language']:
                raise ScanError(ch['language_warning'] + ' Install the data or specify --lang.')
            say(ch['language_warning'])
        T = ls(o.tools) if o.tools else ch['tools'] if ch else []
        if o.level:
            T = paced(T, o.level)
        include, exclude = set(ls(o.plus)), set(ls(o.without))
        T = [
            t.id
            for t in TOOLS
            if (t.id in T or t.id in include or t.id == 'compare' and texts or t.id == 'confirm' and o.model)
            and t.id not in exclude
        ]
        if o.lang is not None:
            L = [code.strip() for code in o.lang.replace(',', '+').split('+') if code.strip()]
            if not L:
                raise ScanError('Choose at least one language.')
        else:
            L = ch['langs'] if ch else ['eng']
        from .capacity import plan, describe
        capacity = plan(o.workers, len(P))
        say(describe(capacity))
        say('Tools: ' + ', '.join(T) + '; languages: ' + '+'.join(L))
        options = Options(
            tuple(T),
            tuple(L),
            tuple(P),
            tuple(texts),
            capacity['workers'],
            o.model or '',
            o.confirm_lines,
            maxtemp=o.max_temp,
            force_ocr=o.force_ocr,
            lookup=o.lookup,
            book=o.book,
        )
        r = convert(
            src,
            options,
            prog,
            threading.Event(),
            o.work,
        )
        if o.title:
            r.title = o.title
        rv = r.notes.get('review', [])
        mo = r.notes.get('model')
        if o.review:
            with open(o.review, 'w', encoding='utf8') as h:
                from .export import write_review
                write_review(h, rv)
        from .report import save

        for f in o.output:
            save(r, src, options, f)
            say('Written: ' + f)
        rep = dict(
            capacity=capacity,
            tools=T,
            languages=L,
            pages=len(r.pages),
            words=r.notes['words'],
            letters_corrected=r.notes['letters'],
            pages_repaired=r.notes['repaired'],
            extracted=r.notes['extracted'],
            lookup=r.notes.get('lookup', ''),
            likely_blank=r.notes.get('blank', []),
            adaptive_contrast=r.notes.get('contrast', []),
            contrast_corrections=r.notes.get('contrast_fixes', []),
            verified_pdf_text=r.notes.get('layer_verified', []),
            pdf_warnings=r.notes.get('pdf_warnings', []),
            pages_to_check=r.notes['check'],
            review_reasons=review_reasons(r.notes),
            failed=r.errors,
            comparison={k: v for k, v in r.notes['stats'].items() if k in ('fixed', 'texts_used', 'texts_unused')},
            double_check=r.notes.get('recheck'),
            model=mo,
            to_review=len(rv),
            notes=ch['notes'] if ch else [],
            output=o.output,
        )
        if o.json:
            print(json.dumps(rep, ensure_ascii=False, indent=1))
        else:
            print(
                f'{rep["pages"]} pages, {rep["words"]} words, {rep["letters_corrected"]} words corrected, {len(rep["pages_repaired"])} pages repaired.'
            )
            if rep['lookup']:
                print('Step 0: ' + rep['lookup'])
            if 'recheck' in r.notes:
                print(f"Double-check: {len(r.notes['recheck']['fixed'])} words corrected.")
            if mo:
                from .model import sentence

                print(sentence(mo))
            if rv:
                print(f'{len(rv)} words are still open' + ('.' if o.review else '; --review FILE lists them.'))
            for message in warnings_for(r.notes):
                print(message)
            for p, e in r.errors.items():
                print(f'Page {p} failed: {e}')
        return 1 if r.errors else 0
    except (ScanError, ValueError) as e:
        print(f'Error: {e}', file=sys.stderr)
        return 2
    except (KeyboardInterrupt, Cancelled):
        print('Stopped.', file=sys.stderr)
        return 3


def image(o, src, P, ls, prog, say):
    """convert --mode image"""
    from .clean import save
    from .source import ScanError

    used = [
        n
        for n, v in (
            ('--auto', o.auto),
            ('--force-ocr', o.force_ocr),
            ('--lookup', o.lookup),
            ('--level', o.level),
            ('--with', o.plus),
            ('--lang', o.lang),
            ('--compare', o.compare),
            ('--model', o.model),
            ('--review', o.review),
            ('--work', o.work),
        )
        if v
    ]
    bad = [t for t in ls(o.tools or '') if t != 'straighten']
    if used or bad:
        raise ScanError('Not for --mode image, which reads no text: ' + ', '.join(used + bad))
    T = [t for t in (ls(o.tools) if o.tools else ['straighten']) if t not in ls(o.without)]
    from .capacity import plan, describe
    capacity = plan(o.workers, len(P))
    say(describe(capacity))
    for f in o.output:
        E = save(
            src,
            f,
            P,
            o.color_mode,
            'straighten' in T,
            o.dpi,
            o.quality,
            prog,
            None,
            capacity['workers'],
            o.max_temp,
            o.title or '',
        )
        say('Written: ' + f)
    rep = dict(mode='image', capacity=capacity, tools=T, color_mode=o.color_mode,
               pages=len(P) - len(E), failed=E, output=o.output)
    if o.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(f'{rep["pages"]} pages cleaned, no text read.')
        for p, e in E.items():
            print(f'Page {p} failed: {e}')
    return 1 if E else 0
