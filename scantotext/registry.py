"""The local models this program knows: where each file comes from, its exact size and SHA-256, its licence and its prompt.

A file that carries a known name is used only when its size and hash match. A model that is not listed here is the
user's own: it is read with the general prompt and reported as untested."""

import hashlib, json, os, shutil, tempfile, time

GENERIC = 'Read the text in this image. Write exactly the words printed, keeping the old spelling. Write nothing else.'
HOME = '~/.local/share/scan-to-text/models'


def _f(part, name, size, sha):
    return dict(part=part, name=name, size=size, sha256=sha)


# tier: 'base' is the small tested model; 'optional' is offered beside it. 'default' marks the model used when
# several verified ones of a role are installed. Defaults change only after the trials in review14/model-trials pass.
MODELS = [
    dict(
        id='qwen3-1.7b',
        role='text',
        tier='base',
        default=True,
        label='Qwen3 1.7B',
        repo='Qwen/Qwen3-1.7B-GGUF',
        rev='90862c4b9d2787eaed51d12237eafdfe7c5f6077',
        licence='Apache-2.0',
        prompt=None,
        ram_gb=3,
        files=[
            _f('model', 'Qwen3-1.7B-Q8_0.gguf', 1834426016, '061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a')
        ],
    ),
    dict(
        id='qwen3.5-4b',
        role='text',
        tier='optional',
        default=False,
        label='Qwen3.5 4B',
        repo='unsloth/Qwen3.5-4B-GGUF',
        rev='e87f176479d0855a907a41277aca2f8ee7a09523',
        licence='Apache-2.0',
        prompt=None,
        ram_gb=5,
        files=[
            _f('model', 'Qwen3.5-4B-Q4_K_M.gguf', 2740937888, '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4')
        ],
    ),
    dict(
        id='glm-ocr',
        role='vision',
        tier='base',
        default=True,
        label='GLM-OCR',
        repo='ggml-org/GLM-OCR-GGUF',
        rev='65a42de1148dbed2297e922b5dbc7d9b70c36578',
        licence='MIT',
        prompt='Text Recognition:',
        ram_gb=3,
        files=[
            _f('model', 'GLM-OCR-Q8_0.gguf', 950433408, '45bc244a6446aff850521dc41f18bc8d7105ad5f0c2c8c28af04e7cc4f4d50b1'),
            _f('mmproj', 'mmproj-GLM-OCR-Q8_0.gguf', 484403648, '9c4b58e33e316ed142eb5dcb41abec3844d3e6e5dc361ffb782c3fa9d175141f'),
        ],
    ),
    dict(
        id='paddleocr-vl-1.8',
        role='vision',
        tier='optional',
        default=False,
        label='PaddleOCR-VL 1.8',
        repo='PaddlePaddle/PaddleOCR-VL-1.8-GGUF',
        rev='160d75aebaf1c56c6bd3b8b195e14d2a2b9b52a2',
        licence='Apache-2.0',
        prompt='OCR:',
        ram_gb=4,
        files=[
            _f('model', 'PaddleOCR-VL-1.8-GGUF.gguf', 935768736, '01583c92c074f87c87b6b79f40097848fdc79c752eb312dd77dfed4af61414ac'),
            _f('mmproj', 'PaddleOCR-VL-1.8-GGUF-mmproj.gguf', 881770560, '7562bdda11508e21e988791409a01b2e65a7e7dd97d8ecd5baec475ec76ab567'),
        ],
    ),
    dict(
        id='minicpm-ocr-1.0',
        role='vision',
        tier='optional',
        default=False,
        label='MiniCPM-OCR 1.0',
        repo='openbmb/MiniCPM-OCR-1.0-gguf',
        rev='0133ad8db635210441a55dcf421e25bfb9915142',
        licence='Apache-2.0',
        prompt=GENERIC,
        ram_gb=4,
        files=[
            _f('model', 'MiniCPM-OCR-1_0-Q8_0.gguf', 811598432, '791486a476bdacb48acb3f31aa3a18dbb5be87e723a4074bcd13a37d61c852e2'),
            _f('mmproj', 'mmproj-model-f16-4x.gguf', 901017536, 'ceed82261b3b1380c3165f8b37c10117a50093be1362cbfeeb692fa036444682'),
        ],
    ),
]


def url(entry, file):
    """a download address fixed to one revision, so the bytes cannot change under the hash"""
    return f'https://huggingface.co/{entry["repo"]}/resolve/{entry["rev"]}/{file["name"]}'


def known(name):
    """(entry, file) for a listed file name, else None. Case is ignored: some file systems do not keep it."""
    for e in MODELS:
        for f in e['files']:
            if f['name'].lower() == name.lower():
                return e, f
    return None


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


SETTLE_NS = 2 * 10**9
_now = time.time_ns
_SEEN = {}  # marks of this run; they hold even where no folder can be written


