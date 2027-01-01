"""The window. Reading runs in other processes; this file only shows it."""

import json, os, sys, threading
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango
from . import APP_ID, NAME, __version__
from .tools import TOOLS, LANGS, DEFAULT, HELP, GROUPS, LEVELS, paced, level
from .source import Source, ScanError, parse_pages, IMAGES

CSS = '''
.scanpage{background:white;box-shadow:0 1px 6px alpha(black,.35);}
.result{padding:18px;}
.why{font-size:small;}
'''


def texture(im):
    im = im.convert('RGB')
    return Gdk.MemoryTexture.new(
        im.width, im.height, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(im.tobytes()), im.width * 3
    )


def handler(scheme):
    return Gio.AppInfo.get_default_for_uri_scheme(scheme) is not None


def conf():
    return os.path.join(GLib.get_user_config_dir(), 'scan-to-text.json')


def config():
    try:
        with open(conf(), encoding='utf8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def keep(**k):
    d = dict(config(), **k)
    try:
        os.makedirs(os.path.dirname(conf()), exist_ok=True)
        with open(conf(), 'w', encoding='utf8') as f:
            json.dump(d, f)
    except OSError:
        pass


class Window(Adw.ApplicationWindow):
    def __init__(s, app):
        super().__init__(application=app, title=NAME, default_width=1160, default_height=780)
        s.set_size_request(360, 480)
        s.src = None
        s.result = None
        s.cancel = None
        s.busy = False
        s.page = 1
        s.compare = []
        s.model = config().get('model', '')
        s.model = s.model if os.path.exists(s.model) else ''
        # the graphics card is used only when the user switched it on; model.Reader reads this
        os.environ['SCANTOTEXT_GPU'] = '1' if config().get('gpu') else '0'
        s.choice = ''
        if config().get('vision'):
            s.bg(lambda: s.resolve(), lambda r, e: r and s.apply_vision(r))
        s.auto = None
        s.gen = 0
        s.textok = True
        s.toasts = Adw.ToastOverlay()
        s.split = Adw.OverlaySplitView(min_sidebar_width=340, max_sidebar_width=430, sidebar_width_fraction=0.36)
        s.toasts.set_child(s.split)
        s.set_content(s.toasts)
        s.split.set_sidebar(s.side())
        s.split.set_content(s.main())
        b = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 760sp'))
        b.add_setter(s.split, 'collapsed', True)
        b.add_setter(s.panes, 'orientation', Gtk.Orientation.VERTICAL)
        b.add_setter(s.b_help, 'visible', False)
        b.add_setter(s.b_open, 'visible', False)
        s.add_breakpoint(b)
        b = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 480sp'))
        b.add_setter(s.split, 'collapsed', True)
        b.add_setter(s.panes, 'orientation', Gtk.Orientation.VERTICAL)
        b.add_setter(s.b_help, 'visible', False)
        b.add_setter(s.b_open, 'visible', False)
        b.add_setter(s.b_chk, 'visible', False)
        b.add_setter(s.b_menu, 'menu-model', s.m_small)
        s.add_breakpoint(b)
        d = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        d.connect('drop', lambda t, v, x, y: s.open([f.get_path() for f in v.get_files() if f.get_path()]) or True)
        s.add_controller(d)
        for n, f, k in (
            ('open', s.pick, '<Control>o'),
            ('help', s.help, 'F1'),
            ('about', s.about, None),
            ('auto', s.choose, '<Control>t'),
            ('convert', s.convert, '<Control>Return'),
            ('double', s.double, None),
            ('confirm', s.confirm, None),
            ('setup', s.setup, None),
            ('models', s.models, None),
            ('review', s.review, '<Control>r'),
            ('pdf', lambda *_: s.save('.pdf'), '<Control>e'),
            ('odt', lambda *_: s.save('.odt'), '<Control><Shift>e'),
            ('pplx', s.perplexity, None),
            ('record', lambda: s.save('.md'), None),
            ('bundle', lambda: s.save('.zip'), None),
            ('bug', lambda: s.report_issue(False), None),
            ('badscan', lambda: s.report_issue(True), None),
            ('clean', s.clean, None),
        ):
            a = Gio.SimpleAction.new(n, None)
            a.connect('activate', lambda a, p, f=f: f())
            s.add_action(a)
            setattr(s, 'a_' + n, a)
            if k:
                app.set_accels_for_action('win.' + n, [k])
        s.state()
        s.connect('close-request', s.closing)

    # ---- parts
    def side(s):
        v = Adw.ToolbarView()
        h = Adw.HeaderBar()
        h.set_title_widget(Adw.WindowTitle(title='Settings'))
        v.add_top_bar(h)
        p = Adw.PreferencesPage()
        v.set_content(p)
        s.prefs = p
        g = Adw.PreferencesGroup(title='Scan')
        p.add(g)
        s.r_scan = Adw.ActionRow(title='No scan chosen', subtitle='Open a PDF or images')
        s.r_scan.set_subtitle_lines(3)
        s.r_scan.set_title_lines(2)
        s.r_scan.set_use_markup(False)
        b = Gtk.Button(label='Open', valign=Gtk.Align.CENTER, action_name='win.open')
        s.r_scan.add_suffix(b)
        g.add(s.r_scan)
        s.r_pages = Adw.EntryRow(title='Pages, for example 1-20,35 (empty: all)')
        g.add(s.r_pages)
        from .capacity import plan, describe
        cpu = plan()
        choices = [f"Automatic (up to {cpu['automatic']})"] + [str(i) for i in range(1, cpu['maximum'] + 1)]
        s.r_workers = Adw.ComboRow(title='Page workers', model=Gtk.StringList.new(choices))
        s.r_workers.set_subtitle(describe(cpu).split('. ')[0])
        g.add(s.r_workers)
        s.lookup = Gtk.CheckButton(label='Step 0: Allow internet lookup for this PDF')
        s.lookup.set_visible(False)
        g.add(s.lookup)
        s.book = Adw.EntryRow(title='Book title (optional, searched locally)')
        s.book.set_visible(False)
        s.lookup.connect('toggled', lambda b: s.book.set_visible(b.get_active()))
        g.add(s.book)
        s.lookup.set_tooltip_text(
            'Qwen3 or the app searches locally. Libraries see catalogue requests and book IDs, not your PDF.'
        )
        g = Adw.PreferencesGroup()
        p.add(g)
        s.b_auto = Gtk.Button(action_name='win.auto')
        s.b_auto.set_child(Adw.ButtonContent(icon_name='starred-symbolic', label='Choose tools for me'))
        s.b_auto.add_css_class('suggested-action')
        s.b_auto.add_css_class('pill')
        s.b_auto.set_halign(Gtk.Align.CENTER)
        g.add(s.b_auto)
        s.l_note = Gtk.Label(wrap=True, xalign=0, visible=False, margin_top=12)
        s.l_note.add_css_class('dim-label')
        g.add(s.l_note)
        g = Adw.PreferencesGroup(title='Speed and accuracy')
        p.add(g)
        s.pace = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, len(LEVELS), 1)
        s.pace.set_round_digits(0)
        s.pace.set_draw_value(False)
        for i in range(len(LEVELS)):
            s.pace.add_mark(i + 1, Gtk.PositionType.BOTTOM, None)
        s.pace.update_property([Gtk.AccessibleProperty.LABEL], ['Speed and accuracy'])
        s.pace.set_value(level(DEFAULT))
        g.add(s.pace)
        b = Gtk.Box()  # labels on the marks themselves would run over the edge
        b.append(Gtk.Label(label='Speed', xalign=0, hexpand=True))
        b.append(Gtk.Label(label='Accuracy', xalign=1))
        g.add(b)
        s.l_pace = Gtk.Label(wrap=True, xalign=0, margin_top=6)
        s.l_pace.add_css_class('dim-label')
        g.add(s.l_pace)
        g = Adw.PreferencesGroup(title='Languages', description='Choose only those on the pages')
        p.add(g)
        s.x_lang = Adw.ExpanderRow(title='English')
        g.add(s.x_lang)
        s.langs = {}
        from .packs import PACKS, installed
        optional = PACKS.keys() - installed()
        for c, n in LANGS:
            r = Adw.SwitchRow(title=n)
            r.set_active(c == 'eng')
            r.connect('notify::active', lambda *_: s.langtitle())
            s.x_lang.add_row(r)
            s.langs[c] = r
            if c in optional:
                r.set_sensitive(False)
                b = Gtk.Button(label='Download ' + n, valign=Gtk.Align.CENTER)
                b.connect('clicked', s.download_language, c, r)
                s.x_lang.add_row(b)
        s.sw = {}
        for grp, _ in GROUPS:
            g = Adw.PreferencesGroup(title=grp)
            p.add(g)
            for t in TOOLS:
                if t.group != grp:
                    continue
                r = Adw.SwitchRow(title=t.name, subtitle=t.summary)
                r.set_active(t.id in DEFAULT)
                r.set_tooltip_text('Best for: ' + t.best)
                r.connect('notify::active', s.touched, t)
                g.add(r)
                s.sw[t.id] = r
            if grp == 'Accuracy':
                acc = g
        s.setting = False
        s.pace.connect('value-changed', s.repace)
        s.showpace()
        s.r_model = Adw.ActionRow(title='Local model', subtitle=os.path.basename(s.model) or 'None')
        s.r_model.set_use_markup(False)
        s.r_model.set_subtitle_lines(2)
        b = Gtk.Button(
            label='Set up',
            valign=Gtk.Align.CENTER,
            tooltip_text='Download a model or choose its folder',
            action_name='win.setup',
        )
        s.r_model.add_suffix(b)
        g.add(s.r_model)
        s.r_lines = Adw.ComboRow(
            title='The model reads',
            model=Gtk.StringList.new(['60 lines, at random', '200 lines, at random', 'Every line']),
        )
        g.add(s.r_lines)
        g = acc
        s.r_cmp = Adw.ActionRow(title='Text to compare with', subtitle='None')
        s.r_cmp.set_use_markup(False)
        b = Gtk.Button(label='Choose', valign=Gtk.Align.CENTER)
        b.connect('clicked', lambda *_: s.pick_text())
        s.r_cmp.add_suffix(b)
        g.add(s.r_cmp)
        return v

    def main(s):
        v = Adw.ToolbarView()
        h = Adw.HeaderBar()
        v.add_top_bar(h)
        s.title = Adw.WindowTitle(title=NAME)
        h.set_title_widget(s.title)
        b = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text='Show settings', active=True)
        b.bind_property('active', s.split, 'show-sidebar', 3)
        h.pack_start(b)
        s.b_open = Gtk.Button(icon_name='document-open-symbolic', tooltip_text='Open a scan', action_name='win.open')
        h.pack_start(s.b_open)
        m = Gio.Menu()
        m.append('Set up a local model', 'win.setup')
        m.append('Models and graphics card', 'win.models')
        m.append('Report a bug on GitHub…', 'win.bug')
        m.append('Report a bad scan on GitHub…', 'win.badscan')
        m.append('Help', 'win.help')
        m.append('About ' + NAME, 'win.about')
        s.b_menu = Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=m, tooltip_text='Main menu')
        h.pack_end(s.b_menu)
        s.b_help = Gtk.Button(icon_name='help-browser-symbolic', tooltip_text='Help', action_name='win.help')
        h.pack_end(s.b_help)
        e = Gio.Menu()
        e.append('PDF document (.pdf)', 'win.pdf')
        e.append('OpenDocument text (.odt)', 'win.odt')
        e.append('Tools and results (.md)', 'win.record')
        e.append('Scan, text and tools (.zip)', 'win.bundle')
        x = Gio.Menu()
        x.append('Check with Perplexity', 'win.pplx')
        e.append_section(None, x)
        x = Gio.Menu()
        x.append('Clean copy without text (.pdf)', 'win.clean')
        e.append_section(None, x)
        c = Gio.Menu()
        c.append('Double-check and fix', 'win.double')
        c.append('Confirm with local model', 'win.confirm')
        c.append('Review doubtful words', 'win.review')
        s.m_small = Gio.Menu()
        s.m_small.append_section('Check the text', c)
        s.m_small.append_section(None, m)
        s.b_chk = Gtk.MenuButton(label='Check', menu_model=c, tooltip_text='Check the finished text')
        s.b_exp = Gtk.MenuButton(
            label='Export',
            menu_model=e,
            tooltip_text='Save the text or a clean copy of the scan, or have Perplexity check it',
        )
        h.pack_end(s.b_exp)
        h.pack_end(s.b_chk)
        s.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        v.set_content(s.stack)
        w = Adw.StatusPage(
            icon_name=APP_ID,
            title='Turn a scan into text',
            description='Open a scanned PDF or images, or drop them here.\nThe scan itself is never changed.',
        )
        b = Gtk.Button(label='Open a scan', halign=Gtk.Align.CENTER, action_name='win.open')
        b.add_css_class('pill')
        b.add_css_class('suggested-action')
        w.set_child(b)
        s.stack.add_named(w, 'empty')
        s.panes = Gtk.Paned(
            wide_handle=True,
            position=400,
            resize_start_child=True,
            resize_end_child=True,
            shrink_start_child=False,
            shrink_end_child=False,
        )
        s.stack.add_named(s.panes, 'work')
        s.pic = Gtk.Picture(
            content_fit=Gtk.ContentFit.SCALE_DOWN,
            can_shrink=True,
            margin_top=12,
            margin_bottom=12,
            margin_start=12,
            margin_end=12,
            alternative_text='Page of the scan',
        )
        s.pic.set_size_request(160, 200)
        s.panes.set_start_child(s.pic)
        s.tv = Gtk.TextView(
            editable=False,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            cursor_visible=False,
            left_margin=18,
            right_margin=18,
            top_margin=18,
            bottom_margin=18,
            pixels_inside_wrap=3,
        )
        s.tv.update_property([Gtk.AccessibleProperty.LABEL], ['Recognised text'])
        z = Gtk.ScrolledWindow(child=s.tv, hexpand=True, vexpand=True)
        z.set_size_request(200, 120)
        s.ts = Gtk.Stack()
        s.ts.add_named(Adw.StatusPage(title='No text yet', description='Choose tools, then press Convert.'), 'none')
        s.ts.add_named(z, 'text')
        s.panes.set_end_child(s.ts)
        B = Gtk.Box(spacing=8, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        v.add_bottom_bar(B)
        s.bar = B
        s.b_prev = Gtk.Button(icon_name='go-previous-symbolic', tooltip_text='Previous page')
        s.b_next = Gtk.Button(icon_name='go-next-symbolic', tooltip_text='Next page')
        s.b_prev.connect('clicked', lambda *_: s.go(-1))
        s.b_next.connect('clicked', lambda *_: s.go(1))
        s.l_page = Gtk.Label(label='')
        s.l_page.add_css_class('numeric')
        s.prog = Gtk.ProgressBar(
            show_text=True, hexpand=True, valign=Gtk.Align.CENTER, visible=False, ellipsize=Pango.EllipsizeMode.END
        )
        s.gap = Gtk.Box(hexpand=True)
        s.b_stop = Gtk.Button(label='Cancel', visible=False)
        s.b_stop.connect('clicked', lambda *_: s.stop())
        s.b_go = Gtk.Button(label='Convert', action_name='win.convert')
        s.b_go.add_css_class('suggested-action')
        for x in (s.b_prev, s.l_page, s.b_next, s.prog, s.gap, s.b_stop, s.b_go):
            B.append(x)
        return v

    # ---- state
    def state(s):
        o = s.src is not None
        s.a_auto.set_enabled(o and not s.busy)
        s.a_convert.set_enabled(o and not s.busy)
        s.a_open.set_enabled(not s.busy)
        s.a_setup.set_enabled(not s.busy)
        r = s.result is not None and not s.busy
        s.a_pdf.set_enabled(r)
        s.a_odt.set_enabled(r)
        s.a_pplx.set_enabled(r)
        s.a_record.set_enabled(r)
        s.a_bundle.set_enabled(r)
        s.a_clean.set_enabled(o and not s.busy)
        s.b_exp.set_sensitive(o and not s.busy)
        s.b_chk.set_sensitive(r)
        s.a_double.set_enabled(r)
        s.a_confirm.set_enabled(r)
        s.a_review.set_enabled(r and bool(s.result.notes.get('review')))
        s.stack.set_visible_child_name('work' if o else 'empty')
        s.bar.set_visible(o)
        s.prog.set_visible(s.busy)
        s.gap.set_visible(not s.busy)
        s.b_stop.set_visible(s.busy)
        s.b_stop.set_sensitive(True)
        s.b_go.set_visible(not s.busy)
        s.prefs.set_sensitive(not s.busy)
        if o:
            P = s.shown()
            s.b_prev.set_sensitive(s.page > P[0])
            s.b_next.set_sensitive(s.page < P[-1])
            s.l_page.set_label(f'Page {s.page} of {s.src.n}')

    def shown(s):
        return s.result.numbers if s.result else range(1, s.src.n + 1)

    def tools(s):
        return tuple(t.id for t in TOOLS if s.sw[t.id].get_active())

    def chosen(s):
        priority = (s.auto or {}).get('langs', ())
        return tuple(c for c in dict.fromkeys([*priority, *s.langs]) if s.langs[c].get_active())

    def langtitle(s):
        s.x_lang.set_title(', '.join(n for c, n in LANGS if s.langs[c].get_active()) or 'None chosen')

    def repace(s, w):
        """the slider sets the switches"""
        if s.setting:
            return
        s.setting = True
        T = paced(s.tools(), round(w.get_value()))
        for t in TOOLS:
            s.sw[t.id].set_active(t.id in T)
        s.setting = False
        s.showpace()

    def showpace(s):
        """the slider follows the switches"""
        k = level(s.tools())
        s.setting = True
        if k:
            s.pace.set_value(k)
        s.setting = False
        x = LEVELS[k - 1] if k else None
        s.l_pace.set_label(
            f'{x.name}. {x.summary}' if x else 'A mixed selection of tools. Move the slider to replace it.'
        )

    def touched(s, row, _, t):
        if not s.setting and hasattr(s, 'l_pace') and len(s.sw) == len(TOOLS):
            s.showpace()
        if s.auto is None:
            row.set_subtitle(t.summary)
        elif t.id in s.auto['reasons']:
            row.set_subtitle(
                s.auto['reasons'][t.id][1] if row.get_active() == s.auto['reasons'][t.id][0] else t.summary
            )

    def say(s, t):
        x = Adw.Toast(title=GLib.markup_escape_text(t))
        s.toasts.add_toast(x)

    def error(s, t, h='This did not work'):
        d = Adw.AlertDialog(heading=h, body=t)
        d.add_response('ok', 'Close')
        d.present(s)

    def download_language(s, button, code, row):
        from .packs import install
        button.set_sensitive(False)
        button.set_label('Downloading…')
        def done(result, error):
            if error:
                button.set_sensitive(True)
                button.set_label('Retry download: ' + row.get_title())
                s.error(str(error))
                return
            button.set_visible(False)
            row.set_sensitive(True)
            row.set_active(True)
        s.bg(lambda: install(code), done)

    def bg(s, work, done):
        """run work() in a thread and done(result,error) in the window's own thread"""

        def f():
            try:
                r, e = work(), None
            except BaseException as x:
                r, e = None, x
            GLib.idle_add(lambda: (done(r, e), False)[1])

        threading.Thread(target=f, daemon=True).start()

    # ---- opening
    def filt(s, n, pats):
        f = Gtk.FileFilter(name=n)
        [f.add_suffix(p) for p in pats]
        L = Gio.ListStore.new(Gtk.FileFilter)
        L.append(f)
        return L

    def pick(s):
        d = Gtk.FileDialog(
            title='Open a scan', modal=True, filters=s.filt('Scans (PDF and images)', ['pdf'] + [x[1:] for x in IMAGES])
        )

        def f(d, r):
            try:
                L = d.open_multiple_finish(r)
            except GLib.Error:
                return
            s.open([x.get_path() for x in L])

        d.open_multiple(s, None, f)

    def pick_text(s):
        d = Gtk.FileDialog(
            title='Choose a plain text of the same work', modal=True, filters=s.filt('Plain text', ['txt', 'md'])
        )

        def f(d, r):
            try:
                x = d.open_finish(r)
            except GLib.Error:
                return
            try:
                with open(x.get_path(), encoding='utf8', errors='replace') as f:
                    s.compare = [f.read()]
            except (OSError, TypeError) as e:
                return s.error(str(e))
            s.r_cmp.set_subtitle(x.get_basename())
            s.sw['compare'].set_active(True)

        d.open(s, None, f)

    def pick_model(s, then=None):
        from .model import find

        d = Gtk.FileDialog(title='Choose the folder that holds the model', modal=True)

        def f(d, r):
            try:
                x = d.select_folder_finish(r).get_path()
            except GLib.Error:
                return
            try:
                m = os.path.basename(find(x)[0])
            except ScanError as e:
                return s.error(str(e), 'No model was found in this folder')
            s.model = x
            s.choice = 'by hand'
            keep(model=x, **({'vision': ''} if config().get('vision') else {}))
            s.r_model.set_subtitle(m)
            if then:
                then()

        d.select_folder(s, None, f)

    # ---- models and graphics card
    def resolve(s, device=None):
        """the reading model for the saved choice (a model the user picked, or Automatic); run off the window's thread"""
        from . import chooser, gpu

        on = bool(config().get('gpu'))
        if on and device is None:
            device = gpu.probe()['device']
        return chooser.pick('vision', config().get('vision'), use_gpu=on, device=device)

    def apply_vision(s, p):
        from . import chooser

        if not p['entry']:
            s.model = s.choice = ''
            keep(model='')
            s.r_model.set_subtitle('No verified model installed')
            return
        s.model = chooser.path(p['entry'])
        s.choice = 'automatically' if p['automatic'] else 'by hand'
        keep(model=s.model)
        s.r_model.set_subtitle(p['entry']['label'] + (' (automatic: ' + p['why'] + ')' if p['automatic'] else ''))

    def models(s, *_):
        """every listed model with its download, its test results and its warnings; the graphics-card switch"""
        from . import chooser, gpu, registry, results

        d = Adw.Dialog(title='Models and graphics card', content_width=640, content_height=760)
        v = Adw.ToolbarView()
        v.add_top_bar(Adw.HeaderBar())
        d.set_child(v)
        state = dict(device=None, busy=None, stop=None)

        def show(e):
            a = Adw.Dialog(title='Test results', content_width=560, content_height=520)
            t = Adw.ToolbarView()
            t.add_top_bar(Adw.HeaderBar())
            l = Gtk.Label(label=results.report(e), wrap=True, xalign=0, yalign=0)
            for m in ('top', 'bottom', 'start', 'end'):
                getattr(l, 'set_margin_' + m)(18)
            t.set_content(Gtk.ScrolledWindow(child=l))
            a.set_child(t)
            a.present(d)

        def use(role, id):
            keep(**{role: id})
            if role == 'vision':
                s.bg(lambda: s.resolve(state['device']), lambda r, e: (r and s.apply_vision(r), build()))
            else:
                build()

        def fetch(e, row):
            state['busy'], state['stop'] = e['id'], threading.Event()

            def tick(a, b, n):
                GLib.idle_add(lambda: (row.set_subtitle(f'Downloading {n}: {a * 100 // max(b, 1)} %'), False)[1])

            def done(r, x):
                state['busy'] = None
                if x and not isinstance(x, chooser.Stopped):
                    s.error(str(x), 'The model was not downloaded')
                if config().get('vision') and e['role'] == 'vision':
                    return use('vision', config()['vision'])
                build()

            s.bg(lambda: chooser.download(e, progress=tick, cancel=state['stop']), done)
            build()

        def drop(e):
            a = Adw.AlertDialog(heading='Delete ' + e['label'] + '?', body='Its files are removed from this computer. You can download it again.')
            a.add_response('no', 'Keep')
            a.add_response('yes', 'Delete')
            a.set_response_appearance('yes', Adw.ResponseAppearance.DESTRUCTIVE)

            def f(a, r):
                if r == 'yes':
                    chooser.remove(e)
                    if config().get(e['role']) == e['id']:
                        keep(**{e['role']: chooser.AUTO})
                    build()

            a.connect('response', f)
            a.present(d)

        def card(sw, _):
            if state.get('setting'):
                return
            if not sw.get_active():
                keep(gpu=False)
                os.environ['SCANTOTEXT_GPU'] = '0'
                state['device'] = None
                return use('vision', config().get('vision')) if config().get('vision') else build()
            sw.set_sensitive(False)

            def done(r, x):
                sw.set_sensitive(True)
                if x or not r['ok']:
                    state['setting'] = True
                    sw.set_active(False)
                    state['setting'] = False
                    return s.error(str(x) if x else r['message'], 'The graphics card cannot be used')
                keep(gpu=True)
                os.environ['SCANTOTEXT_GPU'] = '1'
                state['device'] = r['device']
                if r['warnings']:
                    s.error('\n'.join(r['warnings']), 'Some models do not fit on this graphics card')
                use('vision', config().get('vision')) if config().get('vision') else build()

            s.bg(chooser.enable_gpu, done)

        def build():
            # the automatic choice verifies files, which can mean hashing gigabytes: never in the window's thread
            draw(None)
            on, dev = bool(config().get('gpu')), state['device']
            s.bg(lambda: {r: chooser.auto(r, use_gpu=on, device=dev) for r, _ in chooser.ROLES}, lambda r, e: r and draw(r))

        def draw(A):
            p = Adw.PreferencesPage()
            on = bool(config().get('gpu'))
            g = Adw.PreferencesGroup(
                title='Graphics card',
                description='Off: models run on the processor. On: a model runs on the graphics card when it fits there, which is several times faster. The card is checked when you switch this on and each time a model is loaded.',
            )
            r = Adw.SwitchRow(title='Use the graphics card', subtitle=(state['device'] or {}).get('label', '') if on else '')
            state['setting'] = True
            r.set_active(on)
            state['setting'] = False
            r.connect('notify::active', card)
            g.add(r)
            p.add(g)
            for role, title in chooser.ROLES:
                want = config().get(role) or ('' if role == 'vision' else chooser.AUTO)
                g = Adw.PreferencesGroup(
                    title=title,
                    description='' if role == 'vision' else 'Used for title lookup and contextual corrections in English.',
                )
                a = A[role] if A else dict(entry=None, suggest=None)
                sub = 'Checking the installed models…' if not A else (a['entry']['label'] + ': ' + a['why']) if a['entry'] else 'No verified model is installed yet. Download one below.'
                if a['suggest']:
                    sub += f'. {a["suggest"]["label"]} would be better here; download it to use it'
                first = Gtk.CheckButton(active=want == chooser.AUTO, valign=Gtk.Align.CENTER, tooltip_text='Let the program choose')
                first.connect('toggled', lambda b, role=role: b.get_active() and use(role, chooser.AUTO))
                r = Adw.ActionRow(title='Automatic', subtitle=sub, activatable_widget=first)
                r.add_prefix(first)
                g.add(r)
                for x in chooser.rows(role, use_gpu=on, device=state['device']):
                    e = x['entry']
                    sub = f'{x["tag"]}. {x["size"]}. Licence: {x["licence"]}.' + ''.join(' ' + w for w in x['warnings'])
                    r = Adw.ActionRow(title=x['label'], subtitle='Downloading…' if state['busy'] == x['id'] else sub)
                    r.set_subtitle_lines(4)
                    if x['installed']:
                        b = Gtk.CheckButton(group=first, active=want == x['id'], valign=Gtk.Align.CENTER, tooltip_text='Use this model')
                        b.connect('toggled', lambda b, role=role, id=x['id']: b.get_active() and use(role, id))
                        r.add_prefix(b)
                    b = Gtk.Button(label='Test results', valign=Gtk.Align.CENTER, tooltip_text='What was measured for this model')
                    b.connect('clicked', lambda _, e=e: show(e))
                    r.add_suffix(b)
                    if state['busy'] == x['id']:
                        b = Gtk.Button(label='Stop', valign=Gtk.Align.CENTER)
                        b.connect('clicked', lambda *_: state['stop'].set())
                    elif x['installed']:
                        b = Gtk.Button(icon_name='user-trash-symbolic', valign=Gtk.Align.CENTER, tooltip_text='Delete this model')
                        b.connect('clicked', lambda _, e=e: drop(e))
                    else:
                        b = Gtk.Button(label='Download', valign=Gtk.Align.CENTER, sensitive=not state['busy'], tooltip_text='Download ' + x['size'])
                        b.connect('clicked', lambda _, e=e, r=r: fetch(e, r))
                    r.add_suffix(b)
                    g.add(r)
                p.add(g)
            v.set_content(p)

        build()
        if config().get('gpu'):
            s.bg(gpu.probe, lambda r, e: r and r['ok'] and (state.update(device=r['device']), build()))
        d.connect('closed', lambda *_: state['stop'] and state['stop'].set())
        d.present(s)

    def browse(s, url):
        """open an address in the web browser"""

        def f(l, r):
            try:
                l.launch_finish(r)
            except GLib.Error:
                s.get_clipboard().set(url)
                s.error(
                    'The address was copied. Paste it into your web browser:\n\n' + url,
                    'The browser could not be opened',
                )

        Gtk.UriLauncher.new(url).launch(s, None, f)

    def setup(s, then=None):
        """where to get the model and how to point the program at it; shown once at the first start"""
        from .model import ABOUT, FILES, PAGE, engine

        d = Adw.Dialog(title='Download local models?', content_width=600, content_height=720)
        v = Adw.ToolbarView()
        v.add_top_bar(Adw.HeaderBar())
        d.set_child(v)
        p = Adw.PreferencesPage()
        v.set_content(p)
        s.setupd = d

        def text(g, t):
            l = Gtk.Label(label=t, wrap=True, xalign=0, margin_bottom=6)
            g.add(l)
            return l

        from .context import model_file
        from .model import EXTRA, install_qwen

        g = Adw.PreferencesGroup(title='Optional: Qwen3 for book lookup and text suggestions')
        p.add(g)
        present = bool(model_file(s.model))
        toggle = Gtk.CheckButton(label='Set up Qwen3 (1.84 GB)')
        g.add(toggle)
        status = text(
            g,
            ('Qwen3 is available. ' if present else '')
            + 'Qwen3 can identify titles without the image reader. Internet lookup still requires permission for each PDF.',
        )
        row = Adw.ActionRow(title='Qwen3-1.7B', subtitle='Download in your browser, then choose the GGUF file.')
        row.set_visible(False)
        toggle.connect('toggled', lambda b: row.set_visible(b.get_active()))
        download = Gtk.Button(label='Download', valign=Gtk.Align.CENTER)
        download.connect('clicked', lambda *_: s.browse(EXTRA['url']))
        choose = Gtk.Button(label='Install file', valign=Gtk.Align.CENTER)

        def selected(dialog, result):
            try:
                path = dialog.open_finish(result).get_path()
            except GLib.Error:
                return
            if not path:
                return s.error('Choose a local file.')
            choose.set_sensitive(False)
            status.set_text('Copying and verifying Qwen3…')

            def done(value, err):
                choose.set_sensitive(True)
                status.set_text(str(err) if err else 'Qwen3 installed. Internet lookup remains optional.')

            s.bg(lambda: install_qwen(path), done)

        def pick(*_):
            dialog = Gtk.FileDialog(title='Choose Qwen3 GGUF', modal=True, filters=s.filt('GGUF', ['gguf']))
            dialog.open(s, None, selected)

        choose.connect('clicked', pick)
        row.add_suffix(download)
        row.add_suffix(choose)
        g.add(row)
        g = Adw.PreferencesGroup(title='Optional: GLM-OCR for reading page images')
        p.add(g)
        text(g, ABOUT)
        if not engine():
            text(
                g,
                'This installation lacks the program that runs models (llama-server from llama.cpp). '
                + (
                    'Install llama.cpp, for example with Homebrew (brew install llama.cpp), then run the installer of this program again.'
                    if sys.platform == 'darwin'
                    else 'Run ./install.sh --fetch-model in the source folder: it fetches that program and the model.'
                ),
            )
        g = Adw.PreferencesGroup(
            title='Step 1: Download the reader and picture file',
            description='Only GLM-OCR needs these two files. Each button opens your browser.',
        )
        p.add(g)
        for k in FILES:
            r = Adw.ActionRow(title=k['what'], subtitle=f'{k["name"]}, {k["mb"]} MB')
            b = Gtk.Button(
                label='Download', valign=Gtk.Align.CENTER, tooltip_text='Download ' + k['name'] + ' in the web browser'
            )
            b.connect('clicked', lambda _, u=k['url']: s.browse(u))
            r.add_suffix(b)
            g.add(r)
        r = Adw.ActionRow(title='About this model', subtitle='Its page on Hugging Face')
        b = Gtk.Button(label='Open', valign=Gtk.Align.CENTER, tooltip_text='Open the model page in the web browser')
        b.connect('clicked', lambda *_: s.browse(PAGE))
        r.add_suffix(b)
        g.add(r)
        g = Adw.PreferencesGroup(title='Step 2: Put them in one folder')
        p.add(g)
        text(
            g,
            'When both downloads have finished, make a new folder, for example "Scan model" in your home folder, and move the model files into it. Keep their names. You may add Qwen3 here.',
        )
        g = Adw.PreferencesGroup(
            title='Step 3: Show the program the folder',
            description='Press "Choose folder", click the folder that holds the model files, and confirm. Choose the folder itself, not a file in it. The files stay where they are, so do not move or delete the folder afterwards.',
        )
        p.add(g)
        r = Adw.ActionRow(title='Model in use', subtitle=(os.path.basename(s.model) if s.model else 'None'))
        r.set_use_markup(False)
        r.set_subtitle_lines(2)
        b = Gtk.Button(label='Choose folder', valign=Gtk.Align.CENTER)
        b.add_css_class('suggested-action')
        r.add_suffix(b)
        g.add(r)

        def ready():
            d.close()
            if then:
                then()
            else:
                s.say('The model is set up. Switch on "Confirm with a local model", or use the Check menu')

        b.connect('clicked', lambda *_: s.pick_model(ready))
        g = Adw.PreferencesGroup()
        p.add(g)
        text(g, 'You can come back to this page at any time: main menu, "Set up a local model".').add_css_class(
            'dim-label'
        )
        B = Gtk.Box(halign=Gtk.Align.END, margin_top=8, margin_bottom=8, margin_end=12)
        b = Gtk.Button(label='Close' if s.model else 'Not now')
        b.connect('clicked', lambda *_: d.close())
        B.append(b)
        v.add_bottom_bar(B)
        d.connect('closed', lambda *_: keep(setup=True))
        d.present(s)

    def lines(s):
        return (60, 200, 0)[s.r_lines.get_selected()]

    def open(s, paths):
        paths = [p for p in paths if p]
        if not paths or s.busy:
            return
        try:
            n = Source(paths)
        except ScanError as e:
            return s.error(str(e), 'The scan could not be opened')
        if s.src:
            s.src.close()
        s.src = n
        s.lookup.set_active(False)
        s.lookup.set_visible(n.kind == 'pdf')
        s.book.set_text('')
        s.result = None
        s.auto = None
        s.page = 1
        s.r_scan.set_title(n.name)
        s.r_scan.set_subtitle(f'{n.n} page{"s" if n.n!=1 else ""}')
        s.title.set_subtitle(n.name)
        s.l_note.set_visible(False)
        s.ts.set_visible_child_name('none')
        for t in TOOLS:
            s.sw[t.id].set_subtitle(t.summary)
        s.state()
        s.show()

    def show(s):
        s.gen += 1
        g = s.gen
        p = s.page
        src = s.src

        def d(r, e):
            if g != s.gen:
                return
            if r is not None:
                s.pic.set_paintable(texture(r))

        s.bg(lambda: src.render(p, 110, gray=False), d)
        if s.result:
            from .export import page_text

            i = s.result.numbers.index(p)
            t = page_text(s.result.pages[i], s.textok) or (
                'This page could not be read: ' + s.result.errors[p]
                if p in s.result.errors
                else '[No text recognised on this page of the scan]'
            )
            s.tv.get_buffer().set_text(t)
            s.ts.set_visible_child_name('text')
        s.state()

    def go(s, d):
        P = list(s.shown())
        i = P.index(s.page) + d
        if 0 <= i < len(P):
            s.page = P[i]
            s.show()

    # ---- work
    def start(s, t):
        s.busy = True
        s.cancel = threading.Event()
        s.prog.set_fraction(0)
        s.prog.set_text(t)
        s.state()

    def stop(s):
        s.cancel.set()
        s.b_stop.set_sensitive(False)
        s.prog.set_text('Stopping')

    def tick(s, d, n, t):
        GLib.idle_add(
            lambda: (
                (s.prog.set_fraction(d / max(1, n)), s.prog.set_text(f'{t} ({d} of {n})'), False)[2]
                if not s.cancel.is_set()
                else False
            )
        )

    def choose(s):
        try:
            P = parse_pages(s.r_pages.get_text(), s.src.n)
        except ScanError as e:
            return s.error(str(e))
        from .auto import choose

        s.start('Looking at sample pages')
        c = s.cancel
        src = s.src

        def d(r, e):
            s.busy = False
            s.state()
            if e:
                if not c.is_set():
                    s.error(str(e))
                return
            s.apply(r)

        limit = s.r_workers.get_selected()
        s.bg(lambda: choose(src, P, s.tick, c, bool(s.compare), model=bool(s.model), worker_limit=limit), d)

    def apply(s, r):
        s.auto = r
        for c, _ in LANGS:
            s.langs[c].set_active(c in r['langs'])
        s.setting = True
        try:
            for t in TOOLS:
                s.sw[t.id].set_active(t.id in r['tools'])
                s.sw[t.id].set_subtitle(r['reasons'][t.id][1])
        finally:
            s.setting = False
        s.showpace()
        s.l_note.set_label('\n'.join(r['notes']))
        s.l_note.set_visible(bool(r['notes']))
        if r.get('language_warning'):
            s.error(r['language_warning'], 'Check the selected languages')
        else:
            s.say(f'{len(r["tools"])} tools chosen. The reasons stand under each tool.')

    def convert(s):
        from .pipeline import Options, convert, check

        try:
            o = Options(
                s.tools(),
                s.chosen(),
                tuple(parse_pages(s.r_pages.get_text(), s.src.n)),
                tuple(s.compare),
                workers=s.r_workers.get_selected(),
                model=s.model,
                text_model=config().get('text') or 'auto',
                model_choice=s.choice,
                lines=s.lines(),
                lookup=s.lookup.get_active(),
                book=s.book.get_text(),
            )
            check(o)
        except ScanError as e:
            return s.error(str(e))
        s.opt = o
        s.textok = 'hyphens' in o.tools
        s.start('Starting')
        c = s.cancel
        src = s.src

        def d(r, e):
            s.busy = False
            if e:
                s.state()
                return s.say('Conversion cancelled') if c.is_set() else s.error(str(e))
            s.result = r
            s.page = s.page if s.page in r.numbers else r.numbers[0]
            s.show()
            n = r.notes
            t = f'{len(r.pages)} page{"s" if len(r.pages)!=1 else ""}, {n["words"]} words'
            if n['letters']:
                t += f', {n["letters"]} words corrected'
            if n['stats'].get('texts_unused'):
                t += '. The other text did not match'
            if n.get('lookup'):
                t += '. Step 0: ' + n['lookup']
            if n.get('blank'):
                t += f'. Likely blank (kept): {len(n["blank"])}'
            if n.get('contrast'):
                t += f'. Contrast checked: {len(n["contrast"])}'
            k = len(n.get('review', []))
            fx = len(n.get('recheck', {}).get('fixed', ())) + len(n.get('model', {}).get('fixed', ()))
            if fx:
                t += f', {fx} mended in the double-check'
            if k:
                t += f', {k} to review'
            if r.errors:
                s.error('These pages could not be read: ' + ', '.join(map(str, r.errors)))
            if n['check']:
                from .report import warnings_for
                s.l_note.set_label('\n'.join(warnings_for(n)))
                s.l_note.set_visible(True)
            if n.get('recheck', {}).get('stopped'):
                t += '. The double-check was stopped; the text is complete'
            if n.get('model'):
                s.report()
            else:
                s.say(t)
            s.tell('Conversion finished', t)

        s.bg(lambda: convert(src, o, s.tick, c), d)

    def tell(s, h, t):
        if not s.is_active():
            m = Gio.Notification.new(h)
            m.set_body(t)
            s.get_application().send_notification('done', m)

    def after(s, work, text, done):
        s.start(text)
        c = s.cancel

        def d(r, e):
            s.busy = False
            s.show()
            if e:
                return s.say('Check cancelled. Corrections made so far are kept') if c.is_set() else s.error(str(e))
            done(r)

        s.bg(lambda: work(c), d)

    def double(s):
        from .pipeline import recheck

        r = s.result

        def done(n):
            if n['stopped']:
                return s.say('Check cancelled. Corrections made so far are kept')
            k = len(r.notes['review'])
            t = f'Corrected: {len(n["fixed"])}. To review: {k}'
            s.say(t)
            s.tell('Double-check finished', t)
            if n['failed']:
                s.error('These pages could not be checked: ' + ', '.join(map(str, n['failed'])))

        s.after(lambda c: recheck(s.src, r, s.opt, s.tick, c), 'Double-checking', done)

    def confirm(s):
        from .model import confirm, engine

        if not s.model:
            return s.setup(s.confirm)
        if not engine():
            return s.error('The program that runs local models (llama-server from llama.cpp) is not installed.')
        r = s.result
        o = s.opt
        n = s.lines()
        s.after(
            lambda c: confirm(s.src, r, o.langs, s.model, n, 'oldspelling' in o.tools, s.tick, c, o.maxtemp,
                              text_model=config().get('text') or 'auto', choice=s.choice),
            'Loading the model',
            lambda m: (s.report(), s.tell('Check finished', s.words())),
        )

    def words(s):
        from .model import sentence

        return sentence(s.result.notes['model'])

    def report(s):
        k = len(s.result.notes['review'])
        d = Adw.AlertDialog(
            heading='The check was stopped' if s.result.notes['model'].get('stopped') else 'Checked by the local model',
            body=s.words()
            + (f'\n\n{k} words are open for review.' if k else '\n\nNo words are open for review.')
            + '\n\nThis is agreement between two readings. Either of them can be wrong.',
        )
        d.add_response('ok', 'Close')
        if k:
            d.add_response('rev', 'Review')
            d.set_response_appearance('rev', Adw.ResponseAppearance.SUGGESTED)
            d.connect('response', lambda d, x: x == 'rev' and s.review())
        d.present(s)

    def review(s):
        """one open word at a time: its place in the scan, the text, and a field for what is printed"""
        from .model import entry

        V = s.result.notes['review']
        d = Adw.Dialog(title='Review doubtful words', content_width=620, content_height=440)
        v = Adw.ToolbarView()
        v.add_top_bar(Adw.HeaderBar())
        d.set_child(v)
        B = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            margin_top=12,
            margin_bottom=18,
            margin_start=18,
            margin_end=18,
        )
        v.set_content(B)
        pos = Gtk.Label(xalign=0)
        pos.add_css_class('dim-label')
        pic = Gtk.Picture(
            content_fit=Gtk.ContentFit.SCALE_DOWN,
            can_shrink=True,
            vexpand=True,
            alternative_text='The word in the scan',
        )
        pic.set_size_request(280, 120)
        why = Gtk.Label(xalign=0, wrap=True)
        g = Adw.PreferencesGroup()
        now = Adw.ActionRow(title='In the text')
        now.add_css_class('property')
        now.set_use_markup(False)
        e = Adw.EntryRow(title='As printed')
        g.add(now)
        g.add(e)
        C = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        skip = Gtk.Button(label='Later')
        kp = Gtk.Button(label='Keep')
        ch = Gtk.Button(label='Change')
        ch.add_css_class('suggested-action')
        [C.append(x) for x in (skip, kp, ch)]
        [B.append(x) for x in (pos, pic, why, g, C)]
        st = dict(i=0, gen=0, n=0)
        src = s.src

        def show():
            if st['i'] >= len(V):
                return d.close()
            x = V[st['i']]
            st['gen'] += 1
            q = st['gen']
            w = x['word']
            pos.set_label(f'Page {x["page"]}, {st["i"]+1} of {len(V)}')
            now.set_subtitle(w[0])
            t, y = entry(x)
            e.set_text(t)
            why.set_label(y)
            pic.set_paintable(None)

            def job():
                from PIL import Image, ImageDraw

                if st.get('p') != x['page']:
                    st['im'] = src.render(x['page'], 400)
                    st['p'] = x['page']
                a = st['im']
                x0, y0, x1, y1 = [int(k) for k in w[2:6]]
                h = max(30, y1 - y0)
                X0, Y0 = max(0, x0 - 9 * h), max(0, y0 - 2 * h)
                im = Image.fromarray(a[Y0 : y1 + 2 * h, X0 : x1 + 9 * h]).convert('RGB')
                ImageDraw.Draw(im).rectangle(
                    (x0 - X0 - 8, y0 - Y0 - 8, x1 - X0 + 8, y1 - Y0 + 8), outline=(28, 113, 216), width=4
                )
                return im

            s.bg(job, lambda im, er: pic.set_paintable(texture(im)) if im is not None and q == st['gen'] else None)
            e.grab_focus()

        def change(*_):
            t = ' '.join(e.get_text().split())
            if not t:
                return e.add_css_class('error')
            e.remove_css_class('error')
            x = V.pop(st['i'])
            if t != x['word'][0]:
                x['word'][0] = t
                st['n'] += 1
            show()

        def closed(*_):
            s.show()
            s.say(f'Changed: {st["n"]}. Left to review: {len(V)}')

        ch.connect('clicked', change)
        e.connect('entry-activated', change)
        kp.connect('clicked', lambda *_: (V.pop(st['i']), show()))
        skip.connect('clicked', lambda *_: (st.update(i=st['i'] + 1), show()))
        d.connect('closed', closed)
        s.rev = (d, e, ch)
        show()
        d.present(s)

    def report_issue(s, bad):
        from .report import issue

        url = issue(bad, s.result, getattr(s, 'opt', None))
        d = Adw.AlertDialog(
            heading='Review a public GitHub issue?',
            body='GitHub receives the app version and basic run settings, not your files or text. Review the draft in your browser before submitting it publicly.',
        )
        d.add_response('cancel', 'Cancel')
        d.add_response('open', 'Open draft')
        d.connect('response', lambda _, choice: s.browse(url) if choice == 'open' else None)
        d.present(s)

    def write(s, path):
        from .report import save

        save(s.result, s.src, s.opt, path)

    def save(s, ext):
        d = Gtk.FileDialog(
            title='Export',
            modal=True,
            initial_name=s.src.name + ' text' + ext,
            filters=s.filt(
                {'.pdf': 'PDF document', '.odt': 'OpenDocument text', '.md': 'Markdown', '.zip': 'ZIP archive'}[ext],
                [ext[1:]],
            ),
        )

        def f(d, r):
            try:
                x = d.save_finish(r)
            except GLib.Error:
                return
            p = x.get_path() if x else None
            if not p:
                return s.error('This place cannot be written to.')
            if not p.lower().endswith(ext):
                p += ext

            def g(r, e):
                if e:
                    return s.error(str(e), 'The file was not saved')
                warnings = s.result.notes.get('pdf_warnings') if ext in ('.pdf', '.zip') else None
                if warnings:
                    return s.error('\n'.join(warnings[:5]), 'Saved with PDF warnings')
                s.say('Saved ' + os.path.basename(p))

            s.bg(lambda: s.write(p), g)

        d.save(s, None, f)

    # ---- pictures only
    def clean(s):
        from . import clean as C

        try:
            P = parse_pages(s.r_pages.get_text(), s.src.n)
        except ScanError as e:
            return s.error(str(e))
        d = Adw.AlertDialog(heading=C.TITLE, body=C.ABOUT)
        g = Adw.PreferencesGroup()
        c = Adw.ComboRow(title='Colours', model=Gtk.StringList.new([x[1] for x in C.COLOURS]))
        c.set_subtitle_lines(0)
        c.connect('notify::selected', lambda *_: c.set_subtitle(C.COLOURS[c.get_selected()][2]))
        c.set_subtitle(C.COLOURS[0][2])
        t = Adw.SwitchRow(title='Straighten pages', active=True)
        g.add(c)
        g.add(t)
        d.set_extra_child(g)
        d.add_response('no', 'Cancel')
        d.add_response('go', 'Save')
        d.set_response_appearance('go', Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response('go')
        d.set_close_response('no')

        def f(_, r):
            if r == 'go':
                s.cleanto(P, C.COLOURS[c.get_selected()][0], t.get_active())

        d.connect('response', f)
        d.present(s)

    def cleanto(s, P, colour, level):
        d = Gtk.FileDialog(
            title='Save the clean copy',
            modal=True,
            initial_name=s.src.name + ' clean.pdf',
            filters=s.filt('PDF document', ['pdf']),
        )

        def f(d, r):
            try:
                x = d.save_finish(r)
            except GLib.Error:
                return
            p = x.get_path() if x else None
            if not p:
                return s.error('This place cannot be written to.')
            s.cleaned(p if p.lower().endswith('.pdf') else p + '.pdf', P, colour, level)

        d.save(s, None, f)

    def cleaned(s, path, P, colour, level):
        from .clean import save

        if any(os.path.exists(p) and os.path.exists(path) and os.path.samefile(p, path) for p in s.src.paths):
            return s.error('Choose another name: the scan itself is never changed.')
        s.start('Starting')
        c = s.cancel
        src = s.src

        def done(r, e):
            s.busy = False
            s.state()
            if e:
                return (
                    s.say('Cancelled. Nothing was saved') if c.is_set() else s.error(str(e), 'The file was not saved')
                )
            if r:
                s.error('These pages could not be read and are left out: ' + ', '.join(map(str, r)))
            s.say('Saved ' + os.path.basename(path))
            s.tell('Clean copy finished', os.path.basename(path))

        limit = s.r_workers.get_selected()
        s.bg(lambda: save(src, path, P, colour, level, progress=s.tick, cancel=c, workers=limit), done)

    # ---- Perplexity
    def perplexity(s):
        """scan and text for a check by Perplexity; the explanation can be switched off"""
        from . import perplexity as X

        if config().get('perplexity'):
            return s.handover()
        d = Adw.Dialog(title=X.TITLE, content_width=600, content_height=640)
        v = Adw.ToolbarView()
        v.add_top_bar(Adw.HeaderBar())
        d.set_child(v)
        b = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            margin_top=6,
            margin_bottom=12,
            margin_start=18,
            margin_end=18,
        )
        v.set_content(b)
        l = Gtk.Label(label=X.COST, wrap=True, xalign=0)
        l.add_css_class('heading')
        b.append(l)
        b.append(Gtk.Label(label=X.SENT, wrap=True, xalign=0))
        h = Gtk.Box(spacing=12)
        l = Gtk.Label(label='Prompt for the chat', xalign=0, hexpand=True)
        l.add_css_class('heading')
        h.append(l)
        cp = Gtk.Button(label='Copy', tooltip_text='Copy the prompt')
        h.append(cp)
        b.append(h)
        t = Gtk.TextView(
            editable=False,
            monospace=True,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            top_margin=10,
            bottom_margin=10,
            left_margin=10,
            right_margin=10,
        )
        t.get_buffer().set_text(X.PROMPT)
        t.update_property([Gtk.AccessibleProperty.LABEL], ['Prompt for the chat'])
        b.append(Gtk.ScrolledWindow(child=t, vexpand=True, has_frame=True, min_content_height=120))
        b.append(
            Gtk.Label(
                label='Next you choose where to save the files. Then the folder and Perplexity open: attach the files, paste the prompt and send.',
                wrap=True,
                xalign=0,
            )
        )
        no = Gtk.CheckButton(label=X.AGAIN)
        b.append(no)
        B = Gtk.Box(halign=Gtk.Align.END, spacing=8, margin_top=8, margin_bottom=8, margin_end=12)
        c = Gtk.Button(label='Cancel')
        c.connect('clicked', lambda *_: d.close())
        go = Gtk.Button(label='Save files and open Perplexity')
        go.add_css_class('suggested-action')
        B.append(c)
        B.append(go)
        v.add_bottom_bar(B)

        def copy(*_):
            s.get_clipboard().set(X.PROMPT)
            cp.set_label('Copied')

        def start(*_):
            if no.get_active():
                keep(perplexity=True)
            d.close()
            s.handover()

        cp.connect('clicked', copy)
        go.connect('clicked', start)
        s.pplx = (d, cp, no, go)
        d.present(s)

    def handover(s):
        from . import perplexity as X

        r, src, join = s.result, s.src, s.textok

        def f(d, a):
            try:
                x = d.select_folder_finish(a).get_path()
            except GLib.Error:
                return
            if not x:
                return s.error('This place cannot be written to.')

            def g(P, e):
                if e:
                    return s.error(str(e), 'The files were not saved')
                s.get_clipboard().set(X.PROMPT)
                w = X.large(P)
                if w:
                    return s.error(w, 'The files were saved, but one is too large')
                s.launch(P)

            s.say('Saving the files for Perplexity')
            s.bg(lambda: X.files(r, src, join, x), g)

        Gtk.FileDialog(title='Choose where to save the files for Perplexity', modal=True).select_folder(s, None, f)

    def launch(s, P):
        """the folder with the files, then the installed app or, without one, the web page"""
        from . import perplexity as X

        def told(where):
            t = Adw.Toast(title=f'Files saved, prompt copied. Attach the files in {where}, paste and send', timeout=15)
            if config().get('perplexity'):
                t.set_button_label('Show notice')
                t.connect('button-clicked', lambda *_: (keep(perplexity=False), s.perplexity()))
            s.toasts.add_toast(t)

        def web():
            s.browse(X.WEB)
            told('your browser')

        def app(*_):
            if sys.platform == 'darwin':
                import subprocess

                ok = subprocess.run(['open', '-a', 'Perplexity'], capture_output=True).returncode == 0
                return told('the Perplexity app') if ok else web()
            if not handler(X.APP):
                return web()

            def f(l, r):
                try:
                    l.launch_finish(r)
                except GLib.Error:
                    return web()
                told('the Perplexity app')

            Gtk.UriLauncher.new(X.APP + '://').launch(s, None, f)

        Gtk.FileLauncher.new(Gio.File.new_for_path(P[0])).open_containing_folder(s, None, app)

    # ---- dialogs
    def helppage(s):
        d = Adw.PreferencesDialog(title='Help', search_enabled=True, content_width=680, content_height=680)
        p = Adw.PreferencesPage(title='Tools', icon_name='applications-utilities-symbolic', name='tools')
        d.add(p)
        for grp, de in GROUPS:
            g = Adw.PreferencesGroup(title=grp, description=de)
            p.add(g)
            for t in TOOLS:
                if t.group == grp:
                    r = Adw.ExpanderRow(title=t.name, subtitle=t.summary)
                    g.add(r)
                    for a, b in (('What it does', t.does), ('Best for', t.best), ('When it helps little', t.avoid)):
                        x = Adw.ActionRow(title=a, subtitle=GLib.markup_escape_text(b))
                        x.add_css_class('property')
                        x.set_subtitle_selectable(True)
                        r.add_row(x)
        p = Adw.PreferencesPage(title='Using the program', icon_name='help-browser-symbolic', name='use')
        d.add(p)
        for a, b in HELP:
            g = Adw.PreferencesGroup(title=a)
            l = Gtk.Label(label=b, wrap=True, xalign=0, selectable=True, can_focus=False)
            g.add(l)
            p.add(g)
        return d

    def help(s):
        s.helppage().present(s)

    def about(s):
        Adw.AboutDialog(
            application_name=NAME,
            application_icon=APP_ID,
            version=__version__,
            license_type=Gtk.License.MIT_X11,
            comments='Turns scanned books and articles into readable text. Reading is done by Tesseract; local models run in llama.cpp.',
            copyright='Third-party parts keep their own licences.',
        ).present(s)

    def closing(s, *_):
        if s.busy:
            s.cancel.set()
        return False


class App(Adw.Application):
    def __init__(s):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(s):
        Adw.Application.do_startup(s)
        if sys.platform == 'darwin':  # drawn without OpenGL, the tops of letters were cut off between two pixels
            t = Gtk.Settings.get_default()
            t.set_property('gtk-font-rendering', Gtk.FontRendering.MANUAL)
            t.set_property('gtk-hint-font-metrics', True)
        c = Gtk.CssProvider()
        c.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), c, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        a = Gio.SimpleAction.new('quit', None)
        a.connect('activate', lambda *_: s.quit())
        s.add_action(a)
        s.set_accels_for_action('app.quit', ['<Control>q'])

    def win(s):
        return s.get_active_window() or Window(s)

    def do_activate(s):
        new = s.get_active_window() is None
        w = s.win()
        w.present()
        if new and not w.model and not config().get('setup'):
            w.setup()

    def do_open(s, files, n, hint):
        w = s.win()
        w.present()
        w.open([f.get_path() for f in files])


def main():
    GLib.set_application_name(NAME)
    return App().run(sys.argv)


if __name__ == '__main__':
    sys.exit(main())
