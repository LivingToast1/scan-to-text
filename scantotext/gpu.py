"""Graphics card use for the local models. It is off unless the user switches it on.

The check asks the program that runs the models (llama-server) which devices it can use, so the answer is the one
that program will act on. A software renderer (a processor pretending to be a graphics card) counts as no card.
A model goes to the card whole or not at all: it must fit into the card's free memory with room for its working data."""

import os, re, subprocess

ENV = 'SCANTOTEXT_GPU'
SOFTWARE = ('llvmpipe', 'lavapipe', 'swiftshader', 'softpipe', 'software rasterizer')
# Working memory beside the model file itself (context of 4096 tokens, picture buffers). An allowance, not a
# universal measurement. Main's single-load RX 7600 trials: GLM ~1.68 GiB total (1368 MiB
# files), Paddle ~1.73 GiB (1734 MiB files). Keep headroom for other models and workloads.
OVERHEAD_MB = 1024
MIB = 1024 * 1024
# llama.cpp b13813 common/arg.cpp prints each device as:  "  %s: %s (%zu MiB, %zu MiB free)"
LINE = re.compile(r'^\s+(\S+): (.*) \((\d+) MiB, (\d+) MiB free\)\s*$')


def parse(text):
    """devices from `llama-server --list-devices`, software renderers left out"""
    out = []
    for l in text.split('\n'):
        m = LINE.match(l)
        if m and not any(x in m[2].lower() for x in SOFTWARE):
            out.append(dict(name=m[1], label=m[2], total_mb=int(m[3]), free_mb=int(m[4])))
    return out


def probe(engine=None, *, timeout=20, runner=subprocess.run):
    """-> dict(ok, device, devices, reason). Never raises: a missing program, a crash or a hang all mean no card."""
    if engine is None:
        from .model import engine as find

        engine = find()
    no = lambda why: dict(ok=False, device=None, devices=[], reason=why)
    if not engine:
        return no('The program that runs local models (llama-server) is not installed.')
    env = dict(os.environ)
    env['LD_LIBRARY_PATH'] = os.path.dirname(engine) + ':' + env.get('LD_LIBRARY_PATH', '')
    try:
        r = runner([engine, '--list-devices'], capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return no('The graphics card did not answer in time.')
    except OSError as e:
        return no('The graphics card could not be checked: ' + str(e)[:120])
    if r.returncode:
        return no('The graphics card could not be checked.')
    text = r.stdout or ''
    D = parse(text)
    if not D:
        soft = any(x in text.lower() for x in SOFTWARE)
        return no(
            'Only a software renderer was found. It is slower than the processor, so it is not used.'
            if soft
            else 'No graphics card that can run local models was found on this computer.'
        )
    D.sort(key=lambda d: (-d['free_mb'], d['name']))
    return dict(ok=True, device=D[0], devices=D, reason='')


def need_mb(files):
    """memory a model needs on the card: its files plus the allowance. files: paths or registry file entries"""
    size = lambda f: f['size'] if isinstance(f, dict) else os.path.getsize(f)
    return -(-sum(size(f) for f in files if f) // MIB) + OVERHEAD_MB


def fits(files, device):
    return bool(device) and need_mb(files) <= device['free_mb']


def wanted():
    return os.environ.get(ENV) == '1'


def plan(files, *, want=None, check=probe):
    """How to start one model -> dict(backend, args, note).
    Not wanted: the processor, said outright, because llama-server would otherwise use a card by itself.
    Wanted: the card when there is one and the model fits; else the processor, with the reason."""
    cpu = lambda note: dict(backend='cpu', args=['--device', 'none'], note=note)
    if not (wanted() if want is None else want):
        return cpu('')
    p = check()
    if not p['ok']:
        return cpu(p['reason'])
    d = p['device']
    if not fits(files, d):
        return cpu(f'{d["label"]} has {d["free_mb"]} MB free; this model needs about {need_mb(files)} MB.')
    return dict(backend='gpu', args=['--device', d['name'], '-ngl', 'all'], note=d['label'])


def offloaded(log):
    """(layers on the card, layers in all) from the server's own log, or None when it does not say"""
    m = re.search(r'offloaded (\d+)/(\d+) layers to GPU', log)
    return (int(m[1]), int(m[2])) if m else None


def assignment(log, device):
    """Device selection is evidence of GPU use, not proof of full offload."""
    layers = offloaded(log)
    if layers:
        return 'full' if layers[0] == layers[1] and layers[0] else 'partial' if layers[0] else 'none'
    assigned = re.findall(r'layer\s+\d+ assigned to device ([^,\s]+)', log)
    if assigned and device not in assigned:
        return 'none'
    if any(d != device for d in assigned):
        return 'partial'
    if device in assigned or re.search(r'using device ' + re.escape(device) + r'(?=\s|$)', log):
        return 'selected'
    return 'unknown'