def _stores(path):
    """Where marks are kept: beside the model first, then the program's own state folder.
    On a phone or in a sandbox only one of the two may be writable."""
    out = [os.path.join(os.path.dirname(path), '.scan-to-text-verified.json')]
    try:
        from . import resume

        r = resume.root()
        if r:
            out.append(os.path.join(str(r), 'models-verified.json'))
    except Exception:
        pass
    return out


def _load(store):
    try:
        with open(store) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(store, key, mark):
    try:
        d = _load(store)
        d[key] = mark
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(store))
        with os.fdopen(fd, 'w') as f:
            json.dump(d, f)
        os.replace(tmp, store)
        return True
    except OSError:
        return False


def verified(path, file, *, remember=True):
    """True when path is (or links to) a regular file with exactly the listed size and SHA-256.
    A mark saves hashing an unchanged file again. It guards against damaged and half-copied files;
    it is not a defence against someone who can already write to this account."""
    try:
        real = os.path.realpath(path)
        if not os.path.isfile(real):
            return False
        st = os.stat(real)
        if st.st_size != file['size']:
            return False
        mark = [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, file['sha256']]
        if remember and (_SEEN.get(real) == mark or any(_load(x).get(real) == mark for x in _stores(real))):
            _SEEN[real] = mark
            return True
        if digest(real) != file['sha256']:
            return False
        st2 = os.stat(real)
        if [st2.st_size, st2.st_mtime_ns, st2.st_ctime_ns, st2.st_ino] != mark[:4]:
            return False  # changed while it was read
        # A file written moments ago can be rewritten again inside one tick of the clock, leaving the same
        # size and times. Such a file is not marked: it is hashed again next time, until it has settled.
        if remember and _now() - max(st.st_mtime_ns, st.st_ctime_ns) > SETTLE_NS:
            _SEEN[real] = mark
            any(_save(x, real, mark) for x in _stores(real))
        return True
    except OSError:
        return False


def plausible(path):
    """A quick look for the window: a listed file must have its exact size. Nothing is hashed here;
    the full check is made when the model is loaded."""
    k = known(os.path.basename(path))
    try:
        return not k or os.path.getsize(os.path.realpath(path)) == k[1]['size']
    except OSError:
        return False


def status(path):
    """'verified' (listed and matching), 'failed' (listed name, wrong bytes) or 'unlisted' (the user's own model)"""
    k = known(os.path.basename(path))
    if not k:
        return 'unlisted'
    return 'verified' if verified(path, k[1]) else 'failed'


def pair(model, mmproj):
    """a listed model must be used with its own picture part"""
    a, b = known(os.path.basename(model)), known(os.path.basename(mmproj))
    if not a and not b:
        return True
    return bool(a and b and a[0] is b[0] and a[1]['part'] == 'model' and b[1]['part'] == 'mmproj')


def prompt(model):
    """the prompt that belongs to a verified listed model; every other model gets the general one"""
    k = known(os.path.basename(model))
    if k and k[0]['role'] == 'vision' and k[0]['prompt'] and k[1]['part'] == 'model' and verified(model, k[1]):
        return k[0]['prompt']
    return GENERIC


def install(src, entry, file, home=None):
    """Copy one downloaded file into the model folder. It is checked in a private folder first and moved into place
    only when it matches, so an interrupted or wrong download never replaces a good file."""
    home = os.path.expanduser(home or HOME)
    os.makedirs(home, exist_ok=True)
    target = os.path.join(home, file['name'])
    if os.path.exists(target) and os.path.exists(src) and os.path.samefile(src, target):
        if not verified(target, file, remember=False):
            raise ValueError(file['name'] + ' did not pass verification.')
        return target
    if not os.path.isfile(src) or os.path.getsize(src) != file['size']:
        raise ValueError('Choose the complete ' + file['name'] + ' file.')
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        dest = os.path.join(tmp, file['name'])
        shutil.copyfile(src, dest)
        if not verified(dest, file, remember=False):
            raise ValueError(file['name'] + ' did not pass verification.')
        with open(dest, 'rb') as f:
            os.fsync(f.fileno())
        if os.path.islink(target):
            os.unlink(target)  # replace the link itself, never the file it points at
        os.replace(dest, target)
    return target


def installed(role, home=None):
    """entries of a role whose every file is present and verified in the model folder"""
    home = os.path.expanduser(home or HOME)
    return [
        e
        for e in MODELS
        if e['role'] == role and all(verified(os.path.join(home, f['name']), f) for f in e['files'])
    ]


def choose(role, home=None, want=None):
    """The model to use: the one asked for if it is verified, else the default, else the base, else None.
    None means: run without a model and say so."""
    have = installed(role, home)
    for test in (lambda e: e['id'] == want, lambda e: e['default'], lambda e: e['tier'] == 'base'):
        for e in have:
            if test(e):
                return e
    return None
