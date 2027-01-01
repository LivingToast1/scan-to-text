"""Choosing and downloading local models. No window code here: the window and the phone page both call this.

The user decides. Every listed model can be downloaded and picked; the program informs and warns, and refuses only
what cannot work: a graphics card that is not there, a download that does not match its hash, a full disk.
"Automatic" is a fixed rule over recorded measurements (see auto), so the same computer gets the same answer."""

import os, shutil, urllib.request
from . import gpu, registry, results

AUTO = 'auto'
ROLES = (('vision', 'Reading model'), ('text', 'Word-checking model'))
CHUNK = 1024 * 1024
SPARE = 200 * 1024 * 1024  # kept free on the disk after a download


class Stopped(Exception):
    """the user cancelled a download"""


def ram_gb():
    try:
        with open('/proc/meminfo') as f:
            return int(f.readline().split()[1]) / 1024 / 1024
    except (OSError, ValueError, IndexError):
        return None  # unknown: do not guess


def size(entry):
    return sum(f['size'] for f in entry['files'])


def gb(n):
    return f'{n / 1e9:.1f} GB'


def present(entry, home=None):
    """Every file is there with its exact size. No hashing: this is for drawing the list. The hash is checked when
    a download ends and again when the model is loaded."""
    home = os.path.expanduser(home or registry.HOME)
    return all(registry.plausible(os.path.join(home, f['name'])) and os.path.isfile(os.path.join(home, f['name'])) for f in entry['files'])


def tag(entry, data=None):
    return 'Default' if entry['default'] else 'Tested' if results.get(entry['id'], data) else 'Untested'


def warnings(entry, device=None, use_gpu=False, ram=None, data=None):
    """what the user should know before picking this model; none of it forbids the pick"""
    W = []
    ram = ram_gb() if ram is None else ram
    if ram and entry['ram_gb'] > ram:
        W.append(f'Needs about {entry["ram_gb"]} GB of memory; this computer has {ram:.0f} GB.')
    if use_gpu and device and not gpu.fits(entry['files'], device):
        W.append(
            f'Does not fit on the graphics card ({gpu.need_mb(entry["files"])} MB needed, {device["free_mb"]} MB free). It will run on the processor.'
        )
    base = next((e for e in registry.MODELS if e['role'] == entry['role'] and e['default']), None)
    on = 'gpu' if use_gpu and device and gpu.fits(entry['files'], device) else 'cpu'
    a, b = results.seconds(entry['id'], on, data), base and results.seconds(base['id'], 'cpu', data)
    if on == 'cpu' and a and b and a > b * results.CEILING:
        W.append(f'Slow without a graphics card: about {a / b:.1f} times the time of {base["label"]}.')
    if not results.get(entry['id'], data):
        W.append('Not tested with this program.')
    return W


def rows(role, home=None, *, device=None, use_gpu=False, ram=None, data=None):
    """one row per listed model of a role, for the list in the window"""
    return [
        dict(
            id=e['id'],
            label=e['label'],
            tag=tag(e, data),
            size=gb(size(e)),
            licence=e['licence'],
            installed=present(e, home),
            warnings=warnings(e, device, use_gpu, ram, data),
            entry=e,
        )
        for e in registry.MODELS
        if e['role'] == role
    ]


def auto(role, home=None, *, device=None, use_gpu=False, ram=None, data=None, have=None):
    """The automatic choice -> dict(entry, backend, why, suggest).

    1. Only installed, verified models that this computer has the memory for.
    2. Of those, only models whose accuracy trials passed (results: better).
    3. Of those, only models no slower here than 1.5 x the base model on the processor.
    4. Otherwise the default model. Equal candidates: the fastest, then the smallest.
    `suggest` names a model that would win if it were downloaded. Nothing is downloaded here."""
    ram = ram_gb() if ram is None else ram
    have = registry.installed(role, home) if have is None else have
    base = next((e for e in registry.MODELS if e['role'] == role and e['default']), None)
    limit = base and results.seconds(base['id'], 'cpu', data)
    on = lambda e: 'gpu' if use_gpu and device and gpu.fits(e['files'], device) else 'cpu'

    def good(e):
        t = results.seconds(e['id'], on(e), data)
        r = results.get(e['id'], data)
        return bool(r and r['better'] and t and limit and t <= limit * results.CEILING and not (ram and e['ram_gb'] > ram))

    rank = lambda e: (results.seconds(e['id'], on(e), data), size(e), e['id'])
    ids = {e['id'] for e in have}
    win = sorted((e for e in have if good(e)), key=rank)
    miss = sorted((e for e in registry.MODELS if e['role'] == role and e['id'] not in ids and good(e)), key=rank)
    if win:
        e = win[0]
        why = 'best tested model that is fast enough on this computer' + (' with its graphics card' if on(e) == 'gpu' else '')
    else:
        e = next((x for x in have if x['default']), None) or next((x for x in have if x['tier'] == 'base'), None)
        why = 'the tested default' if e else 'no verified model is installed'
    return dict(entry=e, backend=on(e) if e else None, why=why, suggest=miss[0] if miss and not win else None)


