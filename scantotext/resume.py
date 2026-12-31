"""Private page checkpoints. No source filenames, passwords or model prompts."""
import hashlib, json, os, tempfile
from pathlib import Path
from functools import lru_cache
from . import __version__
from .source import ScanError


def root():
    return _root(os.getenv('SCANTOTEXT_RESUME'), os.getenv('XDG_STATE_HOME'),
                 os.getenv('XDG_CACHE_HOME'), os.path.expanduser('~'))


@lru_cache(maxsize=8)
def _root(explicit, state, cache, home):
    if explicit:
        candidates = [Path(explicit).expanduser()]
    else:
        bases = [state, os.path.join(home, '.local/state'), cache, os.path.join(home, '.cache')]
        candidates = [Path(base) / 'scan-to-text/resume' for base in bases if base and os.path.isabs(base)]
        candidates.append(None)
    for d in candidates:
        try:
            if d is None:
                d = Path(tempfile.gettempdir()) / f'scan-to-text-resume-{os.getuid()}'
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
            if d.is_symlink() or d.stat().st_uid != os.getuid() or (not explicit and d.stat().st_mode & 0o077):
                continue
            with tempfile.NamedTemporaryFile(dir=d):
                pass
            return d
        except OSError:
            continue
    raise ScanError('Cannot save recovery pages. Choose a writable, private SCANTOTEXT_RESUME folder.')


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def identity(src, settings):
    hashes = {p: digest(p) for p in dict.fromkeys(src.paths)}
    order = [(hashes[p], i) for p, i in src.pages] if src.kind == 'images' else [hashes[src.paths[0]]]
    values = [__version__, settings, order]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def folder(src, settings):
    d = root() / identity(src, settings)
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def store(d, page, value):
    body = json.dumps(value, ensure_ascii=False).encode()
    with tempfile.NamedTemporaryFile(dir=d, delete=False) as f:
        f.write(hashlib.sha256(body).hexdigest().encode() + b'\n' + body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, d / str(page))
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load(d, page):
    try:
        tag, body = (d / str(page)).read_bytes().split(b'\n', 1)
        if tag.decode() == hashlib.sha256(body).hexdigest():
            return json.loads(body)
    except (OSError, ValueError):
        pass
