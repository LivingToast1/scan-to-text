import itertools, os, threading, unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from scantotext import auto, cli, pipeline, tools


def sample(**kwargs):
    data = dict(
        page=1, words=300, angle=0, conf=90, margin=0, foot=0, small=8, ruled=0, mark=False,
        old=0, lang={l: (90 if l == 'eng' else 0) for l in auto.FW}, greek=0, poly=0,
        hyph=0, two=False, missed=0, native=300, stored=0,
    )
    return dict(data, **kwargs)


class Selection(unittest.TestCase):
    def test_hebrew_marks_and_noise(self):
        tokens = ['שָׁלוֹם', '\u200fבָּרָא\u200e', 'אֵת', 'שָׁלוֹם']
        self.assertEqual(auto.hebrew_words([[w, 88] for w in tokens]), (4, False))
        self.assertEqual(auto.hebrew_words([['שלום', 92]]), (0, True))
        self.assertEqual(auto.hebrew_words([['שלום', 91]] * 6), (0, True))
        self.assertEqual(auto.hebrew_words([[w, 20] for w in tokens]), (0, False))
        self.assertEqual(auto.hebrew_words([[w, 95] for w in ('א', '־', 'abאב', 'λόγος', '123')]), (0, False))

    def test_hebrew_choice_and_mixed_pages(self):
        short = sample(words=9, hebrew=7, lang={l: 0 for l in auto.FW})
        chosen = auto.decide([short])
        self.assertEqual(chosen['langs'], ['heb'])
        self.assertFalse({'letters', 'doublecheck'} & set(chosen['tools']))
        self.assertEqual(auto.decide([sample(), short])['langs'], ['eng', 'heb'])
        self.assertEqual(auto.decide([sample(hebrew=9)])['langs'], ['eng', 'heb'])
        mixed = auto.decide([sample(hebrew=9)], installed=('eng',))
        self.assertEqual(mixed['langs'], ['eng'])
        self.assertIn('heb', mixed['language_warning'])
        weak = auto.decide([sample(hebrew_hint=True)])
        self.assertEqual(weak['langs'], ['eng'])
        self.assertIn('Hebrew', ' '.join(weak['notes']))

    def test_english_in_is_not_latin(self):
        page = sample(words=60, lang={'eng': 16, 'lat': 8}, shared_in=8)
        self.assertEqual(auto.decide([page])['langs'], ['eng'])
        page['lang']['lat'] += 6
        self.assertEqual(auto.decide([page])['langs'], ['eng', 'lat'])

    def test_hebrew_sampling_and_empty_first_read(self):
        src = Mock()
        src.render.return_value = np.arange(300 * 400, dtype=np.uint8).reshape(300, 400)
        src.words.return_value = 0
        src.native.return_value = 400
        line = [[w, 90, i * 40, 20, i * 40 + 30, 40] for i, w in enumerate(['שלום', 'לכם', 'היום'])]
        rows = [((1, 1, 1), line)]
        with (
            patch.object(pipeline, 'S', src),
            patch.object(pipeline, 'O', pipeline.Options(langs=('eng', 'heb'), maxtemp=78)),
            patch.object(pipeline, 'upright', side_effect=lambda a, *args: a),
            patch('scantotext.engine.ocrlib.page', side_effect=[[('body', rows)], []]) as page,
            patch('scantotext.engine.ocrlib.tess', return_value=rows) as retry,
        ):
            self.assertEqual(auto.sample(1)['hebrew'], 3)
            self.assertEqual(page.call_args.args[1], 'eng+heb')
            retry.assert_not_called()
            self.assertEqual(auto.sample(1)['hebrew'], 3)
            retry.assert_called_once()
            self.assertEqual(retry.call_args.args[1], 'heb')

    def test_every_slider_combination(self):
        others = set(tools.BY) - tools.PACE
        expected = {frozenset(l.tools): i for i, l in enumerate(tools.LEVELS, 1)}
        for mask in itertools.product((False, True), repeat=len(tools.PACE)):
            on = frozenset(itertools.compress(sorted(tools.PACE), mask))
            self.assertEqual(tools.level(on | others), expected.get(on, 0))
            for i, level in enumerate(tools.LEVELS, 1):
                result = tools.paced(on | others, i)
                self.assertEqual(set(result), set(level.tools) | others)
                self.assertEqual(tools.level(result), i)
        for invalid in (0, 6):
            with self.assertRaises(ValueError):
                tools.paced([], invalid)

    def test_all_tool_reasons(self):
        rows = [
            sample(angle=-0.4, native=400, mark=True, old=5, margin=5, foot=2, missed=3),
            sample(two=True, native=400),
            sample(ruled=4),
        ]
        r = auto.decide(rows, compare=True, model=True)
        self.assertEqual(r['tools'], list(tools.BY))
        for result in [r, auto.decide([]), auto.decide([sample()])]:
            self.assertEqual(set(result['reasons']), set(tools.BY))
            for key, (enabled, reason) in result['reasons'].items():
                self.assertEqual(enabled, key in result['tools'])
                self.assertTrue(reason)

    def test_language_exclusions(self):
        for page in (sample(conf=35, hebn=.8, heb=80), sample(greek=200, poly=30)):
            self.assertNotIn('doublecheck', auto.decide([page])['tools'])
        self.assertIn('doublecheck', auto.decide([sample(greek=10)])['tools'])
        self.assertNotIn('confirm', auto.decide([sample()], model='slow')['tools'])

    def test_sampling_limits_and_language_refresh(self):
        src = Mock(n=90)
        src.render.return_value = np.zeros((40, 40), dtype=np.uint8)
        with (
            patch.dict(os.environ, SCANTOTEXT_THREADS='1'),
            patch.object(pipeline, 'S'), patch.object(pipeline, 'O'),
            patch.object(auto, 'Pool', wraps=pipeline.Pool) as pool,
            patch.object(auto, 'languages', side_effect=[{'eng'}, {'lat'}]) as discover,
            patch.object(pipeline, 'cool') as cool,
        ):
            for limit, lang in [(78, 'eng'), (0, 'lat')]:
                r = auto.choose(src, worker_limit=2, maxtemp=limit)
                self.assertEqual(pool.call_args.args[2], 2)
                self.assertEqual(r['langs'], [lang])
                self.assertEqual(len(r['samples']), 8)
                self.assertEqual([call.args for call in cool.call_args_list], [(limit,)] * 8)
                cool.reset_mock()
            stop = threading.Event()
            stop.set()
            with self.assertRaises(pipeline.Cancelled):
                auto.choose(src, cancel=stop)
            self.assertEqual(discover.call_count, 2)

    def test_missing_language_data(self):
        with patch.object(auto, 'languages', return_value={'eng'}), patch.object(auto, 'Pool') as pool:
            pool.return_value.run.return_value = [sample(greek=200, poly=30)]
            mixed = auto.choose(SimpleNamespace(n=1))
            self.assertEqual(mixed['langs'], ['eng'])
            self.assertIn('grc', mixed['language_warning'])
            self.assertFalse(mixed['needs_language'])
            pool.return_value.run.return_value = [sample(lang={'eng': 0, 'lat': 70})]
            unavailable = auto.choose(SimpleNamespace(n=1))
            self.assertEqual(unavailable['langs'], ['eng'])
            self.assertIn('lat', unavailable['language_warning'])
            self.assertTrue(unavailable['needs_language'])
            self.assertNotIn('letters', unavailable['tools'])
        with (
            patch('scantotext.source.Source', return_value=SimpleNamespace(n=1)),
            patch.object(auto, 'choose', return_value=unavailable),
            patch.object(pipeline, 'convert', side_effect=pipeline.Cancelled) as convert,
            patch('sys.stderr'),
        ):
            args = ['convert', 'in.pdf', '-o', 'unused.txt', '--auto']
            self.assertEqual(cli.main(args), 2)
            convert.assert_not_called()
            cli.main(args + ['--lang', 'eng'])
            convert.assert_called_once()

    def test_cli_limits_and_manual_overrides(self):
        src = SimpleNamespace(n=1)
        with (
            patch('scantotext.source.Source', return_value=src),
            patch.object(auto, 'choose', return_value=auto.decide([sample(two=True)])) as choose,
            patch.object(pipeline, 'convert', side_effect=pipeline.Cancelled) as convert,
            patch('sys.stderr'),
        ):
            cli.main(['convert', 'in.pdf', '-o', 'unused.txt', '--quiet', '--auto', '--max-temp', '0',
                      '--workers', '2', '--level', '5', '--without', 'fine', '--with', 'notes'])
            self.assertEqual(choose.call_args.kwargs['maxtemp'], 0)
            self.assertEqual(choose.call_args.kwargs['worker_limit'], 2)
            result = convert.call_args.args[1]
            self.assertNotIn('fine', result.tools)
            self.assertTrue({'columns', 'notes', 'doublecheck'} <= set(result.tools))
            self.assertEqual(tools.level(result.tools), 0)