def pick(role, want, home=None, **k):
    """the model to load for a role: the user's pick if it is installed and verified, else the automatic choice
    -> dict(entry, backend, why, automatic)"""
    if want and want != AUTO:
        e = registry.choose(role, home, want)
        if e and e['id'] == want:
            on = 'gpu' if k.get('use_gpu') and k.get('device') and gpu.fits(e['files'], k['device']) else 'cpu'
            return dict(entry=e, backend=on, why='picked by hand', automatic=False, suggest=None)
    return dict(auto(role, home, **k), automatic=True)


def path(entry, home=None):
    """the model file of an entry, as Reader wants it"""
    home = os.path.expanduser(home or registry.HOME)
    return os.path.join(home, next(f['name'] for f in entry['files'] if f['part'] == 'model'))


def enable_gpu(home=None, *, check=gpu.probe):
    """The user ticked "Use the graphics card" -> dict(ok, device, message, warnings).
    ok False: leave the box unticked and show message; nothing else changes.
    warnings name each listed model that will not fit on this card."""
    p = check()
    if not p['ok']:
        return dict(ok=False, device=None, message=p['reason'], warnings=[])
    d = p['device']
    W = [
        f'{e["label"]} needs about {gpu.need_mb(e["files"])} MB; it will run on the processor.'
        for e in registry.MODELS
        if not gpu.fits(e['files'], d)
    ]
    return dict(ok=True, device=d, message=f'{d["label"]}, {d["free_mb"]} MB free', warnings=W)


def download(entry, home=None, *, progress=None, cancel=None, opener=urllib.request.urlopen, free=None):
    """Fetch every missing file of a model into the model folder.
    Each file is written under a .part name, checked against its size and SHA-256, and only then given its real
    name. Completed files stay installed for retry if a later part fails or is cancelled."""
    home = os.path.expanduser(home or registry.HOME)
    os.makedirs(home, exist_ok=True)
    todo = [f for f in entry['files'] if not registry.verified(os.path.join(home, f['name']), f)]
    need = sum(f['size'] for f in todo)
    have = shutil.disk_usage(home).free if free is None else free
    if need + SPARE > have:
        raise ValueError(f'Not enough room on the disk: {gb(need)} needed, {gb(have)} free.')
    done = 0
    for f in todo:
        part = os.path.join(home, f['name'] + '.part')
        try:
            with opener(registry.url(entry, f), timeout=60) as r, open(part, 'wb') as o:
                got = 0
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Stopped()
                    b = r.read(CHUNK)
                    if not b:
                        break
                    got += len(b)
                    if got > f['size']:
                        raise ValueError(f['name'] + ' is larger than expected. This file was not installed.')
                    o.write(b)
                    if progress:
                        progress(done + got, need, f['name'])
                o.flush()
                os.fsync(o.fileno())
            if not registry.verified(part, f, remember=False):
                raise ValueError(f['name'] + ' did not pass verification. This file was not installed.')
            target = os.path.join(home, f['name'])
            if os.path.islink(target):
                os.unlink(target)
            os.replace(part, target)
            done += f['size']
        finally:
            if os.path.lexists(part):
                os.remove(part)
    return path(entry, home)


def remove(entry, home=None):
    """delete a model's files; called only after the user has confirmed"""
    home = os.path.expanduser(home or registry.HOME)
    shared = {f['name'] for e in registry.MODELS if e is not entry for f in e['files']}
    for f in entry['files']:
        p = os.path.join(home, f['name'])
        if f['name'] not in shared and os.path.lexists(p):
            os.remove(p)
