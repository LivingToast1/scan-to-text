"""Automatic choice of tools from a few sample pages."""

import collections, re, statistics as st, unicodedata
from functools import lru_cache
from .pipeline import Pool, Options, workers, size, languages
from . import pipeline
from .tools import DEFAULT, LANGS, LNAME, TOOLS

TOOL_IDS = [t.id for t in TOOLS]

FW = {
    'eng': 'the and of that which with for this not have was from are',
    'lat': 'et in non est ad cum quod qui ut sed esse autem enim quam sunt',
    'deu': 'der die und das nicht ist von den mit sich auch dem',
    'fra': 'le la les et des est que qui dans une pour pas du nous vous aux avec sont cette sur',
    'ita': 'il di che la non per una della con sono del gli nella dello delle dalla degli nei ogni anche come',
    'spa': 'el la de que los las y en por una con del para este esta sus como también hay desde',
    'nld': 'het een van voor met zijn ook op uit niet maar door naar bij deze heeft werd zich wordt om dat dit als aan wij hij hun',
    'por': 'não nao são estão estáo uma um os as na no nas nos pelo pela pelas pelos dos das ao aos da do '
           'com se mais também muito para que elas eles sua seus suas é há foi onde como mas',
}
FW = {l: set(w.split()) for l, w in FW.items()}
ALL = 'eng+lat+deu+fra+ita+spa+grc+heb'
SCRIPTS = {
    'rus': ('Cyrillic', re.compile('[Ѐ-ӿ]{2,}')),
    'hye': ('Armenian', re.compile('[Ա-Ֆՠ-ֈ]{2,}')),
    'ara': ('Arabic', re.compile('[ء-يٮ-ۓە-ۿ]{2,}')),
    'syr': ('Syriac', re.compile('[ܐ-ܯݍ-ݏ]{2,}')),
}
HEBREW = re.compile(r'[א-ת]{2,}')
GREEK = re.compile('[α-ω]{2,}')
MODERN = set('που στην στις στον στο για ειναι εχει θα να δεν μια ενα απο μπορει τους'.split())
ANCIENT = set('γαρ ουν δε τε ουκ ην αυτω εστιν εστι εις'.split())
# Several distinct markers are needed: spelling alone cannot date a book.
HISTORICAL = {
    'ita_old': set('havere haveva havevano havendo havuto havrà huomo huomini hoggi hora anco imperocchè'.split()),
    'spa_old': set('dixo dixeron fizo fazer fecho agora mesmo dichosso assí assi ansí deste aqueste qual estava'.split()),
    'enm': set('whan thilke hir hem swich hadde ihesus shal wol wole seyde seith whiche wolde '
               'sholde shulden ben nat han yow youre knyght certeyn bifore'.split()),
    'frm': set('cil cilz cist icelui icellui icelle iceluy celuy ceulx dudit cestuy avoit estoit estoient '
               'estre avoient estois faict faictes roy nostre vostre moy luy feust moult mesme'.split()),
}
DISTINCT = {l: s - set().union(*(v for k, v in FW.items() if k != l)) for l, s in FW.items()}
DISTINCT['por'] -= set('as no do se com na mas'.split())


def script_evidence(words, candidates, baseline):
    """Require a coherent, confident majority, not a few lookalike letters."""
    forms = collections.defaultdict(list)
    for text, confidence, *_ in words:
        if confidence < 65:
            continue
        letters = ''.join(c for c in unicodedata.normalize('NFKD', text) if c.isalpha())
        for code in candidates:
            if SCRIPTS[code][1].fullmatch(letters):
                forms[code].append((letters, confidence))
                break
    for code, matches in forms.items():
        if len(matches) >= max(3, 0.55 * len(words)) and len({w for w, _ in matches}) >= 2:
            score = st.mean(c for _, c in matches)
            if score >= max(75, baseline + 5):
                return code, len(matches), score
    return None


