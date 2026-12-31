"""Drives the real window: open, automatic choice, convert, export, help. gui_shots.py SCAN OUTDIR"""

import sys, os, gi

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Gsk, GLib, Adw


def run():
    from scantotext import gui

    scan, out = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    app = gui.App()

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

    def script(w):
        yield 900
        shot(w, '1_empty')
        w.open([scan])
        yield 1500
        [x.force_close() for x in [w.get_visible_dialog()] if x]  # the offer of a model
        yield 500
        shot(w, '2_open')
        w.choose()
        while w.busy:
            yield 300
        yield 1200
        assert w.auto, 'no choice'
        print('auto', w.tools(), w.chosen())
        shot(w, '3_auto')
        from scantotext.tools import LEVELS, level

        kept = w.sw['columns'].get_active()
        for i in range(1, len(LEVELS) + 1):  # the slider sets the switches
            w.pace.set_value(i)
            yield 100
            assert level(w.tools()) == i and w.sw['columns'].get_active() == kept, i
            assert w.l_pace.get_label().startswith(LEVELS[i - 1].name)
        shot(w, '3_slider')
        w.sw['clean'].set_active(False)  # and follows them
        yield 100
        assert w.l_pace.get_label().startswith('A mixed'), w.l_pace.get_label()
        w.pace.set_value(3)
        yield 100
        assert level(w.tools()) == 3
        w.convert()
        yield 700
        shot(w, '4_busy')
        while w.busy:
            yield 300
        yield 1500
        assert w.result and not w.result.errors, w.result and w.result.errors
        shot(w, '5_result')
        w.write(out + '/gui.pdf')
        w.write(out + '/gui.odt')
        from scantotext import perplexity as X

        w.b_exp.popup()
        yield 700
        shot(w, '15_export')
        w.b_exp.popdown()
        yield 300
        went = []
        real, w.handover = w.handover, lambda: went.append('app')
        w.perplexity()
        yield 1200
        d, cp, no, go = w.pplx
        cp.emit('clicked')
        yield 500
        assert cp.get_label() == 'Copied'
        shot(w, '16_perplexity')
        no.set_active(True)
        go.emit('clicked')
        yield 600
        assert went == ['app'] and w.get_visible_dialog() is None
        w.perplexity()  # the notice was declined
        yield 300
        assert went == ['app', 'app'] and w.get_visible_dialog() is None
        gui.keep(perplexity=False)
        w.handover = real
        # without an installed app the web page is opened
        old, w.browse = w.browse, went.append
        gui.handler = lambda _: False
        w.launch([out + '/gui.pdf'])
        yield 1500
        assert went[-1] == X.WEB, went
        w.browse = old
        shot(w, '17_after')
        d = w.helppage()
        d.present(w)
        yield 1200
        shot(w, '6_help')

        def rows(x):
            c = x.get_first_child()
            while c:
                yield c
                yield from rows(c)
                c = c.get_next_sibling()

        r = [x for x in rows(d) if isinstance(x, Adw.ExpanderRow)]
        r[0].set_expanded(True)
        yield 900
        shot(w, '7_help_open')
        d.force_close()
        yield 500
        if os.environ.get('MODEL'):
            w.model = os.environ['MODEL']
            w.show()
            w.double()
            yield 400
            while w.busy:
                yield 300
            yield 800
            shot(w, '9_double')
            w.r_lines.set_selected(0)
            w.confirm()
            yield 3000
            shot(w, '10_confirming')
            while w.busy:
                yield 300
            yield 1200
            print(w.result.notes['model'])
            shot(w, '11_report')
            [x.force_close() for x in [w.get_visible_dialog()] if x]
            yield 500
            w.b_chk.popup()
            yield 700
            shot(w, '12_menu')
            w.b_chk.popdown()
            yield 300
            k = len(w.result.notes['review'])
            assert k, 'nothing to review'
            w.review()
            yield 2500
            shot(w, '13_review')
            d, e, ch = w.rev
            e.set_text('Test')
            ch.emit('clicked')
            yield 1200
            assert len(w.result.notes['review']) == k - 1
            d.close()
            yield 700
            shot(w, '14_after')
        w.clean()
        yield 900
        shot(w, '17_clean')
        w.get_visible_dialog().force_close()
        yield 400
        import tempfile

        with tempfile.TemporaryDirectory() as t:
            w.cleaned(t + '/c.pdf', [1], 'bw', True)
            while w.busy:
                yield 200
            assert os.path.getsize(t + '/c.pdf') > 1000
        yield 400
        shot(w, '18_cleaned')
        w.convert()
        yield 1500
        w.stop()
        while w.busy:
            yield 200
        assert w.cancel.is_set()
        w.set_default_size(400, 740)
        yield 1200
        shot(w, '8_narrow')
        print('OK', flush=True)
        app.quit()

    def act(a):
        Gtk.Settings.get_default().props.gtk_enable_animations = False
        w = a.get_active_window()
        g = script(w)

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
