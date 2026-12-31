"""Regression cases for language choice, second readings and recovery. No OCR models required."""

import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from scantotext import auto, mobile, model, packs, pipeline
from scantotext.engine import correct, cover, recheck
from scantotext.source import ScanError
from tests.test_selection import sample


def token(text, confidence=95):
    return [text, confidence, 10, 10, 50, 30]


class SecondReading(unittest.TestCase):
    def test_no_dictionary(self):
        for code, word in [('spa', 'también'), ('spa_old', 'dixeron'), ('nld', 'deze'),
                           ('por', 'também'), ('ita_old', 'havevano')]:
            for langs in [(code,), ('eng', code)]:
                with self.subTest(langs=langs):
                    lex = recheck.lexicon(langs)
                    self.assertFalse(recheck.doubtful(token(word), lex))
                    self.assertTrue(recheck.doubtful(token(word, 30), lex))
                    self.assertTrue(recheck.doubtful(token('abc9de'), lex))
                    self.assertFalse(recheck.doubtful(token('21st'), lex))
                    pages = [sample(lang={lang: 90}) for lang in langs]
                    choice = auto.decide(pages)
                    self.assertEqual(set(choice['langs']), set(langs))
                    self.assertNotIn('doublecheck', choice['tools'])
        self.assertIn('doublecheck', auto.decide([sample()])['tools'])

    def test_scripts_skip_rechecks_even_with_english_dictionary(self):
        cases = {
            'rus': 'книга', 'hye': 'գիրք', 'ara': 'كِتاب', 'syr': 'ܡܠܬܐ',
            'cop': 'ⲗⲟⲅⲟⲥ', 'cu': 'слово', 'Ethiopic': 'ግዕዝ', 'heb': 'שָׁלוֹם', 'grc': 'λόγος',
        }
        for code, word in cases.items():
            with self.subTest(code=code):
                self.assertFalse(recheck.doubtful(token(word), recheck.lexicon((code,))))
                self.assertFalse(recheck.doubtful(token(word, 20), {'the'}))
                choice = auto.decide([sample(lang={code: 90})])
                self.assertEqual(choice['langs'], [code])
                self.assertNotIn('doublecheck', choice['tools'])
        for char in 'ԀⷠꙀݐࢠﭐﻻࡠϢ':
            with self.subTest(extension=char):
                self.assertFalse(recheck.doubtful(token(char * 3, 20), {'the'}))

    def test_high_confidence_page_needs_no_second_ocr(self):
        page = [('body', [((1, 1, 1), [token(w) for w in ('también', 'deze', 'também', 'книга')] * 15)])]
        with patch.object(recheck.F, 'load'), patch.object(recheck, 'tess_many') as ocr:
            self.assertEqual(recheck.page(page, np.zeros((50, 80), np.uint8), ('eng', 'spa'), guard=False), [])
            ocr.assert_not_called()


class PackDirectory(unittest.TestCase):
    def test_language_list_excludes_blanks(self):
        listing = Mock(stdout='List of available languages (2):\neng\n  lat  \n  \n', stderr='')
        with patch('subprocess.run', return_value=listing), patch('scantotext.packs.installed', return_value={'cop'}):
            self.assertEqual(pipeline.languages(), {'eng', 'lat', 'cop'})

    def test_header_formats(self):
        self.addCleanup(packs.default_dir.cache_clear)
        for header in ['"/opt/My OCR/tessdata/"', '/opt/My OCR/tessdata/']:
            with self.subTest(header=header):
                packs.default_dir.cache_clear()
                output = f'List of available languages in {header} (2):\neng\nosd\n'
                with patch.object(subprocess, 'check_output', return_value=output) as call:
                    self.assertEqual(packs.default_dir('reader'), Path('/opt/My OCR/tessdata'))
                    self.assertEqual(call.call_args.kwargs['stderr'], subprocess.STDOUT)

    def test_ignore_quoted_warning(self):
        self.addCleanup(packs.default_dir.cache_clear)
        packs.default_dir.cache_clear()
        warning = 'Warning: option "foo" unknown\n'
        header = 'List of available languages in "/usr/tessdata/" (1):\neng\n'
        with patch.object(subprocess, 'check_output', return_value=warning + header):
            self.assertEqual(packs.default_dir('reader'), Path('/usr/tessdata'))

    def test_unknown_layout(self):
        self.addCleanup(packs.default_dir.cache_clear)
        for output in ['eng\nosd\n', '', 'Warning: option "foo" unknown\n']:
            packs.default_dir.cache_clear()
            with self.subTest(output=output), patch.object(subprocess, 'check_output', return_value=output):
                with self.assertRaisesRegex(ScanError, 'TESSDATA_PREFIX'):
                    packs.default_dir('reader')


