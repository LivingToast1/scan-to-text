"""Compares OCR with independent texts and changes a word only on their agreement. Unresolved cases are logged."""

import re, unicodedata
from .vocab import words
from difflib import SequenceMatcher
from collections import Counter, defaultdict

from threading import Lock

TOL = 0.08


def _once(build):
    """Publish a complete vocabulary once, including simultaneous Android readers."""
    lock = Lock()
    value = None

    def get():
        nonlocal value
        if value is None:
            with lock:
                if value is None:
                    value = build()
        return value
    return get


@_once
def english():
    vocabulary = set(words('english'))
    vocabulary.update(
        'saith hath doth thou thee thy thine ye unto whoso wherefore shew shewed shewn sheweth hast didst dost wilt shalt wert art cometh goeth giveth maketh taketh knoweth sall zit quhilk quhen viz ibid ver vol hom ps cor rom gal eph tim tit heb pet matt chap lib cap'.split()
    )
    return vocabulary


@_once
def foreign():
    vocabulary = set()
    for lang, limit in (('lat', 90000), ('deu', 89000), ('fra', 60000), ('ita', 60000), ('grc', 125000)):
        vocabulary.update(w for w in words(lang)[:limit] if len(w) > 2)
    vocabulary.difference_update({'hie', 'ilia', 'aud', 'ete', 'tbe', 'tlie', 'bim', 'tho', 'ihe'})
    return vocabulary


def __getattr__(name):
    # Keep the original set interface for callers importing the vocabulary directly.
    if name == 'D':
        return english()
    if name == 'FW':
        return foreign()
    raise AttributeError(name)


def fold(w):
    w = w.lower().replace('æ', 'ae').replace('œ', 'oe').replace('ß', 'ss').replace('ſ', 's').replace('’', "'")
    return ''.join(c for c in unicodedata.normalize('NFD', w) if not unicodedata.combining(c))


ROM = re.compile(r'(?=.)(c{0,3}|cd|dc{0,3})(xc|xl|l?x{0,4})(ix|iv|v?i{0,4})', re.I)


def isrom(w):
    return bool(ROM.fullmatch(w)) and (w.isupper() or w.islower())


SUF = ('eth', 'est', 'edst', 'ness', 'ed', 's', 'ing', 'ly')


def inlex(w, vol=()):
    l = w.lower().replace('’', "'")
    if l in english() or l in vol or l in foreign() or isrom(w):
        return True
    f = fold(w)
    if f != l and (f in foreign() or f in english()):
        return True
    l = l.replace('æ', 'ae').replace('œ', 'oe')
    if l.endswith("'s") and l[:-2] in english():
        return True
    if '-' in l:
        return all(inlex(p, vol) for p in l.split('-') if p)
    if l.endswith("'s") and l[:-2] in vol:
        return True
    for s in ('ness', 'ly', 'ful', 'less', 'able', 'er', 'ers', 's', 'es', 'ed', 'ing', 'al'):
        r = l[: -len(s)]
        if (
            len(r) > 3
            and l.endswith(s)
            and (
                r in english()
                or (r + 'e' in english() and s in ('er', 'ers', 'ed', 'ing', 'able'))
                or (r.endswith('i') and r[:-1] + 'y' in english())
            )
        ):
            return True
    for q in ('un', 'in', 're', 'pre', 'over', 'fore', 'mis'):
        if l.startswith(q) and len(l) - len(q) > 4 and l[len(q) :] in english():
            return True
    if l.endswith(('ieth', 'iest')) and l[:-4] + 'y' in english():
        return True
    for s in ('eth', 'est', 'edst'):
        if l.endswith(s) and (
            l[: -len(s)] in english()
            or l[: -len(s)] + 'e' in english()
            or (len(l) > len(s) + 3 and l[-len(s) - 1] == l[-len(s) - 2] and l[: -len(s) - 1] in english())
        ):
            return True
    return False


TOK = re.compile(r"[^\W_]+(?:[’'\-][^\W_]+)*")


def core(s):
    m = TOK.search(s)
    return (s[: m.start()], m.group(), s[m.end() :]) if m else (s, '', '')


