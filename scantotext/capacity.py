"""Detect CPUs visible to this process. CPU numbers need not be consecutive."""
import os, subprocess, sys
from pathlib import Path
from . import thermal
from .source import ScanError


def core_id(cpu):
    folder = Path(f'/sys/devices/system/cpu/cpu{cpu}/topology')
    pair = tuple(int((folder / name).read_text()) for name in ('physical_package_id', 'core_id'))
    if min(pair) < 0:
        raise ValueError('Unknown topology')
    return pair


def detect():
    """Physical cores (None when unavailable), usable logical CPUs."""
    if sys.platform == 'darwin':
        try:
            values = subprocess.check_output(
                ['/usr/sbin/sysctl', '-n', 'hw.physicalcpu', 'hw.logicalcpu'], text=True, timeout=2
            )
            cores, threads = map(int, values.split())
            if 0 < cores <= threads:
                return cores, threads
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    try:
        cpus = os.sched_getaffinity(0)
    except (AttributeError, OSError):
        cpus = None
    if not cpus:
        return None, max(1, os.cpu_count() or 1)
    try:
        return len({core_id(cpu) for cpu in cpus}), len(cpus)
    except (OSError, ValueError):
        return None, len(cpus)


def memory_limit():
    """Keep roughly 2 GiB for other apps, then budget 1 GiB per page worker."""
    try:
        with open('/proc/meminfo') as f:
            for line in f:
                if line.startswith('MemAvailable:'):
                    return max(1, int(line.split()[1]) // 1048576 - 2)
    except (OSError, ValueError, IndexError):
        pass
    if sys.platform == 'darwin':
        try:
            total = int(subprocess.check_output(['/usr/sbin/sysctl', '-n', 'hw.memsize'], timeout=2))
            return max(1, total // (2 ** 31) - 1)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return 12


def plan(requested=0, pages=None):
    if isinstance(requested, bool) or not isinstance(requested, int) or not 0 <= requested <= 32:
        raise ScanError('Choose 0 for automatic workers or a number from 1 to 32.')
    cores, threads = detect()
    maximum = 1 if thermal.android() else min(32, threads)
    # Leave headroom. SMT siblings share resources with their primary core.
    budget = cores + 2 * (threads - cores) // 3 if cores else threads - 1
    auto = max(1, min(maximum, threads - 1, budget, 12, memory_limit()))
    selected = min(maximum, requested or auto)
    if pages is not None:
        selected = min(selected, pages)
    return dict(cores=cores, threads=threads, maximum=maximum, automatic=auto, workers=selected,
                manual=bool(requested))


def describe(info):
    cores = info['cores']
    cpu = (f"{cores} physical core{'s' if cores != 1 else ''}, " if cores else 'Physical cores unavailable, ')
    mode = 'Manual' if info['manual'] else 'Automatic'
    threads, workers = info['threads'], info['workers']
    return (f"{cpu}{threads} available thread{'s' if threads != 1 else ''}. "
            f"{mode}: up to {workers} page worker{'s' if workers != 1 else ''}.")