class PageRecovery(unittest.TestCase):
    def test_recovered_text_is_checked(self):
        src = Mock(pdf=None)
        src.render.return_value = np.zeros((60, 120), np.uint8)
        for confidence in [25, 95]:
            def recover(g, page, note, tools, lang):
                page.append(('body', [((1, 1, 1), [token('text', confidence) for _ in range(40)])]))

            with (
                self.subTest(confidence=confidence),
                patch.object(pipeline, 'S', src),
                patch.object(pipeline, 'O', pipeline.Options(maxtemp=0)),
                patch.object(pipeline, 'read', return_value=([], {})),
                patch('scantotext.engine.faint.inspect', side_effect=recover),
            ):
                _, page, note, error = pipeline.one(1)
                self.assertIsNone(error)
                self.assertTrue(page)
                self.assertEqual(bool(note.get('low_confidence')), confidence < 50)

    def test_missed_has_no_shared_locations(self):
        blank = np.full((90, 192), 255, np.uint8)
        ink = blank.copy()
        ink[30:39, ::4] = 0
        self.assertEqual(cover.missed(ink, [], 100), 1)
        self.assertEqual(cover.missed(blank, [], 100), 0)
        self.assertFalse(hasattr(cover.missed, 'at'))

    def test_shared_latin_forms_never_produce_negative_evidence(self):
        src = Mock()
        src.render.return_value = np.arange(300 * 400, dtype=np.uint8).reshape(300, 400)
        rows = [((1, 1, 1), [token(w) for w in 'the story in AD 123 et al'.split()])]
        # Simulate a trimmed vocabulary where overlap words are no longer Latin markers.
        with (
            patch.dict(auto.FW, lat={'quod'}),
            patch.object(pipeline, 'S', src),
            patch.object(pipeline, 'O', pipeline.Options(maxtemp=0)),
            patch.object(pipeline, 'upright', side_effect=lambda g, *args: g),
            patch.object(auto, 'latin_passage', return_value=False),
            patch('scantotext.engine.ocrlib.page', return_value=[('body', rows)]),
        ):
            self.assertEqual(auto.sample(1)['lang']['lat'], 0)

    def test_joined_witness_correction_preserves_token_shape(self):
        words = [token(w) for w in 'in the govern- mentt, of this'.split()]
        page = [('body', [((1, 1, 1), words[:3]), ((1, 1, 2), words[3:])])]
        correct.correct([page], ['in the government of this'])
        self.assertEqual(words[2:4], [token('government'), token(',')])


class InterruptedModelInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / 'model'
        self.previous = self.root / 'model.previous'
        self.incoming = self.root / 'incoming'
        self.app = mobile.App()
        self.qwen = model.SEARCH_MODEL
        for change in (
            patch.dict(os.environ, SCANTOTEXT_MODEL=str(self.dest)),
            patch.multiple(model, SEARCH_SIZE=4, SEARCH_SHA=hashlib.sha256(b'good').hexdigest()),
        ):
            change.start()
            self.addCleanup(change.stop)

    @staticmethod
    def pair(folder, name):
        folder.mkdir()
        (folder / (name + '.gguf')).write_bytes(b'model')
        (folder / ('mmproj-' + name + '.gguf')).write_bytes(b'picture')

    def install(self):
        return self.app.model({'path': str(self.incoming)})

    def test_previous_only_then_invalid_install(self):
        self.pair(self.previous, 'prior')
        self.incoming.mkdir()
        with self.assertRaises(ScanError):
            self.install()
        self.assertEqual(self.app.modelname(), 'prior.gguf')
        self.assertFalse(self.previous.exists())
        self.pair(self.incoming, 'next')
        self.assertEqual(self.install(), 'next.gguf')

    def test_bad_optional_backup_does_not_block_visual_install(self):
        self.pair(self.dest, 'current')
        self.pair(self.previous, 'prior')
        (self.previous / self.qwen).write_bytes(b'bad!')
        self.pair(self.incoming, 'next')
        self.assertEqual(self.install(), 'next.gguf')
        self.assertFalse((self.dest / self.qwen).exists())
        self.assertEqual((self.dest / 'mmproj-next.gguf').read_bytes(), b'picture')
        self.assertEqual(next(self.root.glob('recovered-*/model/' + self.qwen)).read_bytes(), b'bad!')

    def test_stray_backup_file(self):
        self.pair(self.dest, 'current')
        self.previous.write_bytes(b'keep')
        self.pair(self.incoming, 'next')
        self.assertEqual(self.install(), 'next.gguf')
        self.assertEqual(next(self.root.glob('recovered-*/model')).read_bytes(), b'keep')
        self.assertTrue(self.app.has_recovered_models())

    def test_previous_only_bad_qwen_is_not_reinstalled(self):
        self.pair(self.previous, 'prior')
        (self.previous / self.qwen).write_bytes(b'bad!')
        self.pair(self.incoming, 'next')
        self.assertEqual(self.install(), 'next.gguf')
        self.assertFalse((self.dest / self.qwen).exists())

    def test_active_link_is_parked_before_import(self):
        external = self.root / 'external'
        self.pair(external, 'outside')
        self.dest.symlink_to(external, target_is_directory=True)
        self.incoming.mkdir()
        (self.incoming / self.qwen).write_bytes(b'good')
        self.assertEqual(self.install(), self.qwen)
        self.assertFalse((external / self.qwen).exists())
        self.assertTrue((external / 'outside.gguf').exists())

    def test_backup_link_is_never_followed(self):
        target = self.root / 'external'
        target.mkdir()
        (target / self.qwen).write_bytes(b'good')
        self.previous.symlink_to(target, target_is_directory=True)
        self.pair(self.incoming, 'next')
        self.assertEqual(self.install(), 'next.gguf')
        self.assertFalse((self.dest / self.qwen).exists())
        self.assertEqual((target / self.qwen).read_bytes(), b'good')
        self.assertTrue(next(self.root.glob('recovered-*/model')).is_symlink())

    def test_dangling_backup(self):
        self.pair(self.dest, 'current')
        self.previous.symlink_to(self.root / 'missing')
        self.pair(self.incoming, 'next')
        self.assertEqual(self.install(), 'next.gguf')
        self.assertTrue(next(self.root.glob('recovered-*/model')).is_symlink())

    def test_both_survive_keep_prior_and_recover_qwen(self):
        self.pair(self.dest, 'current')
        self.pair(self.previous, 'prior')
        (self.previous / self.qwen).write_bytes(b'good')
        self.pair(self.incoming, 'next')
        self.assertEqual(self.install(), 'next.gguf')
        self.assertEqual((self.dest / self.qwen).read_bytes(), b'good')
        self.assertFalse(self.previous.exists())
        prior, = self.root.rglob('prior.gguf')
        self.assertEqual(prior.read_bytes(), b'model')
        self.assertTrue((prior.parent / 'mmproj-prior.gguf').is_file())

    def test_valid_qwen_replaces_corrupt_backup_in_one_attempt(self):
        self.pair(self.dest, 'current')
        self.pair(self.previous, 'prior')
        (self.previous / self.qwen).write_bytes(b'bad!')
        self.incoming.mkdir()
        (self.incoming / self.qwen).write_bytes(b'good')
        self.assertEqual(self.install(), self.qwen)
        self.assertEqual(self.app.modelname(), 'current.gguf')
        self.assertEqual((self.dest / self.qwen).read_bytes(), b'good')
        self.assertFalse(self.previous.exists())

    def test_failed_final_rename_rolls_back(self):
        self.pair(self.previous, 'prior')
        (self.previous / self.qwen).write_bytes(b'good')
        self.pair(self.incoming, 'next')
        rename = os.rename

        def fail_incoming(src, dst):
            if Path(src) == self.incoming:
                raise OSError('interrupted')
            rename(src, dst)

        with patch.object(os, 'rename', side_effect=fail_incoming), self.assertRaisesRegex(OSError, 'interrupted'):
            self.install()
        self.assertEqual(self.app.modelname(), 'prior.gguf')
        self.assertEqual((self.dest / self.qwen).read_bytes(), b'good')
        self.assertFalse(self.previous.exists())

    def test_link_failure_keeps_good_copy_and_installs_visual_pair(self):
        self.pair(self.dest, 'current')
        (self.dest / self.qwen).write_bytes(b'good')
        self.pair(self.incoming, 'next')
        with patch.object(os, 'link', side_effect=OSError('link unavailable')):
            self.assertEqual(self.install(), 'next.gguf')
        self.assertEqual(next(self.root.glob('recovered-*/model/' + self.qwen)).read_bytes(), b'good')

    def test_invalid_then_interrupted_then_successful_retry(self):
        self.pair(self.dest, 'current')
        self.pair(self.previous, 'prior')
        (self.previous / self.qwen).write_bytes(b'good')
        self.incoming.mkdir()
        with self.assertRaises(ScanError):
            self.install()
        self.assertTrue(self.previous.is_dir())
        self.pair(self.incoming, 'next')
        rename = os.rename
        def interrupt(src, dst):
            if Path(src) == self.incoming:
                raise OSError('interrupted')
            rename(src, dst)
        with patch.object(os, 'rename', side_effect=interrupt), self.assertRaises(OSError):
            self.install()
        self.assertEqual(self.app.modelname(), 'current.gguf')
        self.assertEqual((self.previous / self.qwen).read_bytes(), b'good')
        self.pair(self.incoming, 'next')
        self.assertEqual(self.install(), 'next.gguf')
        self.assertEqual((self.dest / self.qwen).read_bytes(), b'good')