def greek_words(words):
    """Use Greek letters and decomposed marks, including breathing signs and iota subscripts."""
    count = poly = 0
    forms = set()
    for text in words:
        if not re.search('[Ͱ-Ͽἀ-῿]', text):
            continue
        decomposed = unicodedata.normalize('NFD', text)
        letters = ''.join(c for c in decomposed if c.isalpha())
        if not GREEK.fullmatch(letters):
            continue
        count += 1
        forms.add(letters)
        poly += bool(re.search('[\u0300\u0313\u0314\u0342\u0345]', decomposed))
    return count, poly, len(forms & MODERN), len(forms & ANCIENT)


@lru_cache(maxsize=1)
def latin_terms():
    """Common Latin forms that are uncommon in the other Latin-script vocabularies."""
    from .engine.correct import D
    from .engine.vocab import words

    terms = set(words('lat')[:60000]) - D
    for language in ('fra', 'ita', 'deu'):
        terms.difference_update(words(language)[:15000])
    return terms


def latin_passage(tokens, blocks):
    """Require several distinct Latin forms near one another, not isolated names or dates."""
    terms = latin_terms()
    for _, lines in blocks:
        for _, line in lines:
            if len(line) == 2 and line[0][0].lower() in ('ad', 'apud', 'cum', 'ex'):
                if line[1][0].strip('.,;:').lower() in terms:
                    return True
    recent = collections.deque(maxlen=7)
    for token in tokens:
        recent.append(token if len(token) >= 4 and token in terms else '')
        if recent[-1] and len(set(recent) - {''}) >= 3:
            return True
    return False


def german_lines(lines):
    """Compare the same script-bearing lines without counting English on the same page."""
    result = []
    for _, line in lines:
        tokens = [w[0].strip('.,;:()[]').lower().replace('ſ', 's') for w in line]
        if len(set(tokens) & FW['deu']) >= 3:
            result.extend(tokens)
    return result


def better_fraktur(original, alternate, gain):
    from .engine.vocab import words

    if len(alternate) < 5 or gain < -2:
        return False
    if gain > 12:
        return True
    if not original or len(original) != len(alternate):
        return False
    lexicon = set(words('deu')[:30000])
    return sum(w in lexicon for w in alternate) > sum(w in lexicon for w in original)


def hebrew_words(words):
    """Return the script count and whether a shorter passage merits manual review."""
    forms = []
    hint = False
    for word in words:
        text, confidence = word[:2]
        if confidence < 45 or not re.search(r'[א-ת\ufb1d-\ufb4f]', text):
            continue
        # Vowel points and cantillation can separate every pair of letters.
        letters = ''.join(ch for ch in unicodedata.normalize('NFKD', text) if ch.isalpha())
        if HEBREW.fullmatch(letters):
            forms.append(letters)
            hint |= confidence >= 80 and len(letters) >= 3
    count = len(forms) if len(forms) >= 3 and len(set(forms)) >= 2 else 0
    return count, bool(hint and not count)


def hebrew_count(row):
    if 'hebrew' in row:
        return row['hebrew']
    # Older sample reports recorded only the Hebrew-only retry and its share.
    if row.get('hebn', 0) > 0.6 and row.get('heb', 0) > max(50, row['conf']):
        return round(row['words'] * row['hebn'])
    return 0


