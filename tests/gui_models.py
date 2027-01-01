"""Drives the "Models and graphics card" page in the real window. gui_models.py OUTDIR
Run with empty HOME and XDG_CONFIG_HOME: no real model folder, card or network is used."""

import sys, os, gi

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Gsk, GLib, Adw


def run():
    from scantotext import gui, chooser, gpu

    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    assert not os.path.exists(os.path.expanduser('~/.local/share/scan-to-text')), 'use an empty HOME'
    app = gui.App()
    card = [dict(ok=False, device=None, message='No graphics card that can run local models was found on this computer.', warnings=[])]
    chooser.enable_gpu = lambda *a, **k: card[0]
    gpu.probe = lambda *a, **k: dict(ok=False, device=None, devices=[], reason='none')
    fetched = []

    def fake(e, home=None, progress=None, cancel=None, **k):
        fetched.append(e['id'])
        raise ValueError('Not enough room on the disk: 1.8 GB needed, 0.1 GB free.')

    chooser.download = fake

    def shot(w, n):
        p = Gtk.WidgetPaintable.new(w)
        s = Gtk.Snapshot()
        W, H = w.get_width(), w.get_height()
        p.snapshot(s, W, H)
        r = Gsk.CairoRenderer()
        r.realize(None)
        r.render_texture(s.to_node(), None).save_to_png(f'{out}/{n}.png')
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
        if d:
            d.force_close()
            yield 400
        w.models()
        yield 900
        d = w.get_visible_dialog()
        assert d and d.get_title() == 'Models and graphics card'
        rows = lambda: [x.get_title() for x in walk(d) if isinstance(x, Adw.ActionRow)]
        B = lambda t: [x for x in walk(d) if isinstance(x, Gtk.Button) and x.get_label() == t]
        sw = lambda: [x for x in walk(d) if isinstance(x, Adw.SwitchRow)][0]
        assert rows() == ['Use the graphics card', 'Automatic', 'GLM-OCR', 'PaddleOCR-VL 1.8', 'MiniCPM-OCR 1.0', 'Automatic', 'Qwen3 1.7B', 'Qwen3.5 4B'], rows()
        assert len(B('Download')) == 5 and len(B('Test results')) == 5
        assert not sw().get_active() and os.environ['SCANTOTEXT_GPU'] == '0'
        shot(w, 'm1_list')
        assert isinstance(w.chosen(), tuple), 'model selection shadowed the language selector'
        scroll = next(x for x in walk(d) if isinstance(x, Gtk.ScrolledWindow)
                      and x.get_vadjustment().get_upper() > x.get_vadjustment().get_page_size())
        adj = scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        yield 350
        last = next(x for x in walk(d) if isinstance(x, Adw.ActionRow) and x.get_title() == 'Qwen3.5 4B')
        buttons = [b for b in walk(last) if isinstance(b, Gtk.Button)]
        assert {'Download', 'Test results'} <= {b.get_label() for b in buttons}
        for b in buttons:
            ok, bounds = b.compute_bounds(scroll)
            assert ok and b.get_sensitive() and bounds.get_y() >= 0 and bounds.get_y() + bounds.get_height() <= scroll.get_height()
        shot(w, 'm5_text_controls')
        adj.set_value(0)
        yield 350
        # no card: the switch goes back, nothing is saved
        sw().set_active(True)
        yield 700
        assert not sw().get_active(), 'switch stayed on without a card'
        assert not gui.config().get('gpu') and os.environ['SCANTOTEXT_GPU'] == '0'
        shot(w, 'm2_nocard')
        top = w.get_visible_dialog()
        assert isinstance(top, Adw.AlertDialog) and 'cannot be used' in top.get_heading(), top
        top.force_close()
        yield 400
        # a card that is too small for one model: switched on, with a warning
        card[0] = dict(ok=True, device=dict(name='Vulkan0', label='Test card', total_mb=3000, free_mb=3000), message='', warnings=['Qwen3.5 4B needs about 3638 MB; it will run on the processor.'])
        sw().set_active(True)
        yield 900
        assert gui.config().get('gpu') is True and os.environ['SCANTOTEXT_GPU'] == '1'
        top = w.get_visible_dialog()
        assert isinstance(top, Adw.AlertDialog) and 'do not fit' in top.get_heading()
        shot(w, 'm3_warn')
        top.force_close()
        yield 400
        assert sw().get_active()
        # test results open
        B('Test results')[1].emit('clicked')
        yield 700
        top = w.get_visible_dialog()
        txt = [x.get_label() for x in walk(top) if isinstance(x, Gtk.Label) and 'Accuracy' in (x.get_label() or '')]
        assert txt and 'Greek 82.1 %' in txt[0] and 'Hebrew: Not yet tested' in txt[0], txt
        shot(w, 'm4_results')
        top.force_close()
        yield 400
        # a download that fails says why and installs nothing
        B('Download')[0].emit('clicked')
        yield 900
        assert fetched == ['glm-ocr'], fetched
        top = w.get_visible_dialog()
        assert isinstance(top, Adw.AlertDialog) and 'not downloaded' in top.get_heading()
        top.force_close()
        yield 400
        assert len(B('Download')) == 5
        # switching off again
        sw().set_active(False)
        yield 500
        assert gui.config().get('gpu') is False and os.environ['SCANTOTEXT_GPU'] == '0'
        print('OK', flush=True)
        os._exit(0)

    def act(a):
        if getattr(app, 't', 0):
            return
        app.t = 1
        Gtk.Settings.get_default().props.gtk_enable_animations = False
        app.hold()
        w = app.get_active_window()
        w.set_default_size(1000, 820)
        g = script(w)

        def step():
            try:
                GLib.timeout_add(next(g), step)
            except StopIteration:
                pass
            except BaseException:
                import traceback

                traceback.print_exc()
                os._exit(1)
            return False

        step()

    app.connect_after('activate', act)
    app.set_flags(app.get_flags() | gui.Gio.ApplicationFlags.NON_UNIQUE)
    app.run([])


run()
