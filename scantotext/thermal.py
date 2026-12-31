"""Platform thermal signals. Never compare battery and processor temperatures."""
import os, sys, time
from . import resume
from functools import lru_cache
from .source import ScanError


class ThermalError(ScanError):
    pass


def android():
    return bool(os.environ.get('SCANTOTEXT_ANDROID'))


@lru_cache(None)
def mac_reader():
    import ctypes as c
    c.CDLL('/System/Library/Frameworks/Foundation.framework/Foundation')
    lib = c.CDLL('/usr/lib/libobjc.A.dylib')
    ptr = c.c_void_p
    lib.objc_getClass.argtypes = lib.sel_registerName.argtypes = [c.c_char_p]
    lib.objc_getClass.restype = lib.sel_registerName.restype = ptr
    send = c.CFUNCTYPE(ptr, ptr, ptr)(('objc_msgSend', lib))
    state = c.CFUNCTYPE(c.c_long, ptr, ptr)(('objc_msgSend', lib))
    obj = send(lib.objc_getClass(b'NSProcessInfo'), lib.sel_registerName(b'processInfo'))
    if not obj:
        raise RuntimeError('No thermal state')
    selector = lib.sel_registerName(b'thermalState')
    return lambda: state(obj, selector)


def phone():
    from java import jclass
    return tuple(jclass('local.scantotext.Main').heatReadings())


def reading(limit, sensor):
    """True: pause, False: safe to restart, None: hold previous state."""
    if android():
        status, battery = phone()
        if status == -2 or (status < 0 and battery < 0):
            raise RuntimeError('No Android thermal readings')
        if status >= 2 or battery >= 390:
            return True
        if status <= 0 and battery <= 360:
            return False
        return None
    if sys.platform == 'darwin':
        state = mac_reader()()
        if state not in range(4):
            raise RuntimeError('Invalid thermal state')
        return state >= 2
    if not limit:
        return False
    path = sensor()
    if not path:
        raise RuntimeError('No CPU sensor')
    with open(path) as f:
        value = int(f.read())
    if not 0 < value <= 200000:
        raise ValueError('Invalid CPU temperature')
    if value >= limit * 1000:
        return True
    return False if value <= max(1, limit - 7) * 1000 else None


def wait(limit, sensor, cancel=None, notify=None, sleep=time.sleep):
    from .pipeline import Cancelled
    if not limit and not android() and sys.platform != 'darwin':
        return
    root = resume.root()
    latch = root / 'cooling'
    try:
        paused = latch.exists()
    except OSError as exc:
        raise ThermalError('Cannot check the saved cooling state.') from exc
    announced = False
    failures = 0
    while True:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        try:
            state = reading(limit, sensor)
            failures = 0
        except Exception as exc:
            if not paused and not android() and sys.platform != 'darwin':
                return  # Linux boxes with no readable CPU sensor retain OS protection.
            failures += 1
            if failures >= 3:
                raise ThermalError('Cannot verify cooling. Reopen the scan when the sensor is available.') from exc
            state = True
        if state is False or (not paused and state is None):
            if paused:
                try:
                    latch.unlink(missing_ok=True)
                except OSError as exc:
                    raise ThermalError('Cannot clear the cooling state. Check recovery storage.') from exc
            if announced and notify:
                notify('Cooled down. Resuming')
            return
        if not announced and notify:
            notify('Cooling down. Will resume automatically')
            announced = True
        if not paused:
            try:
                root.mkdir(mode=0o700, parents=True, exist_ok=True)
                latch.touch(mode=0o600)
            except OSError as exc:
                raise ThermalError('Cannot save the cooling state. Check recovery storage.') from exc
        paused = True
        if cancel is not None:
            if cancel.wait(3):
                raise Cancelled()
        else:
            sleep(3)
