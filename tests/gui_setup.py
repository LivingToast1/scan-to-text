"""Drives the set-up page in the real window. gui_setup.py OUTDIR MODELFOLDER   (use an empty XDG_CONFIG_HOME)"""

import sys, os, gi

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Gsk, GLib


def run():
    from scantotext import gui

    out, model = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    app = gui.App()
    opened = []
    pick = [None]
    gui.Window.browse = lambda s, u: opened.append(u)

    class Fake:
        def __init__(s, **k):
            pass

        def select_folder(s, w, c, f):
            f(s, None)

        def select_folder_finish(s, r):
            return gui.Gio.File.new_for_path(pick[0])

    def shot(w, n):
        p = Gtk.WidgetPaintable.new(w)
        s = Gtk.Snapshot()
        W, H = w.get_width(), w.get_height()
        p.snapshot(s, W, H)
        node = s.to_node()
        r = Gsk.CairoRenderer()
        r.realize(None)
        r.render_texture(node, None).save_to_png(f'{out}/{n}.png')
        r.unrealize()
        print('shot', n, W, H, flush=True)

    def walk(x):
        c = x.get_first_child()
        while c:
            yield c
            yield from walk(c)
            c = c.get_next_sibling()

    def script(w):
        yield 1200
        d = w.get_visible_dialog()
        assert d and d is w.setupd, 'not shown at the first start'
        shot(w, 's1_first')
        B = lambda t: [x for x in walk(d) if isinstance(x, Gtk.Button) and x.get_label() == t]
        [b.emit('clicked') for b in B('Download') + B('Open')]
        print(opened)
        assert len(opened) == 3
        z = [x for x in walk(d) if isinstance(x, Gtk.ScrolledWindow)][0]
        a = z.get_vadjustment()
        a.set_value(a.get_upper())
        yield 600
        shot(w, 's2_end')
        gui.Gtk.FileDialog = Fake
        pick[0] = out
        B('Choose folder')[0].emit('clicked')
        yield 700
        shot(w, 's3_wrong')
        w.get_visible_dialog().force_close()
        yield 500
        pick[0] = model
        B('Choose folder')[0].emit('clicked')
        yield 900
        assert w.model == model and w.get_visible_dialog() is None
        assert gui.config() == {'model': model, 'setup': True}, gui.config()
        shot(w, 's4_ready')
        w.set_default_size(400, 740)
        yield 700
        w.setup()
        yield 900
        d = w.setupd
        shot(w, 's5_narrow')
        d.force_close()
        yield 400
        w.model = ''
        gui.keep(model='')
        w.close()
        yield 400
        app.activate()
        yield 900
        n = app.get_active_window()
        assert n is not w and n.get_visible_dialog() is None, 'shown a second time'
        print('OK', flush=True)
        app.quit()

    def act(a):
        if getattr(app, 't', 0):
            return
        app.t = 1
        Gtk.Settings.get_default().props.gtk_enable_animations = False
        app.hold()
        g = script(a.get_active_window())

        def step():
            try:
                GLib.timeout_add(next(g), step)
            except StopIteration:
                pass
            except Exception:
                import traceback

                traceback.print_exc()
                os._exit(1)
            return False

        step()

    app.connect_after('activate', act)
    app.set_flags(app.get_flags() | gui.Gio.ApplicationFlags.NON_UNIQUE)
    app.run([])


if __name__ == '__main__':
    run()
