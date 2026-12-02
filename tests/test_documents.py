import os
import tempfile
import unittest
from pathlib import Path

from kodex_ide.documents import Documents, DocumentError

from .fixtures import make_project


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        self.project = make_project(self.root)
        self.docs = Documents(self.project)
        self.target = self.root / 'src' / 'app.py'

    def tearDown(self):
        self.tmp.cleanup()

    def test_edit_and_save_round_trip(self):
        doc = self.docs.load('src/app.py')
        self.assertFalse(doc.dirty)
        self.docs.set_text('src/app.py', doc.text.replace('"hi"', '"hello"'))
        self.assertTrue(doc.dirty)
        self.assertEqual(self.docs.dirty_files(), ['src/app.py'])
        self.docs.save('src/app.py')
        self.assertFalse(doc.dirty)
        self.assertIn('"hello"', self.target.read_text())
        self.assertFalse(list(self.root.rglob('*.kodex-tmp')))

    def test_reopening_keeps_unsaved_typing(self):
        self.docs.load('src/app.py')
        self.docs.set_text('src/app.py', 'typed but not saved')
        self.assertEqual(self.docs.load('src/app.py').text, 'typed but not saved')

    def test_save_refuses_to_overwrite_a_change_made_on_disk(self):
        self.docs.load('src/app.py')
        self.docs.set_text('src/app.py', 'my version\n')
        self.target.write_text('the assistant wrote this\n')
        with self.assertRaises(DocumentError):
            self.docs.save('src/app.py')
        self.assertEqual(self.target.read_text(), 'the assistant wrote this\n')
        self.assertTrue(self.docs.open['src/app.py'].external_change)
        self.docs.save('src/app.py', overwrite=True)
        self.assertEqual(self.target.read_text(), 'my version\n')

    def test_reload_discards_typing_and_picks_up_disk(self):
        self.docs.load('src/app.py')
        self.docs.set_text('src/app.py', 'oops')
        self.target.write_text('fresh\n')
        self.assertEqual(self.docs.reload('src/app.py').text, 'fresh\n')
        self.assertFalse(self.docs.open['src/app.py'].dirty)

    def test_assistant_is_blocked_only_when_there_are_unsaved_changes(self):
        self.assertIsNone(self.docs.assistant_may_edit('src/app.py'))
        self.docs.load('src/app.py')
        self.assertIsNone(self.docs.assistant_may_edit('src/app.py'))
        self.docs.set_text('src/app.py', 'x')
        self.assertIn('unsaved', self.docs.assistant_may_edit('src/app.py'))
        self.assertIsNone(self.docs.assistant_may_edit('README.md'))

    def test_the_guard_sees_through_different_spellings_of_the_same_path(self):
        self.docs.load('src/app.py')
        self.docs.set_text('src/app.py', 'typed')
        for spelling in ('src/app.py', './src/app.py', 'src//app.py', ' src/app.py '):
            self.assertIsNotNone(self.docs.assistant_may_edit(spelling), spelling)
        self.assertIsNone(self.docs.assistant_may_edit(''))

    def test_assistant_edit_refreshes_an_open_clean_file(self):
        self.docs.load('src/app.py')
        self.target.write_text('def hello():\n    return "hello"\n')
        doc = self.docs.refresh_after_assistant_edit('src/app.py')
        self.assertIn('"hello"', doc.text)
        self.assertIsNone(self.docs.refresh_after_assistant_edit('README.md'))

    def test_windows_line_endings_survive(self):
        crlf = self.root / 'win.txt'
        crlf.write_bytes(b'one\r\ntwo\r\n')
        doc = self.docs.load('win.txt')
        self.assertEqual(doc.text, 'one\ntwo\n')
        self.docs.set_text('win.txt', 'one\ntwo\nthree\n')
        self.docs.save('win.txt')
        self.assertEqual(crlf.read_bytes(), b'one\r\ntwo\r\nthree\r\n')

    def test_missing_final_newline_is_not_invented(self):
        plain = self.root / 'no_newline.txt'
        plain.write_bytes(b'abc')
        self.docs.load('no_newline.txt')
        self.docs.set_text('no_newline.txt', 'abcd')
        self.docs.save('no_newline.txt')
        self.assertEqual(plain.read_bytes(), b'abcd')

    def test_file_permissions_are_kept(self):
        script = self.root / 'run.sh'
        script.write_text('#!/bin/sh\necho hi\n')
        os.chmod(script, 0o755)
        self.docs.load('run.sh')
        self.docs.set_text('run.sh', '#!/bin/sh\necho bye\n')
        self.docs.save('run.sh')
        self.assertEqual(script.stat().st_mode & 0o777, 0o755)

    def test_refuses_secrets_binary_and_escape(self):
        for bad in ('.env', '../outside.txt'):
            with self.assertRaises(DocumentError):
                self.docs.load(bad)
        (self.root / 'blob.bin').write_bytes(b'ab\0cd')
        with self.assertRaises(DocumentError):
            self.docs.load('blob.bin')

    def test_invalid_utf8_and_huge_files_are_read_only(self):
        (self.root / 'latin.txt').write_bytes(b'caf\xe9\n')
        doc = self.docs.load('latin.txt')
        self.assertFalse(doc.editable)
        with self.assertRaises(DocumentError):
            self.docs.save('latin.txt')
        self.assertEqual((self.root / 'latin.txt').read_bytes(), b'caf\xe9\n')
        (self.root / 'big.txt').write_bytes(b'a' * (1_048_576 + 10))
        self.assertFalse(self.docs.load('big.txt').editable)

    def test_saving_through_a_swapped_symlink_is_refused(self):
        self.docs.load('src/app.py')
        self.docs.set_text('src/app.py', 'x\n')
        outside = Path(self.tmp.name) / 'outside.txt'
        outside.write_text('keep me')
        self.target.unlink()
        os.symlink(outside, self.target)
        with self.assertRaises(DocumentError):
            self.docs.save('src/app.py', overwrite=True)
        self.assertEqual(outside.read_text(), 'keep me')

    def test_closing_forgets_the_document(self):
        self.docs.load('src/app.py')
        self.docs.close('src/app.py')
        self.assertEqual(self.docs.open, {})


if __name__ == '__main__':
    unittest.main()
