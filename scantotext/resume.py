"""Private page checkpoints. No source filenames, passwords or model prompts."""
import hashlib, json, os, tempfile
from pathlib import Path
from . import __version__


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
    root = Path(os.environ.get('SCANTOTEXT_RESUME') or '~/.local/state/scan-to-text/resume').expanduser()
    d = root / identity(src, settings)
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