def wtok(t):
    t = re.sub(r'(\w)-\s*\n\s*(\w)', r'\1\2', t)
    return TOK.findall(t)


FIX = [
    (re.compile(r'^\*\*|^‘‘|^\'\'|^“\*|^\*‘|^‘\*'), '“'),
    (re.compile(r"’’$|''$|\*\*$"), '”'),
    (re.compile(r'^0f$'), 'Of'),
    (re.compile(r'^[$]\.?$'), '§.'),
    (re.compile(r'^\(\$'), '(§'),
]
SAINT = re.compile(
    r'^(Aug|Jerome?|Ambr|Chrys|Cyr|Cyp|Ath|Bas|Greg|Hil|Luke|Matt|Mark|John|Paul|Peter|James|Stephen|Clem|Iren|Ign|Leo|Bern|Thom|Epiph|Iræ|August)'
)
RULES = []  # (compiled pattern, replacement) pairs from job.json, applied to whole words


class _Bad(set):
    # words the comparison copies misread again and again
    def __contains__(self, c):
        return set.__contains__(self, c) or bool(
            (m := re.match(r'([a-zæœ]{4,}i)(se|z|ze)$', c)) and m[1] in _IAE or re.match(r'ex [ivxlc]+$', c)
        )


_IAE = {
    'ecclesi',
    'sententi',
    'justiti',
    'obedienti',
    'conscienti',
    'gratiti',
    'grati',
    'histori',
    'potenti',
    'scienti',
    'poenitenti',
    'penitenti',
    'sapienti',
    'provinci',
    'eucharisti',
    'presenti',
    'praesenti',
}
BAD = _Bad(
    {
        'eel',
        'ilia',
        'hie',
        'donee',
        'dementia',
        'ant',
        'nee',
        'sen',
        'unb',
        'voter',
        'diet',
        'qum',
        'iiber',
        'tbe',
        'tho',
        'cone',
        'wunde',
        'ilium',
        'mai',
    }
)
FN = set('of the and in to for on at if but by with from that was is he his it an i after under'.split())
ENGLISH_CUES = (FN - {'in', 'is', 'an', 'i', 'his', 'he'}) | {'without', 'except', 'their', 'were', 'which'}
LOOK = {
    ('e', 'c'),
    ('c', 'e'),
    ('a', 's'),
    ('o', 'c'),
    ('o', 'e'),
    ('l', 'i'),
    ('i', 'l'),
    ('f', 's'),
    ('u', 'n'),
    ('n', 'u'),
    ('b', 'h'),
    ('h', 'b'),
}
ABC = 'abcdefghijklmnopqrstuvwxyz'


def edits(w):
    w = w.lower()
    S = [(w[:i], w[i:]) for i in range(len(w) + 1)]
    return (
        {a + b[1:] for a, b in S if b}
        | {a + c + b[1:] for a, b in S if b for c in ABC}
        | {a + c + b for a, b in S for c in ABC}
    )


def base(ch):
    return unicodedata.normalize('NFD', ch)[0]


def accents(w, c):
    """keep accents the OCR saw when the other copy's text has lost them"""
    if c.lower() in english() or ' ' in c:
        return c
    a, b, o = ''.join(map(base, w)), ''.join(map(base, c)), list(c)
    for i, j, n in SequenceMatcher(None, a.lower(), b.lower(), False).get_matching_blocks():
        for k in range(n):
            if w[i + k] != a[i + k] and c[j + k] == b[j + k]:
                m = unicodedata.normalize('NFC', c[j + k] + unicodedata.normalize('NFD', w[i + k])[1:])
                if len(m) == 1:
                    o[j + k] = m
    return ''.join(o)


def tail(w):
    """could be the end of a longer word whose beginning was lost at a line break"""
    return any(x.endswith(w) and len(x) - len(w) < 8 for x in english() if len(x) > len(w) + 1)