def sample(p):
    from .engine.ocrlib import page, tess, MARK
    from .engine.twocol import angle
    from .engine.cover import missed
    from .engine.letterfix import OLD
    from .engine import ruled
    from PIL import Image
    import numpy as np

    S = pipeline.S
    pipeline.cool(pipeline.O.maxtemp)
    installed = pipeline.O.langs
    candidates = ALL if 'grc' in installed else ALL.replace('grc', 'ell')
    lang = '+'.join(l for l in candidates.split('+') if l in installed) or installed[0]
    g = pipeline.upright(S.render(p, 400), ('clean',), lang.split('+')[0])
    r = dict(page=p, native=S.native(p), stored=S.words(p))
    if g.std() < 4:
        return dict(r, words=0)
    t = angle(g)
    m = (
        np.array(
            Image.fromarray(g).rotate(t, resample=Image.BICUBIC, expand=True, fillcolor=int(np.median(g[::5, ::5])))
        )
        if abs(t) >= 0.2
        else g
    )
    a = np.array(Image.fromarray(m).resize((m.shape[1] * 3 // 4, m.shape[0] * 3 // 4), Image.LANCZOS))
    pg = page(a, lang, 300, mark=False)
    W = [w for _, L in pg for _, l in L for w in l]
    hebrew, hint = hebrew_words(W)
    P = [w[0].strip('.,;:()[]"\'').lower() for w in W]
    greek, poly, modern, ancient = greek_words(P)
    german = german_lines(line for _, block in pg for line in block)
    vocabulary = set(P)
    counts = {l: sum(x in s for x in P) for l, s in FW.items()}
    # Shared words such as "as", "do" and "no" cannot distinguish Portuguese.
    for code in ('nld', 'por'):
        if len(vocabulary & DISTINCT[code]) < 2:
            counts[code] = 0
    if counts['eng'] or counts['ita']:
        shared = sum(
            a == 'in' or a == 'et' and b == 'al' or a == 'ad' and b.isdigit()
            for a, b in zip(P, P[1:] + [''])
        )
        counts['lat'] = max(0, counts['lat'] - shared)
    lines = lambda tag: sum(
        1
        for a_, L in pg
        if a_ == tag
        for _, l in L
        if np.mean([w[1] for w in l]) > 55 and re.search(r'\w{2}', ' '.join(w[0] for w in l))
    )
    H = [(w[5] - w[3]) / 300 * 72 for w in W if len(w[0]) > 3 and w[1] > 60]
    f = ruled.find(m)
    r.update(
        words=sum(len(x) > 1 for x in P),
        hebrew=hebrew,
        hebrew_hint=hint,
        angle=t,
        conf=float(np.mean([w[1] for w in W])) if W else 0,
        margin=lines('margin'),
        foot=lines('col'),
        height=st.median(H) if H else 0,
        small=float(np.percentile(H, 20)) if H else 0,
        ruled=f[0] if f else 0,
        mark=any(MARK.search(' '.join(w[0] for w in l)) and l[0][3] > 0.9 * a.shape[0] for _, L in pg for _, l in L),
        old=sum(bool(OLD.match(x)) for x in P),
        lang=counts,
        latin_passage=latin_passage(P, pg),
        distinct=[l for l, forms in DISTINCT.items() if len(vocabulary & forms) >= 3],
        historic=[l for l, forms in HISTORICAL.items() if len(vocabulary & forms) >= 3],
        greek=greek, poly=poly, modern=modern, ancient=ancient,
        hyph=sum(1 for _, L in pg for _, l in L if re.search(r'[a-zà-ÿ]-$', l[-1][0])),
        two=bool(two(m)),
        missed=missed(size(g, 4), scale(pg, t, g, a), 400),
    )
    # Only retry uncertain samples. OSD alone can label Armenian as Latin
    # and Syriac as Devanagari; compare the actual OCR instead.
    extra = [code for code in SCRIPTS if code in installed]
    unidentified = not (r['distinct'] or r['historic'] or r['latin_passage']) and (
        max(counts.values()) < max(3, len(W) * 0.08)
    )
    if extra and not hebrew and greek < 3 and not german and (lang in extra or r['conf'] < 70 or unidentified):
        evidence = script_evidence(W, extra, 0) if lang in extra else None
        if not evidence and lang != '+'.join(extra):
            pipeline.cool(pipeline.O.maxtemp)
            retry = [w for _, line in tess(a, '+'.join(extra), 3, 300) for w in line]
            evidence = script_evidence(retry, extra, r['conf'])
        if evidence:
            code, count, score = evidence
            r.update(script=code, script_words=count, conf=score, words=max(count, r['words']),
                     lang=dict.fromkeys(FW, 0), distinct=[], historic=[], latin_passage=False,
                     hebrew_hint=False, greek=0, poly=0, modern=0, ancient=0)
            return r
    if W and (r['conf'] < 65 or german) and 'frk' in installed and not hebrew and lang != 'frk':
        alternative = tess(a, 'frk', 3, 300)
        F = [w for _, l in alternative for w in l]
        r['frk'] = float(np.mean([w[1] for w in F])) if F else 0
        r['fraktur'] = better_fraktur(german, german_lines(alternative), r['frk'] - r['conf'])
    if not hebrew and r['conf'] < 60 and 'heb' in installed and lang != 'heb':
        F = [w for _, l in tess(a, 'heb', 3, 300) for w in l]
        r['heb'] = float(np.mean([w[1] for w in F])) if F else 0
        count, _ = hebrew_words(F)
        r['hebn'] = count / max(1, len(F))
        if r['hebn'] > 0.6 and r['heb'] > max(50, r['conf']):
            r['hebrew'] = count
            r['words'] = max(r['words'], count)
    return r


def scale(pg, t, g, a):
    from .engine.twocol import back

    q = [(x, [[k, [list(w) for w in l]] for k, l in L]) for x, L in pg]
    return back(q, t if abs(t) >= 0.2 else 0, g.shape[1] * 0.75, g.shape[0] * 0.75, a.shape[1], a.shape[0], 4 / 3)


def two(m):
    """does the page divide into two columns for most of its height?"""
    import numpy as np
    from .engine.ocrlib import ink
    from .engine.twocol import rule, split

    I = ink(m)
    H, W = I.shape
    I[:16] = 0
    I[-16:] = 0
    z = I.sum(0)
    xs = np.where(z > H * 0.012)[0]
    rs = np.where(I.sum(1) > 8)[0]
    if len(xs) < 100 or len(rs) < 400:
        return False
    X0, X1 = int(xs[0]), int(xs[-1]) + 1
    J = I[int(rs[0]) : int(rs[-1]) + 1]
    if rule(J, X0, X1, 4 / 3)[0] > 0.5:
        return True
    return split(J, X0, X1) > 0.55


def choose(
    src, pages=None, progress=lambda d, t, x: None, cancel=None, compare=False, n=8, model=False,
    *, worker_limit=0, maxtemp=Options.maxtemp,
):
    """model: a model is loaded; 'slow': it is loaded, but too slow here to be switched on unasked
    -> dict(tools,langs,reasons {tool:(on,why)},notes,samples)"""
    P = list(pages or range(1, src.n + 1))
    k = min(n, len(P))
    a = 0.06 if len(P) > 30 else 0
    Q = sorted({P[min(len(P) - 1, int(len(P) * (a + (1 - 2 * a) * (i + 0.5) / k)))] for i in range(k)})
    if cancel and cancel.is_set():
        raise pipeline.Cancelled()
    if not Q:
        return decide([], compare, model)
    # Discover languages once for the whole sample, not in every spawned worker.
    have = languages()
    installed = tuple(code for code, _ in LANGS if code in have)
    if not installed:
        raise pipeline.ScanError('No supported language data installed.')
    options = Options(langs=installed, maxtemp=maxtemp)
    from .capacity import plan, describe
    capacity = plan(worker_limit, len(P))
    pool = Pool(src, options, min(capacity['workers'], len(Q)))
    R = []
    pool.notify = lambda t: progress(len(R), len(Q), t)
    for r in pool.run(sample, Q, cancel):
        R.append(r)
        progress(len(R), len(Q), 'Looking at sample pages')
    R.sort(key=lambda r: r['page'])
    result = decide(R, compare, model, installed=installed)
    result['capacity'] = capacity
    result['workers'] = capacity['workers']
    result['notes'].append(describe(capacity))
    return result


def decide(R, compare=False, model=False, *, installed=None):
    fallback = installed[0] if installed else 'eng'
    T = [
        r for r in R
        if r['words'] > 40 or hebrew_count(r) >= 3 or r.get('greek', 0) >= 3
        or r.get('latin_passage') or r.get('fraktur') or r.get('historic') or r.get('distinct') or r.get('script')
    ]
    why = {}
    notes = []
    if any(r.get('hebrew_hint') for r in R) and not any(hebrew_count(r) for r in R):
        notes.append('Possible Hebrew text. Check the sample pages and select Hebrew if needed.')
    n = len(T)
    if not T:
        notes.append(
            'Little or no print was found on the sample pages. Check the languages and the first result carefully.'
        )
        return dict(
            tools=list(DEFAULT),
            langs=[fallback],
            reasons={
                k: (k in DEFAULT, 'Usual setting; the samples gave no evidence.')
                for k in TOOL_IDS
            },
            notes=notes,
            samples=R,
        )
    of = lambda k: f'{k} of {n} sample pages'
    c = lambda f: sum(bool(f(r)) for r in T)
    W = sum(r['words'] for r in T)

    def put(t, on, yes, no):
        why[t] = (bool(on), yes if on else no)

    k = c(lambda r: abs(r['angle']) >= 0.2)
    mx = max(abs(r['angle']) for r in T)
    put('straighten', k, f'{of(k)} slope, by up to {mx:.1f} degrees.', 'The sample pages are level.')
    nat = st.median([r['native'] for r in T])
    sm = st.median([r['small'] for r in T])
    put(
        'fine',
        (nat >= 350 or not nat) or sm < 6.5 and nat >= 250,
        (
            f'The scan has {nat} dots per inch.'
            if nat >= 350
            else 'The print is small.' if nat else 'The scan resolution is not recorded.'
        ),
        f'The scan has only {nat} dots per inch; more would add nothing.',
    )
    k = c(lambda r: r['mark'])
    put('watermark', k, f'A library notice stands on {of(k)}.', 'No library notice was found.')
    i = c(lambda r: r['ruled'])
    put(
        'index',
        i,
        f'{of(i)} have three or more columns divided by lines.',
        'No ruled index columns on the sample pages.',
    )
    two = c(lambda r: r['two'] and not r['ruled'])
    put(
        'columns',
        two >= max(1, 0.25 * n),
        f'{of(two)} are in two columns.',
        'The text runs in one column.' if not two else f'Only {of(two)} may be in columns.',
    )
    k = c(lambda r: r['margin'] >= 2 and not r['two'])
    put(
        'notes',
        k >= max(1, 0.2 * n) or any(r['margin'] >= 5 and not r['two'] for r in T),
        f'Notes stand beside the text on {of(k)}.',
        'No side notes were found.',
    )
    k = c(lambda r: r['foot'] >= 2 and not r['two'])
    put('footnotes', k, f'Footnotes are in columns on {of(k)}.', 'No footnotes in columns were found.')
    k = c(lambda r: r['missed'] >= 2)
    put(
        'repair',
        True,
        (
            f'A first reading passed over print on {of(k)}.'
            if k
            else 'Checking costs little; nothing was missed in the samples.'
        ),
        '',
    )
    L = collections.Counter()
    for r in T:
        L.update(r['lang'])
    tot = sum(L.values()) or 1
    frk = [r for r in T if r.get('fraktur')]
    heb = [count for r in T if (count := hebrew_count(r)) >= 3]
    heb_count = sum(heb)
    lead = collections.Counter(
        max(r['lang'], key=r['lang'].get) for r in T if sum(r['lang'].values()) >= 0.06 * r['words']
    )
    distinct = {l for r in T for l in r.get('distinct', [])}
    langs = [
        l for l, x in L.most_common()
        if (x >= 0.15 * tot and lead[l]) or (lead[l] >= max(1, 0.2 * n) and x >= 0.1 * tot)
        or l in distinct and x >= 0.05 * tot
    ]
    # Older saved sample reports supplied the overlap separately.
    latin = max(0, L['lat'] - sum(r.get('shared_in', 0) for r in T))
    latin_note = 'eng' in langs and latin >= 0.02 * W and not set(langs) & {'fra', 'ita', 'spa', 'nld', 'por'}
    if 'lat' not in langs and (latin_note or any(r.get('latin_passage') for r in T)):
        langs.append('lat')
    for base, special in [('eng', 'enm'), ('fra', 'frm'), ('deu', 'frk')]:
        support = frk if special == 'frk' else [r for r in T if special in r.get('historic', [])]
        if not support:
            continue
        if base in langs and not any(r not in support and base in r.get('distinct', []) for r in T):
            langs.remove(base)
        langs.append(special)
        if special == 'frk':
            notes.append('The Fraktur reader improved the German text on ' + of(len(frk)) + '.')
        else:
            notes.append('Historical spelling suggests ' + LNAME[special] + '. Check the language against the print.')
    for base, variant in [('ita', 'ita_old'), ('spa', 'spa_old')]:
        if base in langs and any(variant in r.get('historic', []) for r in T):
            notes.append('Several older spellings occur. Check the print before selecting ' + LNAME[variant] + '.')
    scripts = collections.Counter()
    for r in T:
        if r.get('script'):
            scripts[r['script']] += r['script_words']
    for code, count in scripts.most_common():
        langs.insert(0 if count > W / 2 else len(langs), code)
        notes.append(f'{SCRIPTS[code][0]} script detected. Check that {LNAME[code]} is the right language.')
    g = sum(r['greek'] for r in T)
    if g >= max(3, 0.002 * W):
        po = sum(r['poly'] for r in T)
        modern = sum(r.get('modern', 0) for r in T)
        ancient = sum(r.get('ancient', 0) for r in T)
        if po > 0.1 * g or ancient > modern or (not modern and g < 0.3 * W):
            langs.append('grc')
        else:
            langs.append('ell')
    if heb:
        langs.insert(0 if heb_count > W / 2 else len(langs), 'heb')
        notes.append(f'Hebrew script found on {of(len(heb))}. Check vowel points and mixed-language lines.')
    if not langs:
        langs = [fallback]
        notes.append('The language could not be recognised. Choose it by hand.')
    missing = [l for l in langs if installed is not None and l not in installed]
    if missing:
        langs = [l for l in langs if l not in missing]
        message = 'Language data not installed: ' + ', '.join(missing) + '. '
        if langs:
            message += 'Only ' + '+'.join(langs) + ' will be used. Check the affected passages.'
        else:
            message += f'No detected language is available. Check the fallback ({fallback}) before converting.'
        notes.append(message)
    old = sum(r['old'] for r in T)
    put(
        'oldspelling',
        'enm' in langs or 'eng' in langs and old >= max(3, 0.003 * W),
        'Protect Middle English spelling.' if 'enm' in langs else f'{old} words in old spelling on the sample pages.',
        'The spelling is modern.' if 'eng' in langs else 'The text is not in English.',
    )
    put(
        'letters',
        set(langs) & {'eng', 'lat'} and 'frk' not in langs,
        'The text is in English or Latin.',
        'Only works for English and Latin.',
    )
    put('clean', True, 'Recommended for every scan.', '')
    k = sum(r['hyph'] for r in T)
    put(
        'hyphens',
        True,
        f'{k} words are divided at line ends on the sample pages.' if k else 'Recommended for every scan.',
        '',
    )
    put('compare', compare, 'You supplied another text.', 'No other text was supplied.')
    from .engine.recheck import LISTS, NO_DICTIONARY
    latin_script = set(langs).intersection(LISTS)
    put(
        'doublecheck',
        bool(latin_script) and not NO_DICTIONARY.intersection(langs)
        and (len(latin_script) == len(langs) or g + heb_count + sum(scripts.values()) < 0.3 * W),
        'Check doubtful words against the available dictionaries.',
        'No suitable dictionary for the selected languages.' if langs else 'Choose an installed language first.',
    )
    put(
        'confirm',
        model and model != 'slow',
        'You loaded a local model.',
        (
            'Left off because it is slow on a phone. Switch it on when you need it, best with few lines.'
            if model == 'slow'
            else 'No local model is loaded.'
        ),
    )
    if sum(r['stored'] > 50 for r in T) >= 0.6 * n:
        notes.append('Convert checks existing text against the page and reads the scan where needed.')
    q = st.mean(r['conf'] for r in T)
    if q < 70 and not frk and not heb:
        notes.append('The samples were hard to read. Expect more errors than usual.')
    if nat and nat < 200:
        notes.append(f'The scan is coarse ({nat} dots per inch). A better scan would give a better text.')
    order = [t for t in TOOL_IDS if why[t][0]]
    result = dict(tools=order, langs=langs or [fallback], reasons=why, notes=notes, samples=R)
    if missing:
        result.update(language_warning=message, needs_language=not langs)
    return result