def misfit(w, c, p, n, conf=0):
    """a replacement that modernises an old word, puts English into Latin, or drops half of two joined words"""
    a, b = w.lower(), c.lower()
    if len(c) == 1 < len(w) or conf >= 80 and w.isupper() and len(w) < 4 and w.isalpha() and not isrom(w):
        return True
    if ('æ' in a or 'œ' in a) and len(fold(w)) == len(c) and 'ae' not in b and 'oe' not in b:
        return True
    if a.replace('v', 'u') == b.replace('v', 'u') or a.endswith('ae') and not b.endswith(('ae', 'æ')):
        return True
    if a.endswith('e') and b == a[:-1] + 'a' and a[:-1] + 'ae' in foreign():
        return True
    if a.endswith('eth') and b.endswith('ed') or 'aunt' in fold(a) and 'aunt' not in b:
        return True
    if (
        c.islower()
        and ' ' not in c
        and (b in english() or b.endswith('s') and b[:-1] in english())
        and b not in foreign()
        and any(x in foreign() and x not in english() and len(x) > 2 for x in (p, n))
    ):
        return True
    return len(c) > 1 and (
        a.startswith(b)
        and len(a) - len(b) > 1
        and a[len(b) :] in english()
        or a.endswith(b)
        and len(a) - len(b) > 1
        and a[: -len(b)] in english()
    )


def correct(pages, wits, span=(0, 1)):
    """pages: OCR structure, edited in place. wits: list of independent texts. returns stats, log"""
    st = Counter()
    log = []
    # scan-edge noise: isolated low-confidence lines with no real words
    for pg in pages:
        for bi, (tag, L) in enumerate(pg):
            keep = []
            for k, l in L:
                T = [(core(w[0])[1], w[1]) for w in l]
                W = [t for t, _ in T if len(t) > 2]
                cf = sum(c for _, c in T) / max(1, len(T))
                rep = sum(
                    len(t) > 2 and len(set(t.lower())) < 3 for t, _ in T
                )  # a printed rule or ornament read as letters
                if l and (
                    rep >= 0.3 * len(T)
                    and cf < 80
                    or cf < 45
                    and not any(ch.isdigit() for t, _ in T for ch in t)
                    and sum(inlex(t) for t in W) <= len(W) * 0.34
                ):
                    st['noise'] += len(l)
                    l = []
                else:
                    n0 = len(l)
                    l = [w for w in l if w[0] not in ('|', '||', '¦')]
                    st['noise'] += n0 - len(l)
                if l:
                    keep.append((k, l))
            L[:] = keep
        pg[:] = [b for b in pg if b[1]]
    # flat list of tokens with line-end hyphens joined
    F = []
    for pi, pg in enumerate(pages):
        for bi, (tag, L) in enumerate(pg):
            for li, (k, l) in enumerate(L):
                for wi, w in enumerate(l):
                    s = w[0].replace('ſ', 's')
                    for r, x in FIX:
                        s = r.sub(x, s)
                    s = re.sub(r'^(\W*[IVXLC]*I)L(\W*)$', r'\1I\2', s)
                    t = re.sub(r'\W', '', s)
                    if len(t) >= 5 and len(set(t.lower())) <= 3 and w[1] < 70 and not isrom(t):
                        s = ''
                        st['noise'] += 1
                    if s != w[0]:
                        st['punct'] += 1
                        w[0] = s
                    F.append([w, pi, wi == len(l) - 1 and s.endswith('-') and len(s) > 2, wi == 0])
    # units: (text, [word refs])
    U = []
    i = 0
    while i < len(F):
        w, pi, h, st0 = F[i]
        a, c, b = core(w[0])
        if h and i + 1 < len(F) and F[i + 1][1] == pi:
            a2, c2, b2 = core(F[i + 1][0][0])
            if c2 and not a2 and c2[0].islower():
                U.append([c + c2, [w, F[i + 1][0]], pi, min(w[1], F[i + 1][0][1]), False])
                i += 2
                continue
        if c:
            U.append([c, [w], pi, w[1], st0])
        i += 1
    vc = Counter(u[0].lower() for u in U if u[3] > 85)
    wc = Counter()
    WT = [wtok(t) for t in wits]
    for t in WT:
        wc.update(set(x.lower() for x in t))
    wn = [Counter(x.lower() for x in t) for t in WT]
    # volume vocabulary: seen repeatedly by this reading AND by the independent one
    vol = {
        w
        for w, n in vc.items()
        if (len(w) > 3 and any(w in c for c in wn))
        or n >= 2
        and (any(c.get(w, 0) >= 2 for c in wn) or (not wn and n >= 5))
    }
    idx = []
    for t in WT:
        d = defaultdict(list)
        for i in range(1, len(t) - 1):
            d[(t[i - 1].lower(), t[i + 1].lower())].append(i)
        idx.append((t, d))
    N = len(U)

    def near(w):
        """common words one letter away from a misread word"""
        return sorted(
            (
                (sum(c.get(x, 0) for c in wn), x)
                for x in edits(w)
                if (x in english() or x in foreign()) and sum(c.get(x, 0) for c in wn) >= 5
            ),
            reverse=True,
        )

    def unrelated(w, c, both):
        """the other copy's word is probably a different word, not a better reading of this one"""
        if len(w) < 5 or ' ' in c or any(ch.isdigit() for ch in w + c):
            return False
        sm = SequenceMatcher(None, w.lower(), c.lower()).ratio()
        if sm >= 0.8:
            return False
        return any(x != c.lower() for _, x in near(w)) or (sm < 0.75 and not both)

    big = Counter()
    for t in WT:
        big.update(zip((x.lower() for x in t), (x.lower() for x in t[1:])))
    for i in range(1, N - 1):
        u = U[i]
        w = u[0]
        r = next((x for x in RULES if x[0].fullmatch(w)), None) if len(u[1]) == 1 else None
        if r and r[0].sub(r[1], w) != w:
            nw = r[0].sub(r[1], w)
            u[1][0][0] = u[1][0][0].replace(w, nw)
            log.append((u[2] + 1, w, nw, 'rule', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
            st['fixed'] += 1
            u[0] = nw
            continue
        if w == '8' and u[1][0][0].endswith('8.') and SAINT.match(U[i + 1][0]):
            u[1][0][0] = u[1][0][0].replace('8', 'S')
            log.append((u[2] + 1, '8.', 'S.', 'rule', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
            st['fixed'] += 1
            continue
        dig = any(ch.isdigit() for ch in w)
        st['tokens'] += 1
        nonlex = not dig and (len(w) > 2) and not inlex(w, vol)
        if nonlex:
            st['nonlex_before'] += 1
        if (
            nonlex
            and len(u[1]) == 1
            and w[-1] == 'e'
            and w.islower()
            and w[:-1] + 'ae' in foreign()
            # A Latin inflection is not evidence against an English word like
            # "sepulture" read clearly in an English sentence.
            and not (
                u[3] >= 85
                and (U[i - 1][0].lower() in ENGLISH_CUES or U[i + 1][0].lower() in ENGLISH_CUES)
                and w in words('english2')
            )
            and not any(x in english() for _, x in near(w))
            and not (u[4] and tail(w))
        ):
            c = w[:-1] + 'æ'
            u[1][0][0] = u[1][0][0].replace(w, c)
            log.append((u[2] + 1, w, c, 'letter', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
            u[0] = c
            st['fixed'] += 1
            continue
        lo = u[3] < 60
        if u[1][-1][0].endswith('-') and nonlex:
            continue
        p, n = U[i - 1][0].lower(), U[i + 1][0].lower()
        votes = Counter()
        strong = Counter()
        tight = Counter()
        same = False
        who = defaultdict(set)
        p2 = U[i - 2][0].lower() if i > 1 else ''
        n2 = U[i + 2][0].lower() if i + 2 < N else ''
        for ti, (t, d) in enumerate(idx):
            for j in d.get((p, n), ()):
                if abs(j / len(t) - (span[0] + (span[1] - span[0]) * i / N)) < TOL:
                    c = t[j]
                    if c == w:
                        same = True
                        break
                    if w.lower() in foreign() and w.lower().replace('s', 'f') == c.lower().replace('s', 'f'):
                        same = True
                        break  # long s read as f in the other copy
                    if (
                        abs(len(c) - len(w)) > 3
                        or SequenceMatcher(None, w.lower(), c.lower()).ratio() < 0.6
                        and not (w.isdigit() and c.isdigit())
                    ):
                        continue
                    votes[c] += 1
                    if t[j - 2].lower() == p2 or (j + 2 < len(t) and t[j + 2].lower() == n2):
                        strong[c] += 1
                        who[c].add(ti)
                    if t[j - 2].lower() == p2 and j + 2 < len(t) and t[j + 2].lower() == n2:
                        tight[c] += 1
        if same:
            st['confirmed'] += 1
            continue
        done = False
        mj = [c for c in who if len(who[c]) >= 2]
        if len(mj) == 1:
            c = mj[0]
            cd = any(ch.isdigit() for ch in c)
            sm = SequenceMatcher(None, w.lower(), c.lower()).ratio()
            lex = inlex(w, vol)
            if cd or dig:
                good = (
                    dig
                    and cd
                    and c.isdigit()
                    and strong[c] >= 2
                    and p.isalpha()
                    and len(p) > 1
                    and abs(len(c) - len(w)) < 2
                    and sm >= 0.5
                    and (len(w) > 1 or u[3] < 85)
                )
            else:
                good = (
                    inlex(c, vol)
                    and fold(c) != fold(w)
                    and sm >= 0.6
                    and abs(len(c) - len(w)) < 3
                    and (not lex or u[3] < 75)
                    and not (c.lower() in ('ilia', 'hie', 'donee', 'dementia', 'ant'))
                )
            good = (
                good
                and not unrelated(w, c, True)
                and not misfit(w, c, p, n, u[3])
                and len(u[1]) == 1
                and c.lower() != w.lower()
                and (len(w) > 1 or len(c) > 1)
            )
        if len(mj) == 1 and good:
            c = accents(w, mj[0])
            u[1][0][0] = u[1][0][0].replace(w, c)
            log.append((u[2] + 1, w, c, 'majority', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
            u[0] = c
            st['fixed'] += 1
            continue

        def ok(c):
            if re.fullmatch(r'[IVXLC]*IL', c) or unrelated(w, c, tight[c]) or misfit(w, c, p, n, u[3]):
                return False
            sm = SequenceMatcher(None, w.lower(), c.lower().replace(' ', '')).ratio()
            return ' ' in c or strong[c] or sm >= 0.8

        votes = Counter({c: n for c, n in votes.items() if ok(c) and not (w[:-2] == c and w[-2:] in ("'s", '’s'))})
        if nonlex or lo:
            if not votes:  # one-sided context, only for words that are not words
                if nonlex:
                    for t, d in idx:
                        T = t
                        # split words: p a b n
                        for cut in range(2, len(w) - 1):
                            a, b = w[:cut], w[cut:]
                            if w[0].isupper() and not (a.lower() in FN or b in FN and b != 'i'):
                                continue  # a possible name (Oldcastle)
                            if (
                                a.lower() in english()
                                and b.lower() in english()
                                and d.get((p, b.lower()))
                                and any(
                                    T[j] == a and abs(j / len(T) - (span[0] + (span[1] - span[0]) * i / N)) < TOL
                                    for j in d[(p, b.lower())]
                                )
                            ):
                                votes[a + ' ' + b] += 1
                    if (
                        not votes
                        and w[0] == 'I'
                        and w[1:]
                        in (
                            'have',
                            'will',
                            'am',
                            'was',
                            'had',
                            'say',
                            'do',
                            'shall',
                            'would',
                            'should',
                            'could',
                            'can',
                            'know',
                            'think',
                            'believe',
                            'may',
                            'must',
                        )
                    ):
                        votes['I ' + w[1:]] += 1
                    if not votes and len(w) > 3 and not w[0].isupper():
                        cand = [
                            (big[(w[:q].lower(), w[q:].lower())], w[:q] + ' ' + w[q:])
                            for q in range(1, len(w))
                            if big[(w[:q].lower(), w[q:].lower())] >= 2
                        ]
                        cand = [
                            z
                            for z in cand
                            if all(x.lower() in english() and (len(x) > 1 or x.lower() in 'aio') for x in z[1].split())
                        ]
                        if cand:
                            votes[max(cand)[1]] += 1
            for c, _ in votes.most_common(3):
                cd = any(ch.isdigit() for ch in c)
                if c.lower() == w.lower() and not nonlex:
                    continue
                if dig != cd and not (nonlex or dig):
                    continue
                sim = SequenceMatcher(None, w.lower(), c.lower().replace(' ', '')).ratio()
                if cd or dig:
                    if lo and dig and cd and len(votes) == 1 and sim >= 0.5 and u[3] < 45:
                        pass
                    else:
                        continue
                elif (
                    not all(inlex(x, vol) for x in c.split())
                    or sim < 0.6
                    or len(c) < 2
                    or fold(c) == fold(w)
                    or (
                        not nonlex
                        and (
                            u[3] >= 60
                            or isrom(w)
                            or isrom(c)
                            or c.lower() in BAD
                            or not strong[c]
                            or sum(x[c.lower()] for x in wn) < 4 * (1 + sum(x[w.lower()] for x in wn))
                        )
                    )
                    or c.lower() in BAD
                    or (sim < 0.85 and not strong[c] and ' ' not in c)
                    or (c[1:] != c[1:].lower() and not c.isupper())
                ):
                    continue
                c = accents(w, c)
                if len(u[1]) == 1:
                    u[1][0][0] = u[1][0][0].replace(w, c)
                else:
                    a, h1, b = core(u[1][0][0])
                    a2, h2, b2 = core(u[1][1][0])
                    u[1][0][0] = a + c
                    u[1][1][0] = b2
                log.append((u[2] + 1, w, c, 'witness', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
                u[0] = c
                st['fixed'] += 1
                done = True
                break
        if done:
            continue
        if nonlex and not votes and len(w) > 5 and len(u[1]) == 1 and w.islower() and not (u[4] and tail(w)):
            z = near(w)
            # one-letter misreading with a single plausible word: only the usual look-alike letters
            z = [x for x in z if len(x[1]) == len(w) and [p for p in zip(w, x[1]) if p[0] != p[1]][0] in LOOK]
            if len(z) == 1:
                c = z[0][1]
                u[1][0][0] = u[1][0][0].replace(w, c)
                log.append((u[2] + 1, w, c, 'letter', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
                u[0] = c
                st['fixed'] += 1
                continue
        if dig and strong and all(any(ch.isdigit() for ch in c) for c in strong):
            st['number_diff'] += 1
            log.append((u[2] + 1, w, list(strong)[0], 'NUMBER?', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
        elif nonlex:
            st['nonlex_after'] += 1
            log.append((u[2] + 1, w, '|'.join(votes), 'UNKNOWN', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
        elif (
            votes
            and strong
            and not isrom(w)
            and strong.most_common(1)[0][0].lower() not in BAD
            and fold(strong.most_common(1)[0][0]) != fold(w)
            and u[3] < (85 if w.lower() in english() else 94)
            and (w.lower() in english() or len(strong.most_common(1)[0][0]) == len(w))
            and len(u[1]) == 1
            and len(w) > 1
            and strong
            and inlex(strong.most_common(1)[0][0])
            and sum(x[strong.most_common(1)[0][0].lower()] for x in wn) > 20 * (1 + sum(x[w.lower()] for x in wn))
        ):
            c = strong.most_common(1)[0][0]
            u[1][0][0] = u[1][0][0].replace(w, c)
            log.append((u[2] + 1, w, c, 'witness', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
            u[0] = c
            st['fixed'] += 1
        elif votes:
            c = votes.most_common(1)[0][0]
            if c.lower() != w.lower().replace('’', "'") and inlex(c, vol) and strong[c] and len(w) > 1:
                st['word_diff'] += 1
                log.append((u[2] + 1, w, c, 'WORD?', u[3], U[i - 1][0] + ' _ ' + U[i + 1][0]))
    return st, log, vol
